"""On-demand local Ollama process, no changes to the user's running daemon."""
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import atexit
from contextlib import ExitStack


port = ContextVar("local_port", default=11434)
_gate = threading.Lock()


def installation():
    home = Path.home()
    options = ([home/"AppData/Local/Programs/Ollama/ollama.exe"] if sys.platform=="win32"
               else [Path("/Applications/Ollama.app/Contents/Resources/ollama"),
                     Path("/usr/local/bin/ollama"),Path("/usr/bin/ollama")])
    for path in options:
        if path.is_file() and os.access(path,os.X_OK):
            directory=home/".ollama"/"models"
            if directory.is_dir():
                return path.resolve(),directory.resolve()
    return None


def installed():
    found=installation()
    if not found:
        return {}
    _,root=found
    models={}
    for entry in sorted((root/"manifests"/"registry.ollama.ai"/"library").glob("*/*")):
        name=entry.parent.name+":"+entry.name
        if "cloud" in name.lower() or not re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,55}:[a-zA-Z0-9][\w.-]{0,35}",name):
            continue
        try:
            if not entry.resolve().is_relative_to(root) or entry.stat().st_size>256000:
                continue
            raw=entry.read_bytes()
            manifest=json.loads(raw)
            if not manifest["layers"] or manifest.get("remote_host") or manifest.get("remote_model"):
                continue
            def present(layer):
                digest=layer["digest"]
                if not re.fullmatch(r"sha256:[a-f0-9]{64}",digest):
                    return False
                blob=root/"blobs"/digest.replace(":","-")
                return blob.is_file() and blob.stat().st_size==layer["size"] and blob.resolve().is_relative_to(root)
            if all(present(layer) for layer in [manifest["config"],*manifest["layers"]]):
                models[name]=hashlib.sha256(raw).hexdigest()
        except (ValueError,KeyError,TypeError,OSError,AttributeError):
            continue
    return models


@contextmanager
def _server(name,digest):
    if not _gate.acquire(blocking=False):
        raise ValueError("Another offline request is active.")
    try:
        if installed().get(name)!=digest:
            raise ValueError("Local model missing or changed.")
        binary,models=installation()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1",0))
            number=probe.getsockname()[1]
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            keys=("APPDATA","LOCALAPPDATA","SYSTEMROOT","WINDIR","TMP","TEMP","TMPDIR","LANG","PROGRAMFILES")
            env={k:os.environ[k] for k in keys if k in os.environ}
            env.update(USERPROFILE=tmp,HOME=tmp,OLLAMA_MODELS=str(models),OLLAMA_HOST=f"127.0.0.1:{number}",
                       OLLAMA_NO_CLOUD="1",OLLAMA_KEEP_ALIVE="0",OLLAMA_NUM_PARALLEL="1")
            server=subprocess.Popen([str(binary),"serve"],cwd=tmp,env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            try:
                for attempt in range(30):
                    time.sleep(.15)
                    if server.poll() is not None:
                        raise ValueError("Isolated Ollama exited.")
                    try:
                        c=http.client.HTTPConnection("127.0.0.1",number,timeout=1)
                        c.request("GET","/api/status")
                        result=c.getresponse()
                        status=json.loads(result.read(32000))
                        if result.status==200 and status["cloud"]["disabled"] is True:
                            break
                        raise ValueError("Offline status unavailable.")
                    except OSError:
                        continue
                    finally:
                        c.close()
                else:
                    raise ValueError("Local engine failed to start.")
                yield number,server
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()
    finally:
        _gate.release()


_session_lock=threading.RLock()
_session=None
_timer=None
_generation=0
IDLE_SECONDS=180


def close(expected=None):
    global _session,_timer
    with _session_lock:
        if expected is not None and expected!=_generation:
            return
        if _timer:
            _timer.cancel()
            _timer=None
        if _session:
            stack=_session[2]
            _session=None
            stack.close()


@contextmanager
def run(name,digest):
    """Reuse a private engine for follow-ups. Unload on idle, failure or shutdown."""
    global _session,_timer,_generation
    if not _session_lock.acquire(blocking=False):
        raise ValueError("An offline request is already active.")
    try:
        _generation+=1
        if _timer:
            _timer.cancel()
            _timer=None
        if _session and (_session[:2]!=(name,digest) or _session[4].poll() is not None):
            close()
        if not _session:
            with ExitStack() as cleanup:
                number,process=cleanup.enter_context(_server(name,digest))
                _session=(name,digest,cleanup.pop_all(),number,process)
        token=port.set(_session[3])
        try:
            yield
        except BaseException:
            close()
            raise
        finally:
            port.reset(token)
        _timer=threading.Timer(IDLE_SECONDS,close,args=(_generation,))
        _timer.daemon=True
        _timer.start()
    finally:
        _session_lock.release()


atexit.register(close)
