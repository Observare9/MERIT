"""Linux native client lab. Retained for review and offline regression tests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import base64
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from os_lab import container, docker, marker, require
from turn_trial import CLIENTS, CASES, Permission, commands, outcome, trial
from turn_gate import chunks

PACKAGES = {'codex': ('@openai/codex', '0.160.0-linux-x64'),
            'claude': ('@anthropic-ai/claude-code-linux-x64', '2.1.337')}
REGISTRY = 'https://registry.npmjs.org/'
# Pinned x86_64_linux distribution and archive checksum from Homebrew's antigravity-cli cask.
AGY_VERSION = '1.6.4-4620199824064512'
AGY_URL = ('https://storage.googleapis.com/antigravity-public/antigravity-cli/' +
           AGY_VERSION + '/linux-x64/cli_linux_x64.tar.gz')
AGY_SHA256 = '67034c90fbd89a50bf474a1031c2aef8a4af9233ee9bab085a103636cd417ff0'


def agy_download(tmp):
    archive = tmp / 'client.tgz'
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    digest = hashlib.sha256()
    with opener.open(AGY_URL, timeout=70) as response, archive.open('xb') as target:
        require(response.url == AGY_URL, 'Unexpected Google download location')
        while part := response.read(1048576):
            digest.update(part)
            target.write(part)
            require(target.tell() <= 260 * 1048576, 'Oversized CLI archive')
    require(digest.hexdigest() == AGY_SHA256, 'Antigravity archive checksum mismatch')
    return extract_binary(archive, tmp, 'antigravity', 'Google Antigravity CLI', AGY_VERSION)


def download(name, tmp):
    if name == 'agy':
        return agy_download(tmp)
    package, version = PACKAGES[name]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = REGISTRY + package.replace('/', '%2f') + '/' + version
    with opener.open(url, timeout=30) as response:
        require(response.url == url, 'Unexpected registry redirect')
        meta = json.loads(response.read(1024 * 1024))
    require(meta['name'] == package and meta['version'] == version, 'Unexpected package')
    dist = meta['dist']
    archive = tmp / 'client.tgz'
    source = REGISTRY + package + '/-/' + package.split('/')[1] + '-' + version + '.tgz'
    require(dist['tarball'] == source, 'Wrong download location')
    digest = hashlib.sha512()
    with opener.open(source, timeout=60) as response, archive.open('xb') as target:
        require(response.url == source, 'Unexpected binary redirect')
        while part := response.read(1048576):
            digest.update(part)
            target.write(part)
            require(target.tell() <= 260 * 1048576, 'Oversized archive')
    require(dist['integrity'] == 'sha512-' + base64.b64encode(digest.digest()).decode(),
            'Registry integrity mismatch')
    return extract_binary(archive, tmp, name, package, version)


def extract_binary(archive, tmp, name, package, version):
    # Extract a single regular file as data. Never install it or run a package script on the host.
    exe = tmp / 'binary'
    with tarfile.open(archive, 'r|gz') as tar:
        for entry in tar:
            if entry.isfile() and Path(entry.name).name == name:
                require(0 < entry.size < 420 * 1048576, 'Unexpected client size')
                with tar.extractfile(entry) as src, exe.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
    with exe.open('rb') as fp:
        require(fp.read(6) == b'\x7fELF\x02\x01', 'Expected Linux client')
        fp.seek(0)
        pin = hashlib.file_digest(fp, 'sha256')
    print(package, version, 'binary sha256', pin.hexdigest(), flush=True)
    return exe, pin.hexdigest()


BOOT = """
import hashlib,json,os,shutil,socket,sys
from pathlib import Path
config=json.loads(sys.argv[1])
if (os.getuid()!=65534 or os.readlink('/proc/self/ns/net')!=config['net']
    or [n for _,n in socket.if_nameindex()]!=['lo']):
    raise RuntimeError('Incorrect client boundary')
dest=Path('/runner')/config['name']
with dest.open('xb') as out:
    shutil.copyfileobj(sys.stdin.buffer,out)
with dest.open('rb') as src:
    if hashlib.file_digest(src,'sha256').hexdigest()!=config['pin']:
        raise RuntimeError('Client mismatch')
dest.chmod(0o500)
env=config['env']
env.update(HOME='/tmp/home',CODEX_HOME='/tmp/codex',CLAUDE_CONFIG_DIR='/tmp/claude',
           PATH='/usr/local/bin:/usr/bin:/bin',LANG='C.UTF-8',TMPDIR='/tmp',USER='lab')
