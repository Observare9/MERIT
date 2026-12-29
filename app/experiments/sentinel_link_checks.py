"""Exercise the Pi reader boundary without opening an SSH or sensor connection."""
from contextlib import nullcontext,redirect_stdout
from io import BytesIO,StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import sentinel_field as f
import sentinel_link as link
from sentinel_pack import build

TEST_TARGET='example@192.168.10.30'
START=1700000000


def inputs():
    return list(f.example('healthy'))[:5]


def payload(rows):
    return b''.join((f.encode(row)+'\n').encode() for row in rows)


class Baseline(unittest.TestCase):
    def assess(self,rows):
        return f.analyze(rows,START+86400)['baseline']['passed']

    def test_repeated_polls_but_advancing_source(self):
        self.assertTrue(self.assess(inputs()))
        self.assertFalse(self.assess(inputs()[:4]))
        self.assertFalse(self.assess([inputs()[0]|dict(scrape_s=r['scrape_s']) for r in inputs()]))

    def test_all_channels_required(self):
        for key in ['temperature_f','humidity_pct','collector','usb','sample_s']:
            rows=inputs()
            rows[2][key]=None
            self.assertFalse(self.assess(rows),key)

    def test_dropouts_and_clock_reversal(self):
        for field,val in [('usb',False),('collector',False),('sample_s',START+10),
                          ('temperature_f',89),('scrape_s',START+75)]:
            rows=inputs()
            rows[3][field]=val
            self.assertFalse(self.assess(rows),(field,val))

    def test_cadence_and_configured_bands(self):
        for shift in (-6,-5,0,5,6):
            rows=inputs()
            rows[3]['scrape_s']+=shift
            self.assertEqual(self.assess(rows),abs(shift)<=5)
        r=f.analyze(inputs(),START+120,{'temperature_f':[30,50]})
        self.assertFalse(r['baseline']['passed'])

    def test_kit_import(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)
            app=path/'sentinel.pyz'
            build(app)
            for subject,expected in [('healthy',0),('frozen',1)]:
                src=path/(subject+'.jsonl')
                src.write_bytes(payload(f.example(subject)))
                result=subprocess.run([sys.executable,'-I','-B','-S',str(app),'--review',str(src),
                    '--baseline','--out',subject],cwd=path,capture_output=True,timeout=12)
                self.assertEqual(result.returncode,expected,result.stderr)
                report=json.loads((path/subject/'report.json').read_bytes())
                self.assertEqual(report['baseline']['passed'],not expected)
                self.assertEqual(report['at_review']['status'],'stale')
                self.assertIn('Baseline checks',(path/subject/'index.html').read_text('utf8'))
            # Verify what would go through stdin in archive mode. No network.
            probe="""import sys
sys.path.insert(0,sys.argv[1])
import sentinel_link
sys.stdout.buffer.write(sentinel_link.source())"""
            self.assertEqual(subprocess.check_output([sys.executable,'-I','-B','-S','-c',probe,str(app)],
                             cwd=path,timeout=10),link.source())


class Link(unittest.TestCase):
    def test_transport_scoped(self):
        argv=link.command(TEST_TARGET,5)
        self.assertIn('BatchMode=yes',argv)
        self.assertIn('BatchMode=no',link.command(TEST_TARGET,5,True))
        for opt in ['StrictHostKeyChecking=yes','UpdateHostKeys=no','ClearAllForwardings=yes','-a','-T','-x']:
            self.assertIn(opt,argv)
        self.assertEqual(argv[argv.index(TEST_TARGET)+1:],
                         ['python3','-I','-B','-S','-u','-','--pi-local','--count','5'])
        self.assertEqual(link.source(),(HERE/'sentinel_capture.py').read_text('utf8').encode())
        run=subprocess.run([sys.executable,'-I','-B','-S','-u','-','--help'],input=link.source(),
                           capture_output=True,timeout=10)
        self.assertEqual(run.returncode,0)
        self.assertIn(b'--pi-local',run.stdout)

    def test_invalid_targets_and_count(self):
        with patch('subprocess.Popen',side_effect=AssertionError('Unexpected launch')):
            for target in ['user@localhost','user@127.0.0.1','user@example.org','user@8.8.8.8',
                           '-o@10.0.0.1','user@10.0.0.1:22','user@10.0.0.1 extra','user@169.254.1.2']:
                with self.assertRaises(ValueError):
                    link.command(target,5)
            for n in [0,True,65,1.5,'5']:
                with self.assertRaises(ValueError):
                    link.command(TEST_TARGET,n)

    def test_broken_transport(self):
        row=inputs()[0]
        cases=[b'',b'bad banner\n',b'X'*513,payload([row])+b'junk',payload([row])[:-1],
               payload([row|{'unknown':1}]),payload([row|{'collector':1}])]
        for data in cases:
            with self.assertRaises(ValueError):
                list(link.validated(BytesIO(data),1,lambda:START))
        for n in [-6,-5,5,6]:
            gen=link.validated(BytesIO(payload([row])),1,lambda:START+n)
            if abs(n)>5:
                with self.assertRaises(ValueError):
                    list(gen)
            else:
                self.assertEqual(list(gen),[row])

    def test_partial_data_survives_interruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'run'
            with patch.object(link,'remote',return_value=nullcontext(BytesIO(payload(inputs()[:1])))), \
                 patch.object(link.time,'time',return_value=START),redirect_stdout(StringIO()):
                with self.assertRaises(ValueError):
                    link.collect(folder,TEST_TARGET,5)
                self.assertEqual(json.loads((folder/'readings.jsonl').read_bytes()),inputs()[0])
                with self.assertRaises(FileExistsError):
                    link.collect(folder,TEST_TARGET,5)
                self.assertFalse((folder/'report.json').exists())

    def test_end_to_end_simulated_transport(self):
        rows=inputs()
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'run'
            argv=['tool','--lan',TEST_TARGET,'--baseline','--out',str(folder)]
            with patch.object(link,'remote',return_value=nullcontext(BytesIO(payload(rows)))) as trial, \
                 patch.object(sys,'argv',argv),patch.object(link.time,'time',
                     side_effect=[r['scrape_s'] for r in rows]+[START+120]),redirect_stdout(StringIO()):
                self.assertEqual(f.main(),0)
                trial.assert_called_once_with(TEST_TARGET,5,False)
            data=json.loads((folder/'report.json').read_bytes())
            self.assertFalse(data['hardware_verified'])
            self.assertTrue(data['baseline']['passed'])
            self.assertEqual(data['messages_sent'],0)
            for file in folder.iterdir():
                self.assertNotIn(TEST_TARGET,file.read_text('utf-8'))


if __name__=='__main__':
    unittest.main()
