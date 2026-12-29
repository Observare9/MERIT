"""Independent notification model, clock checks, ordered exercises and archive parity."""
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import sentinel_field as field
import sentinel_watch as w
from sentinel_pack import build

START=1700000000


def oracle(seq):
    # Adapted from Claude's generic exercise. R repeats the identical poll
    # without advancing time. A and B are the two independent high alarms.
    out=[]
    seen=None
    good=0
    for i,s in enumerate(seq):
        if s=='R':
            continue
        if s=='H':
            if seen is not None:
                good+=1
                if good==2:
                    out.append(('recovery',i))
                    seen=None
            continue
        good=0
        if seen is None:
            seen=set()
            out.append(('alert',i))
        elif s in 'AB' and s not in seen:
            out.append(('escalation',i))
        if s in 'AB':
            seen.add(s)
    return out


def poll(at,stamp,usb=True):
    return dict(scrape_s=START+at,sample_s=START+stamp,collector=True,usb=usb,
                temperature_f=73,humidity_pct=45)


class OracleTest(unittest.TestCase):
    def test_hand_examples(self):
        cases=dict(HRH=[],MHRH=[('alert',0),('recovery',3)],AHRR=[('alert',0)],
                   AHXHH=[('alert',0),('recovery',4)],ABAB=[('alert',0),('escalation',1)],
                   XAMA=[('alert',0),('escalation',1)],AHAHH=[('alert',0),('recovery',4)],
                   ABHHBA=[('alert',0),('escalation',1),('recovery',3),('alert',4),('escalation',5)])
        for seq,expected in cases.items():
            self.assertEqual(oracle(seq),expected,seq)

    def test_independent_model(self):
        with tempfile.TemporaryDirectory() as tmp,w.connection(':memory:') as db:
            p=Path(tmp)/'initial.db'
            w.watch(p,temperature_f=(60,80),humidity_pct=(30,65))
            with w.connection(p) as src:
                src.backup(db)
            clean=db.execute('SELECT state FROM stream').fetchone()[0]
            for seq in product('HRXMAB',repeat=5):
                with db:
                    db.execute('DELETE FROM preview')
                    db.execute('DELETE FROM notices')
                    db.execute('UPDATE stream SET state=?',(clean,))
                old=None
                for i,s in enumerate(seq):
                    if s=='R':
                        if old:
                            w.update(db,old['scrape_s'],old)
                        continue
                    row=poll(i*10,i*10,s!='X')
                    if s=='M':
                        row['temperature_f']=None
                    if s=='A':
                        row['temperature_f']=86
                    if s=='B':
                        row['humidity_pct']=83
                    w.update(db,row['scrape_s'],row)
                    old=row
                actual=[(k,(sec-START)//10) for k,sec in db.execute('SELECT kind,at_s FROM preview ORDER BY n')]
                self.assertEqual(actual,oracle(seq),seq)

    def test_reference_clocks(self):
        inputs=[(100,90),(110,90),(120,None),(130,140),(140,135),(150,120),(145,142),
                (160,142),(220,200),(281,200)]
        self.assertEqual(list(field.clocks(inputs)),[[],['repeat'],['missing'],['future'],[],
                         ['rollback'],['backward_poll'],[],[],['long_gap','repeat']])
        self.assertEqual(list(field.clocks([(100,90),(95,94),(101,92)])),[[],['backward_poll'],[]])


class FieldTests(unittest.TestCase):
    def test_pending_display_until_two_unambiguous_samples(self):
        from sentinel_view import render
        rows=[poll(100,90),poll(110,90,False),poll(120,90),poll(130,115),poll(140,125)]
        report=field.analyze(rows,START+140)
        self.assertEqual(report['at_review']['status'],'healthy')
        self.assertTrue(report['review_open'])
        page=render(report|dict(source='Synthetic exercise',hardware_verified=False,messages_sent=0))
        self.assertEqual(page.count('Recovery pending'),2)
        result=field.analyze(rows+[poll(150,135)],START+150)
        self.assertFalse(result['review_open'])
        self.assertEqual(result['preview']['recoveries'],1)

    def exercise(self,seq):
        records=[]
        last=None
        for at,stamp in seq:
            if stamp is not None:
                last=stamp
            records.append(poll(at,last,stamp is not None))
        return field.analyze(records,records[-1]['scrape_s'])['assessment']

    def test_ten_ordered_vectors(self):
        p=[(0,0),(30,30),(60,None),(90,None)]
        tail=[(120,30),(150,150),(180,180)]
        cases=[p+tail,p+[(120,30),(180,30),(210,210),(240,210),(300,300)],
               p[:3]+[(89,None),(119,30),(149,149),(179,179)],
               p+tail[:2]+[(211,211)],[(0,0),(30,0)]+p[2:]+[(120,0)]+tail[1:],
               p[:3]+[(90,30),(120,None)]+tail[1:],
               p+[(120,120),(150,30),(180,180)],
               p+[(120,30),(150,None),(180,None),(210,30),(240,240),(270,270)],
               p+tail[:2]+[(180,150)],p+tail[:2]+[(180,30)]]
        for n,seq in enumerate(cases):
            with self.subTest(n=n):
                a=self.exercise(seq)
                self.assertEqual(a['ordered'],n<2)
                self.assertNotEqual(a['result'],'Complete replay')

    def test_only_sustained_example_qualifies(self):
        for name in ['recovery','fast','healthy','collector','frozen','flapping']:
            data=field.analyze(field.example(name),START+450)
            self.assertEqual(data['assessment']['result']=='Complete replay',name=='recovery',name)
            self.assertEqual(data['preview']['open'],name=='frozen',name)

    def test_link_and_clock_required(self):
        report=field.analyze(field.example('recovery'),START+450)
        events=report['events']
        for wrong in [events[:1],events+events,events[::-1],
                      [events[0],events[1]|dict(episode=2)],
                      [events[0],events[1]|dict(at_s=START+300)]]:
            self.assertFalse(field.evaluate(report['rows'],wrong)['ordered'])

    def test_no_claim_of_stale_age_for_missing_timestamps(self):
        rows=[r if r['usb'] else r|{'sample_s':None} for r in field.example('recovery')]
        result=field.analyze(rows,START+450)['assessment']
        self.assertFalse(result['stale_during_loss'])
        self.assertNotEqual(result['result'],'Complete replay')

    def test_nested_outages_cannot_extend_first_duration(self):
        rows=list(field.example('flapping'))
        a=field.analyze(rows,START+450)['assessment']
        self.assertEqual(a['observed_loss_s'],150)
        self.assertEqual(a['problems'],['A second interruption occurred'])
        self.assertFalse(a['checks']['Two new readings'])
        for k in ['collector','usb']:
            data=rows.copy()
            data[4]=rows[4]|{k:None}
            a=field.analyze(data,START+450)['assessment']
            self.assertFalse(a['ordered'])
            self.assertEqual(a['observed_loss_s'],0)

    def test_distinct_incidents_stay_separate(self):
        rows=[]
        for offset in range(0,1800,600):
            for row in field.example('recovery'):
                rows.append(row|dict(sample_s=row['sample_s']+offset,scrape_s=row['scrape_s']+offset))
        data=field.analyze(rows,rows[-1]['scrape_s'])
        self.assertFalse(data['assessment']['ordered'])
        self.assertEqual(data['assessment']['observed_loss_s'],150)
        self.assertFalse(data['assessment']['checks']['Linked phone preview'])

    def test_old_report_retains_capture_results(self):
        data=field.analyze(field.example('recovery'),START+99999)
        self.assertTrue(data['assessment']['ordered'])
        self.assertEqual(data['at_review']['status'],'stale')
        self.assertTrue(data['review_open'])
        self.assertFalse(data['preview']['open'])

    def test_conflict_bad_input_and_duplicate(self):
        rows=list(field.example('recovery'))
        for record in [rows[0]|dict(note='unexpected'),poll(0,10),poll(0,0)|dict(usb=1)]:
            with self.assertRaises(ValueError):
                field.analyze([record],START+10)
        with self.assertRaises(ValueError):
            field.analyze([],START)
        with self.assertRaises(ValueError):
            field.analyze(rows[::-1],START+450)
        for r in [rows[0],rows[0]|dict(humidity_pct=55)]:
            result=field.analyze([r]+rows,START+450)
            self.assertFalse(result['assessment']['ordered'])

    def test_unknown_values_cannot_prove_usb_loss(self):
        rows=list(field.example('recovery'))
        for k in ['usb','collector']:
            changed=[r|{k:None} if not r['usb'] else r for r in rows]
            self.assertFalse(field.analyze(changed,START+450)['assessment']['ordered'])

    def test_capture_has_durable_partial_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            with patch.object(field.sentinel_capture,'read',side_effect=[poll(0,0),KeyboardInterrupt]), \
                 patch.object(field.time,'sleep'),patch('builtins.print'),self.assertRaises(KeyboardInterrupt):
                field.capture(p,2)
            self.assertEqual(json.loads((p/'readings.jsonl').read_bytes()),poll(0,0))
            with self.assertRaises(FileExistsError):
                field.capture(p,2)

    def test_portable_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            app=p/'sentinel.pyz'
            self.assertEqual(build(app),build(p/'other.pyz'))
            (p/'sentinel_watch.py').write_text("raise RuntimeError('unexpected import')",encoding='ascii')
            def run(folder,*flags,code=0):
                r=subprocess.run([sys.executable,'-I','-B','-S',str(app),'--out',folder,*flags],
                                 cwd=p,capture_output=True,timeout=15)
                self.assertEqual(r.returncode,code,r.stderr)
            run('run','--demo','recovery','--require-complete')
            index=p/'run'/'index.html'
            html=index.read_text('utf8')
            self.assertIn('Synthetic exercise',html)
            self.assertNotIn('<script',html)
            self.assertIn("default-src 'none'",html)
            self.assertEqual(html.count('<tr>'),17)
            run('run','--demo','healthy',code=2)
            self.assertEqual(index.read_text('utf8'),html)
            run('second','--review',str(p/'run'/'readings.jsonl'))
            data=json.loads((p/'second'/'report.json').read_bytes())
            self.assertFalse(data['hardware_verified'])
            self.assertEqual(data['messages_sent'],0)
            self.assertEqual(data['source'],'Imported capture')
            run('miss','--demo','frozen','--require-complete',code=1)
            run('bad','--review',str(index),code=2)
            self.assertFalse((p/'bad').exists())


if __name__=='__main__':
    unittest.main()
