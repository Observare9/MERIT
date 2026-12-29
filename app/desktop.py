"""User-started local MERIT launcher. No autorun, task installation or sample data."""
import argparse
from contextlib import closing, contextmanager
import errno
import hashlib
import http.client
import json
import os
import socket
import sqlite3
import sys
import threading
import tempfile
import webbrowser
from pathlib import Path

import consult
import connections
import dispatch_recovery
import workspace_app

DEFAULT_PORT = 8766
SECONDARY_PORT = 8768
APP_PORT = SECONDARY_PORT
DATABASE = Path(__file__).resolve().parent / "data" / "MERIT.db"
HOST = "127.0.0.1"


class LaunchError(Exception):
    """An actionable launcher error safe to show in a dialog."""


def origin(port):
    return f"http://{HOST}:{port}"


def _request(port, token=None):
    """Only contact the requested numeric loopback endpoint, never a proxy or redirect."""
    conn = http.client.HTTPConnection(HOST, port, timeout=2)
    try:
        if token is None:
            conn.request("GET", "/api/state")
        else:
            headers = {"Content-Type": "application/json", "Origin": origin(port),
                       "X-Merit": token}
            conn.request("POST", "/api/shutdown", b"{}", headers)
        response = conn.getresponse()
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("Unexpected local service response.")
        limit = 2_000_000
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Oversized local response.")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError("Invalid local response.")
        return result
    finally:
        conn.close()


def running(path, port):
    """Recognize the expected MERIT database, including a console-launched copy."""
    try:
        state = _request(port)
    except ConnectionRefusedError:
        return None
    except TimeoutError as exc:
        raise LaunchError(
            f"MERIT could not verify the service on port {port} in time. "
            "Wait a moment and reopen MERIT. Nothing was stopped.") from exc
    except (OSError, ValueError, http.client.HTTPException, RecursionError):
        state = {}
    expected = hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()
    if (state.get("instance") != expected or type(state.get("desktop")) is not bool
            or not isinstance(state.get("token"), str) or not state["token"]
            or not isinstance(state.get("runs"), list)):
        raise LaunchError(
            f"Port {port} is already in use by a different workspace or service. "
            "Close that service or choose another MERIT port. Nothing was stopped.")
    return state


def stop(path, port):
    state = running(path, port)
    if state is None:
        raise LaunchError(f"No MERIT server is listening on port {port}.")
    if not state["desktop"]:
        raise LaunchError("This copy was opened from a console. Use Ctrl+C in its original window.")
    try:
        reply = _request(port, state["token"])
        if reply.get("stopping") is not True:
            raise ValueError("Missing stop confirmation.")
    except (OSError, ValueError, http.client.HTTPException, RecursionError) as exc:
        raise LaunchError("No shutdown confirmation. Check the current MERIT window.") from exc


def _previous_claude_models(path):
    """Match trusted Claude model IDs to local chat memberships only."""
    candidates = {json.dumps(["claude", model], separators=(",", ":")): model
                  for model in (*consult._CLAUDE, "default")}
    try:
        with closing(workspace_app.merit.connect(path)) as db:
            marks = ",".join("?" for _ in candidates)
            rows = db.execute("SELECT DISTINCT recipient FROM room_members "
                              f"WHERE recipient IN ({marks})", tuple(candidates))
            # Only return names from the built-in table, never database text.
            return [candidates[tag] for (tag,) in rows if tag in candidates]
    except (OSError, sqlite3.Error, ValueError):
        return []


@contextmanager
def _desktop_models(path, preferences=None):
    # The CLI checks the process setting again on every send. Keep it until
    # all server threads finish. Explicit settings and the wizard take priority.
    key = "MERIT_CLAUDE_MODEL"
    if key in os.environ:
        yield
        return
    models = _previous_claude_models(path)
    if preferences is not None:
        selected = preferences.get("claude") or connections.DESKTOP_CLAUDE
        models = list(dict.fromkeys([*selected,*models]))
    if not models or len(models) > 32 or models == ["default"]:
        yield
        return
    os.environ[key] = ",".join(models)
    try:
        yield
    finally:
        os.environ.pop(key, None)


