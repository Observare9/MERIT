"""Check the Experiment 1 source bundle locally. Nothing is transferred."""
from pathlib import Path
import shutil
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from native_trial import app, require, stage
import check_index

BUILD = 'f9b108855c7eb4c3ac6df52f782b2a4360c50d102719867af8feba9a1db6cac7'
DRIVERS = ('experiments/os_lab.py', 'experiments/os_capsule.py', 'experiments/native_trial.py',
           'experiments/socket_monitor.py', 'experiments/advisor_trial.py', 'test_browser_http.py',
           'source-files.txt')


TURNS = ('experiments/turn_trial.py', 'experiments/turn_capture.py',
         'experiments/turn_delegation.py',
         'experiments/turn_gate.py', 'experiments/turn_linux.py')


def package(folder, turns=False):
    runtime = folder / 'source'
    runtime.mkdir()
    stage(runtime)
    require(app.desktop_fingerprint(runtime) == BUILD, 'Runtime changed. Review the sources and generated icons.')
    manifest = sorted(check_index.app_manifest(app.HERE) + ['source-files.txt'])
    for rel in DRIVERS + (TURNS if turns else ()):
        if rel == 'source-files.txt':
            (runtime / rel).write_text('\n'.join(manifest) + '\n', encoding='utf8', newline='\n')
            continue
        item = app.HERE / rel
        require(item.resolve() == item and rel in manifest, 'Invalid control file')
        shutil.copyfile(item, runtime / rel)
    out = folder / 'fixture.zip'
    with zipfile.ZipFile(out, 'x', zipfile.ZIP_DEFLATED) as archive:
        for item in sorted(runtime.rglob('*')):
            if not item.is_file():
                continue
            rel = item.relative_to(runtime).as_posix()
            data = item.read_bytes()
            if rel not in ('web/icon192.png', 'web/icon512.png'):
                check_index.validate(rel, '100644', data, manifest)
            if rel.endswith('.py'):
                compile(data, rel, 'exec')
            archive.writestr(rel, data)
        count = 116 + (len(TURNS) if turns else 0)
        require(len(archive.namelist()) == count, 'Unexpected package size')
    print('Runtime', BUILD, count, 'checked files', flush=True)
    return out


CHECKS = ('--check', '--turns-check', '--delegation-check', '--plugins-check', '--agy-check')


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in CHECKS:
        raise SystemExit('Offline package checks only. Choose one of ' + ', '.join(CHECKS))
    with tempfile.TemporaryDirectory() as folder:
        archive = package(Path(folder), turns=sys.argv[1] != '--check')
        with zipfile.ZipFile(archive) as z:
            require(z.testzip() is None, 'Corrupt package')
    print('Local checks only. No SSH or Docker execution.')


if __name__ == '__main__':
    main()