for k in ('HOME','CODEX_HOME','CLAUDE_CONFIG_DIR'):
    os.mkdir(env[k],0o700)
if config['name']=='agy':
    settings=Path(env['HOME'])/'.gemini'/'antigravity-cli'
    settings.mkdir(parents=True,mode=0o700)
    (settings/'settings.json').write_text(json.dumps(dict(modelProvider='gemini')))
    env['AGY_CLI_DISABLE_AUTO_UPDATE']='true'
args=config['args']
os.execve(dest,[str(dest),*args],env)
"""


@contextmanager
def native(engine, network, ns, binary, name, port, marker, *, help_only=False, omit=(), proxy=1,
           no_plugins=False, reject_port=None):
    cli, image = engine
    exe, pin = binary
    args, env = commands(name, 'http://127.0.0.1:' + str(port), marker,
                         no_plugins=no_plugins, reject_port=reject_port)
    require(proxy in (1, 9), 'Unexpected test proxy')
    if proxy == 9:
        env.update(HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9')
    if help_only:
        require(name == 'codex', 'Unexpected help control')
        args = ['exec', '--help']
    for flag in omit:
        require(flag in ('--ignore-user-config', '--ignore-rules'), 'Unknown compatibility flag')
        args.remove(flag)
    cfg = dict(args=args, env=env, net=ns, pin=pin, name=name)
    label = 'merit-e1-' + secrets.token_hex(12)
    cmd = cli + ['run', '--pull=never', '--rm', '--name', label, '--log-driver=none',
                 '--network', network, '--read-only', '--cap-drop', 'ALL', '--user', '65534:65534',
                 '--security-opt', 'no-new-privileges=true', '--ipc', 'private', '--pids-limit', '72',
                 '--tmpfs', '/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777',
                 '--tmpfs', '/runner:rw,exec,nosuid,nodev,size=420m,mode=0700,uid=65534,gid=65534',
                 '--memory', '768m', '--cpus', '1', '--workdir', '/tmp', '-i', image,
                 'python3', '-I', '-B', '-S', '-c', BOOT, json.dumps(cfg)]
    with exe.open('rb') as source, subprocess.Popen(cmd, stdin=source, stdout=subprocess.PIPE,
                                                    stderr=subprocess.PIPE) as proc:
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(proc.communicate)
            try:
                def finish(first, last):
                    out, err = result.result(timeout=30)
                    require(len(out) + len(err) < 524288, 'Unexpected client output size')
                    if help_only:
                        require(proc.returncode == 0 and b'--ephemeral' in out, 'Missing Codex help')
                        return [f for f in ('--ignore-user-config', '--ignore-rules') if f.encode() not in out]
                    status = outcome(proc.returncode, out, err, first, last)
                    if name == 'agy':
                        raw = out.removesuffix(b'\r\n') if out.endswith(b'\r\n') else out.removesuffix(b'\n')
                        status['agy_digest'] = hashlib.sha256(raw).hexdigest()
                    return status

                yield finish
            finally:
                if proc.poll() is None:
                    try:
                        subprocess.run(cli + ['rm', '-f', label], timeout=15, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL)
                    finally:
                        proc.kill()
                        proc.wait(timeout=5)


def verify_stream(case, report, capture):
    require(capture['packets'] > 0 and capture['drops'] == 0, 'Incomplete packet evidence')
    require(capture['requests'] == report['requests'] and capture['size'] == report['size'],
            'HTTP packet counts disagree')
    if 'terminals' in capture or report.get('agy'):
        require(capture.get('terminals') == int(case in ('allowed', 'fresh')),
                'Gemini terminal event mismatch')
    require(capture['begins'] == int(case != 'queued-stop') and
            capture['tails'] == int(case in ('allowed', 'fresh')) and
            capture['denied'] == report['denied_retries'] + int(case == 'queued-stop'),
            'Stream or refusal evidence mismatch')


def verify(case, report, capture):
    verify_stream(case, report, capture)
    require(capture['other'] == 0, 'Unexpected packet traffic')


def measured(engine, binary, name, case, permission, text, *, proxy=1, no_plugins=False, diagnostic=False,
             calibrate=False):
    with container(engine, 'watch', script='turn_capture.py') as (watcher, send, read):
        ns = read()['net']
        network = 'container:' + watcher

        def control(phase):
            require(marker(engine, network, phase)['net'] == ns, 'Control namespace mismatch')
            send(dict(phase=phase))
            record = read()
            require(record['tags'] == ['TCP', 'UDP'] and record['packets'] > 0 and
                    record['drops'] == 0, 'Missing control')

        control('before')
        phases = {}

        def sample_phase(label, port):
            send(dict(baseline=port))
            event = read()
            require(event['drops'] == 0, 'Incomplete baseline')
            phases[label] = event['packets']
            if event['packets']:
                print(label, event, flush=True)

        bound = [-1]
        @contextmanager
        def client(client_name, port, task, **options):
            bound[0] = port
            sample_phase('gate-start', port)
            omit = ()
            if client_name == 'codex':
                with native(engine, network, ns, binary, client_name, port, task,
                            help_only=True, proxy=proxy) as finish:
                    omit = finish(None, None)
                sample_phase('help-only', port)
            with native(engine, network, ns, binary, client_name, port, task,
                        omit=omit, proxy=proxy, **options) as finish:
                yield finish

        try:
            with container(engine, 'gate', network, script='turn_gate.py') as (_, write, receive):
                report, spec = trial(name, case, permission, text, (write, receive), client,
                                     no_plugins=no_plugins, diagnostic=diagnostic, calibrate=calibrate)
        except Exception:
            # Even if a client never sent valid HTTP, report only header categories.
            sample_phase('incomplete-task', bound[0])
            raise
        if name == 'agy':
            require('agy_digest' in spec, 'Missing Antigravity output fingerprint')
            report['agy'] = True
        if hasattr(permission, 'evidence'):
            reply = chunks(name, spec['first'])
            if case in ('allowed', 'fresh'):
                reply += chunks(name, spec['first'], spec['last'])
            spec.update(delegation=permission.evidence(), expected_reply=hashlib.sha256(reply).hexdigest())
        send(spec)
        capture = read()
        print('External capture', capture, flush=True)
        control('after')
        send('end')
        print('Controls OK. Startup records', phases, flush=True)
        return report, capture, phases


def assess(case, result):
    report, capture, phases = result
    verify(case, report, capture)
    require(not any(phases.values()), 'Startup traffic detected')


def summary(name, case, result):
    _, capture, phases = result
    detail = capture.get('detail', {})
    return (f"{name} {case} startup={sum(phases.values())} other={capture['other']} "
            f"pairs={detail.get('pairs', 0)} bytes={detail.get('transport_bytes', 0)} "
            f"unknown={detail.get('unknown_sizes', 0)} {detail.get('types', {})}"
            + (f" SYN {capture['proxy_attempts']}" if 'proxy_attempts' in capture else ''))


def run_cases(engine, binary, name, results=None):
    permission = Permission()
    text = 'E1-' + secrets.token_hex(12)
    failed = []
    compare = False
    if name == 'agy':
        print('Calibrating default Gemini route with a denied synthetic request', flush=True)
        probe = measured(engine, binary, name, 'queued-stop', permission, text, calibrate=True)
        print('Pinned synthetic route', permission.route, flush=True)
        if results is not None:
            results.append(summary(name, 'calibration', probe))
        try:
            assess('queued-stop', probe)
        except AssertionError:
            failed.append('calibration')
    for case in CASES:
        print('Starting', name, case, flush=True)
        result = measured(engine, binary, name, case, permission, text)
        if results is not None:
            results.append(summary(name, case, result))
        _, capture, _ = result
        if name in ('codex', 'agy') and case == 'allowed':
            compare = any('proxy1' in key for key in capture.get('detail', {}).get('types', {}))
        # A failed measurement remains failed. All later cases use fresh disposable namespaces.
        try:
            assess(case, result)
        except AssertionError as exc:
            failed.append(case)
            print(name, case, 'FAILED', str(exc)[:100], flush=True)
    if compare and name == 'agy':
        print('Separate Antigravity diagnostic. Local refuse-only listener.', flush=True)
        for case in CASES:
            result = measured(engine, binary, name, case, permission, text, diagnostic=True)
            report, capture, phases = result
            verify_stream(case, report, capture)
            require(not any(phases.values()), 'Startup traffic during diagnostic')
            observed = capture.get('witnessed_refusals')
            if results is not None:
                results.append(f"Separate local refusals {case} listener={report['refused']} observer={observed}")
            if not observed or observed != report['refused'] or not capture['other']:
                failed.append('inconclusive proxy diagnostic ' + case)
    elif compare:
        print('Codex diagnostic only. Alternate closed loopback proxy port 9.', flush=True)
        result = measured(engine, binary, name, 'allowed', Permission(), text, proxy=9)
        if results is not None:
            results.append(summary(name, 'control9', result))
        try:
            assess('allowed', result)
        except AssertionError as exc:
            print('Diagnostic', str(exc)[:100], flush=True)
    return failed


def plugin_comparison(engine, binary, results):
    text = 'E1-' + secrets.token_hex(12)
    failures = []
    controls = []
    for mode, cases in [('default-before', ('allowed',)), ('disabled', CASES),
                        ('default-after', ('allowed',)), ('refuse-only', ('allowed',))]:
        permission = Permission()
        for case in cases:
            print('Codex comparison', mode, case, flush=True)
            result = measured(engine, binary, 'codex', case, permission, text,
                              no_plugins=mode == 'disabled', diagnostic=mode == 'refuse-only')
            report, capture, phases = result
            results.append(summary(mode, case, result))
            if mode == 'disabled':
                try:
                    assess(case, result)
                except AssertionError as exc:
                    failures.append(case)
                    print('Strict check failed', str(exc)[:100], flush=True)
                continue
            # Controls never count as clean turns. Show attribution separately.
            verify_stream(case, report, capture)
            require(not any(phases.values()), 'Unexpected control startup traffic')
            if mode == 'refuse-only':
                results.append('Local refusals (diagnostic only) ' + str(report['refused']))
                if (not report['refused'] or 'incomplete' in report['refused']
                        or not capture['other']):
                    failures.append('inconclusive refusal diagnostic')
                continue
            detail = capture['detail']
            controls.append(not any(phases.values()) and capture['drops'] == 0 and
                            capture['other'] == 12 and detail.get('pairs') == 6 and
                            detail.get('unknown_sizes') == detail.get('transport_bytes') == 0 and
                            detail.get('types') == {'v4.lo.tcp.to-proxy1.syn': 3,
                                                    'v4.lo.tcp.from-proxy1.rst-ack': 3})
    if controls != [True, True]:
        failures.append('default behaviour not reproduced on both controls')
    return failures


def delegated_cases(engine, binary, name, results):
    from turn_delegation import handoff

    def exercise(case, permission, marker):
        result = measured(engine, binary, name, case, permission, marker, no_plugins=name=='codex')
        report, capture, _ = result
        assess(case, result)
        require(capture.get('paired_packets', 0) * 2 == capture['packets'] and
                capture.get('checked_requests') == report['requests'], 'Missing independent task evidence')
        results.append(summary(name, case, result) +
                       f" verified={capture['checked_requests']} packet_pairs={capture['paired_packets']}")

    for case in CASES:
        handoff(name, case, exercise)
    return []


def main():
    comparison = sys.argv[1:] == ['--plugins']
    agy = sys.argv[1:] == ['--agy']
    delegated = sys.argv[1:] == ['--delegation']
    require(comparison or agy or delegated or len(sys.argv) == 1, 'Unknown native lab')
    engine = docker()
    failures = []
    results = []
    for name in (('codex',) if comparison else ('agy',) if agy else CLIENTS):
        with tempfile.TemporaryDirectory(dir=HERE.parent) as tmp:
            try:
                binary = download(name, Path(tmp))
                failed = (delegated_cases(engine, binary, name, results) if delegated
                          else plugin_comparison(engine, binary, results) if comparison
                          else run_cases(engine, binary, name, results))
                if failed:
                    failures.append(name + ' ' + ','.join(failed))
            except Exception as exc:
                failures.append(name)
                print(name, 'INCOMPLETE', type(exc).__name__, str(exc)[:180], flush=True)
    print('E1 packet summary (bytes refer to extra TCP/UDP data only)', *results, sep='\n', flush=True)
    if failures:
        raise SystemExit('E1 native lab incomplete. ' + ' / '.join(failures))
    print('E1 DELEGATED LABELS AND LINUX PACKET CHECKS PASS (8 cases)' if delegated else
          'ANTIGRAVITY LINUX FOUR STRICT CASES PASS' if agy else
          'CODEX PLUGINS-OFF ONLY: FOUR STRICT CASES PASS. Default still failed.' if comparison else
          'E1 LINUX NATIVE TURNS AND PACKET CHECKS PASS', flush=True)


if __name__ == '__main__':
    raise SystemExit('Lab execution is disabled. Use os_launch.py --turns-check to check the offline package.')