def _discover(srv):
    try:
        specs = consult.discover(True, True, isolated=True)
        specs.update(connections.restore())
        connections.attach(srv, specs)
    except (OSError, ValueError, TypeError, AttributeError, http.client.HTTPException):
        # Optional integrations cannot prevent access to a local journal.
        srv.providers = {}


def _remember_address(port):
    """A private bookmark for finding a session again after closing its tab."""
    directory = DATABASE.parent
    if not directory.is_dir() or directory.resolve() != directory:
        return
    with tempfile.NamedTemporaryFile(dir=directory,delete=False) as tmp:
        tmp.write((origin(port) + "/\n").encode("ascii"))
    try:
        os.replace(tmp.name,directory/"last-session.txt")
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _open(port):
    try:
        _remember_address(port)
    except (OSError,RuntimeError):
        pass
    try:
        if webbrowser.open(origin(port) + "/", new=2):
            return
    except (OSError, webbrowser.Error):
        pass
    raise LaunchError("The default browser did not open. Check your browser settings and reopen MERIT.")


def _listening(port):
    # On Windows a refused connect can take one second even on loopback.
    # Use a short TCP probe to keep first launch responsive.
    try:
        with socket.create_connection((HOST, port), timeout=.18):
            return True
    except (ConnectionRefusedError, TimeoutError):
        return False


def launch(path, port, *, open_window=None):
    show = open_window or _open
    if port and _listening(port) and running(path, port):
        show(port)
        return
    try:
        srv = workspace_app.server(path, port)
    except OSError as exc:
        if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
            raise
        # Concurrent launch may have won the bind while this process started.
        if running(path, port):
            show(port)
            return
        raise LaunchError(f"Port {port} cannot be used. Choose another local port.") from exc

    prefs = connections.model_menu() if path == DATABASE else None
    if prefs is not None:
        srv.model_preferences = prefs
    # Close the server and join its request threads before releasing ownership.
    with _desktop_models(path,prefs), dispatch_recovery.instance(path) as owner, srv:
        srv.dispatch_owner = owner
        srv.desktop = True
        # Complete active writes and provider responses before releasing the process.
        srv.daemon_threads = False
        worker = threading.Thread(target=srv.serve_forever, args=(.1,), name="MERIT")
        worker.start()
        try:
            threading.Thread(target=_discover, args=(srv,), daemon=True).start()
            show(srv.server_port)
            while worker.is_alive():
                srv.recovery.tick()
                worker.join(.4)
        finally:
            srv.shutdown()
            worker.join()


def alert(message):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "MERIT", 0x10)
        return
    try:
        from tkinter import messagebox
        messagebox.showerror("MERIT", message)
    except Exception:
        if sys.stderr is not None:
            print(message, file=sys.stderr)


def main(argv=None, *, graphical=False):
    import hermes_link
    hermes_link.take_from_env()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DATABASE)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--stop", action="store_true", help="Stop this desktop-launched workspace")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.port <= 65535:
            raise LaunchError("Choose a local port from 1 to 65535.")
        if args.stop:
            stop(args.db, args.port)
        else:
            if graphical and args.port==DEFAULT_PORT and args.db==DATABASE:
                # Prefer the most recent matching subscription session. Never
                # auto-reopen an old API-enabled session from the shortcut.
                try:
                    bookmark=DATABASE.parent/"last-session.txt"
                    with bookmark.open("r",encoding="ascii") as saved:
                        address=saved.read(64).strip()
                    port=int(address.rsplit(":",1)[1].rstrip("/"))
                    if 1<=port<=65535 and address==origin(port)+"/" and _listening(port):
                        live=running(DATABASE,port)
                        if (live and live.get("version")==workspace_app.merit.VERSION
                                and live.get("connection_mode") in ("hybrid","plans","local")):
                            _open(port)
                            return 0
                except (OSError,LaunchError,IndexError,ValueError):
                    pass
                if _listening(DEFAULT_PORT):
                    args.port=SECONDARY_PORT if not _listening(SECONDARY_PORT) else 0
            launch(args.db, args.port)
    except KeyboardInterrupt:
        return 0
    except (LaunchError, OSError, ValueError, sqlite3.Error) as exc:
        message = str(exc) or "Check the application folder and database permissions."
        if graphical or sys.stderr is None:
            alert(message)
        else:
            print("MERIT:", message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(graphical=sys.platform == "darwin"))
