"""Local checks for the package and the observer acceptance rules. Never starts Docker."""
import io
import json
import runpy
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os_capsule
import os_lab
import os_launch
import native_trial


class LabChecks(unittest.TestCase):
    def capture(self, phase='worker', count=0, tags=(), drops=0):
        result = dict(packets=count, tags=list(tags), drops=drops, octets=count * 60)
        with redirect_stdout(io.StringIO()):
            os_lab.check_capture(lambda _: None, lambda: result, phase)

    def test_monitor_controls(self):
        self.capture()
        for phase in ('before', 'after'):
            markers = ('TCP-' + phase, 'UDP-' + phase)
            self.capture(phase, 12, markers)
            for received in ((), markers[:1], markers[1:], (*markers, 'TCP-sibling')):
                with self.assertRaises(AssertionError):
                    self.capture(phase, 12, received)
            with self.assertRaises(AssertionError):
                self.capture(phase, 0, markers)
        with self.assertRaises(AssertionError):
            self.capture(count=1)
        with self.assertRaises(AssertionError):
            self.capture(drops=1)

    def test_missing_denial(self):
        for bad in ({'block': 'socket.__new__'}, {'result': 'sent'}, {'block': 'job-limit'}):
            with self.assertRaises(AssertionError):
                os_lab.check_denials((lambda _: None, lambda: bad))
        sequence = iter([{'block': 'kernel'}, {'block': 'kernel'}, {'kernel': ['EPERM'] * 4}])
        with self.assertRaises(AssertionError):
            os_lab.check_denials((lambda _: None, lambda: next(sequence)))

    def test_no_unsafe_extraction(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(RuntimeError):
                os_capsule.load_files(Path(folder), {'../outside': 'YQ=='})
            with self.assertRaises(ValueError):
                os_capsule.load_files(Path(folder), {'malformed': '$'})

    def test_commands(self):
        class Stub:
            stdin = io.BytesIO()
            stdout = io.BytesIO()
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def wait(self, timeout): return 0
            def poll(self): return 0

        for role in ('worker', 'watch', 'before', 'after', 'sibling'):
            network = 'container:merit-e1-test' if role in ('worker', 'before', 'after') else 'none'
            with patch.object(subprocess, 'Popen', return_value=Stub()) as proc:
                with os_lab.container((['docker'], 'test-image'), role, network):
                    pass
            cmd = proc.call_args.args[0]
            self.assertEqual(cmd[cmd.index('--network')+1], network)
            self.assertNotIn('--privileged', cmd)
            self.assertTrue({'--read-only', '--rm', '--cap-drop', 'ALL', 'no-new-privileges=true'} <= set(cmd))
            self.assertFalse({'--mount', '-v', '--volume', '--publish', '--pid'} & set(cmd))
            self.assertEqual('NET_RAW' in cmd, role == 'watch')
            if role != 'watch':
                self.assertIn('65534:65534', cmd)

    def test_checked_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(os_launch.package(root)) as archive:
                self.assertIsNone(archive.testzip())
                archive.extractall(root / 'verify')
                self.assertEqual(os_lab.app.desktop_fingerprint(root / 'verify'), os_launch.BUILD)
                self.assertFalse(any(Path(name).suffix in ('.db', '.log', '.json', '.env')
                                     for name in archive.namelist()))
            os_capsule.load_files(root / 'worker', json.loads(json.dumps(os_lab.payload())))
            self.assertEqual(os_lab.app.desktop_fingerprint(root / 'worker'), os_launch.BUILD)

    def test_rejects_remote_and_extra_arguments_before_staging(self):
        with patch.object(os_launch, 'package') as stage:
            for args in ([], ['--vps'], ['--turns-vps'], ['--delegation-vps'],
                         ['--plugins-vps'], ['--agy-vps'], ['--unknown-check'],
                         ['--check', '--vps'], ['--check', 'destination']):
                with self.subTest(args=args), patch.object(sys, 'argv', ['os_launch.py', *args]):
                    with self.assertRaisesRegex(SystemExit, 'Offline package checks only'):
                        os_launch.main()
            stage.assert_not_called()

    def test_base_check_stays_local_and_removes_bundle(self):
        with patch.object(sys, 'argv', ['os_launch.py', '--check']), \
                patch.object(os_launch, 'package', wraps=os_launch.package) as stage, \
                patch('socket.socket', side_effect=AssertionError('unexpected socket')), \
                patch('subprocess.Popen', side_effect=AssertionError('unexpected process')):
            os_launch.main()
            self.assertIs(stage.call_args.kwargs['turns'], False)
            self.assertFalse(stage.call_args.args[0].exists())

    def test_rejects_changed_runtime_and_corrupt_archive(self):
        with patch.object(sys, 'argv', ['os_launch.py', '--check']):
            with patch.object(os_launch, 'BUILD', '0' * 64):
                with self.assertRaisesRegex(AssertionError, 'Runtime changed'):
                    os_launch.main()
            with patch.object(zipfile.ZipFile, 'testzip', return_value='bad.py'):
                with self.assertRaisesRegex(AssertionError, 'Corrupt package'):
                    os_launch.main()

    def test_direct_lab_scripts_do_not_start_docker(self):
        with patch('socket.socket', side_effect=AssertionError('unexpected socket')), \
                patch('subprocess.Popen', side_effect=AssertionError('unexpected process')):
            for name in ('os_lab.py', 'turn_linux.py'):
                with self.subTest(name=name), self.assertRaisesRegex(SystemExit, 'Lab execution is disabled'):
                    runpy.run_path(str(Path(__file__).with_name(name)), run_name='__main__')

    @unittest.skipUnless(sys.platform == 'win32', 'Local Windows transport regression')
    def test_approved_path_locally(self):
        def windows_probes(channel):
            write, read = channel
            for route in ('tcp', 'udp'):
                write(dict(op=route))
                self.assertEqual(read(), {'block': 'socket.__new__'})

        with os_lab.child(os_lab.observe) as witness:
            ports = os_lab.receive(witness)
            with native_trial.native('guarded', ports) as channel:
                os_lab.exercise(channel, witness, ports[0], 25, windows_probes)
            self.assertEqual(os_lab.sample(witness), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
