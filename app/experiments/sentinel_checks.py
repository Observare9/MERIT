"""No physical node, external alerts, credentials or journal required."""
from concurrent.futures import ThreadPoolExecutor
import io
import http.server
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import sentinel_capture as src
import sentinel_loop as lab
import sentinel_watch as w

BASE=1700000000
raw=f'{src.TEMP} 25\n{src.RH} 45\n{src.USB} 1\n{src.STAMP} {BASE}.5\n'.encode()


class RecoveryTiming(unittest.TestCase):
    """Synthetic readings at 30 s polls and 60 s acquisition."""

    def test_cached_reconnect_preview_is_stricter_than_raw_reading(self):
        # No names or field input. These scoreboard cases distinguish early
        # clearance from a correct hold even when all scores are complete.
        for case,tail,clear in [
            ('equal',[(130,120),(140,130),(150,140)],150),
            ('lag',[(130,115),(140,125),(150,135)],150),
            ('duplicate',[(130,125),(140,125),(150,145)],150),
            ('second loss',[(130,125),(140,None),(150,125),(160,125),
                            (170,145),(180,155),(190,165)],190),
            ('no moving cutoff',[(130,90),(140,125),(150,135)],150),
            ('two fresh',[(130,125),(140,135)],140)]:
            with self.subTest(case=case),tempfile.TemporaryDirectory() as root:
                p=Path(root)/'preview.db'
                for at,stamp in [(100,90),(110,None),(120,90)]+tail:
                    w.watch(p)
                    with w.connection(p) as db:
                        r=lab.frame(at,stamp if stamp is not None else last,usb=int(stamp is not None))
                        result=w.update(db,BASE+at,r)
                        if stamp is not None:
                            last=stamp
                        if case=='lag' and at==130:
                            self.assertEqual(result['status'],'healthy')
                        self.assertEqual(w.preview_counts(db)['open'],110<=at<clear,(case,at))
                with w.connection(p) as db:
                    self.assertEqual([tuple(x) for x in db.execute('SELECT kind,at_s FROM preview ORDER BY n')],
                                     [('alert',BASE+110),('recovery',BASE+clear)])

    def test_conflicting_sample_resets_preview_streak(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'preview.db'
            w.watch(path)
            with w.connection(path) as db:
                for at,stamp in [(100,90),(110,90),(120,90),(130,125),(140,125),(150,145),(160,155)]:
                    r=lab.frame(at,stamp,usb=int(at!=110),rh=47 if at==140 else 45)
                    w.update(db,BASE+at,r)
                    self.assertEqual(w.preview_counts(db)['open'],110<=at<160)

    def test_source_phase_sweep(self):
        # Sweep every integer offset, including an acquisition simultaneous
        # with the last stale poll. That boundary sample cannot prove recovery.
        with tempfile.TemporaryDirectory() as tmp,w.connection(':memory:') as db:
            path=Path(tmp)/'reference.db'
            w.watch(path)
            with w.connection(path) as disk:
                disk.backup(db)
            clean=db.execute('SELECT state FROM stream').fetchone()[0]
            for offset in range(60):
                for kind in ('usb','collector','missing','silence','frozen','rollback'):
                    for duration in (120,180,240):
                        with self.subTest(offset=offset,kind=kind,duration=duration):
                            self.rehearse(db,clean,offset,kind,duration)

    def rehearse(self,db,clean,offset,kind,duration):
        with db:
            db.execute('DELETE FROM preview')
            db.execute('DELETE FROM notices')
            db.execute('UPDATE stream SET state=?',(clean,))
        for sec in range(0,181,30):
            stamp=sec-(sec+offset)%60
            row=lab.frame(sec,stamp)
            self.assertEqual(w.update(db,BASE+sec,row)['status'],'healthy')
        stop=180+duration
        for sec in range(210,stop+1,30):
            if kind=='silence':
                w.update(db,BASE+sec)
                continue
            n=lab.frame(sec,stamp)
            if kind=='usb':
                n['usb']=False
            elif kind=='collector':
                n['collector']=False
            elif kind=='missing':
                n['humidity_pct']=None
            elif kind=='rollback':
                n['sample_s']-=60
            w.update(db,BASE+sec,n)
        if kind=='frozen' and stop-stamp==120:
            self.assertFalse(w.preview_counts(db)['open'])
            self.assertEqual(w.update(db,BASE+stop+1)['status'],'stale')
        self.assertTrue(w.preview_counts(db)['open'])
        for sec in range(stop+30,stop+91,30):
            stale=w.update(db,BASE+sec,lab.frame(sec,stamp))
            self.assertEqual(stale['status'],'stale')
            self.assertTrue(w.preview_counts(db)['open'])
        new=set()
        for sec in range(stop+120,stop+241,30):
            sample=sec-(sec+offset)%60
            w.update(db,BASE+sec,lab.frame(sec,sample))
            if sample>stop+90:
                new.add(sample)
            counts=w.preview_counts(db)
            self.assertEqual(counts['alerts'],1)
            self.assertEqual(counts['recoveries'],int(len(new)>=2))
            self.assertEqual(counts['open'],len(new)<2)
        self.assertGreaterEqual(len(new),2)
        self.assertEqual(db.execute('SELECT COUNT(DISTINCT episode) FROM preview').fetchone()[0],1)

    def test_collector_silence_and_sensor_freeze(self):
        for mode in ('silent','frozen'):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory(prefix='sentinel-lab-') as root:
                with lab.process(root,'watch') as (call,kill):
                    for at in range(7,128,30):
                        self.assertEqual(lab.ingest(call,lab.frame(at,at//60*60))['status'],'healthy')
                    if mode=='silent':
                        deadline=127+60
                    else:
                        for at in range(157,240,30):
                            self.assertEqual(lab.ingest(call,lab.frame(at,120))['status'],'healthy')
                        deadline=120+120
                    self.assertEqual(call('observe',BASE+deadline)['status'],'healthy')
                    kill()
                with lab.process(root,'watch') as (call,kill):
                    result=call('observe',BASE+deadline+1)
                    self.assertEqual(result['status'],'stale')
                    self.assertIn('scrape_stale' if mode=='silent' else 'sample_stale',result['issues'])
                    self.assertEqual(call('preview')['alerts'],1)
                    kill()
                with lab.process(root,'watch') as (call,_):
                    for delta in (2,32,62):
                        self.assertEqual(lab.ingest(call,lab.frame(deadline+delta,120))['status'],'stale')
                    self.assertEqual(call('preview'),dict(alerts=1,escalations=0,recoveries=0,open=True))

    def test_restart_at_every_recovery_step(self):
        # An identical temperature is allowed. Only advancing source time
        # counts as a distinct sample for closing the preview.
        baseline=[lab.frame(at,at//60*60) for at in range(7,128,30)]
        loss=[lab.frame(at,120,usb=0) for at in range(157,308,30)]
        recovery=[lab.frame(337,120),lab.frame(367,360),lab.frame(397,360),lab.frame(427,420)]
        rows=baseline+loss+recovery
        for split in range(len(baseline),len(rows)+1):
            with self.subTest(split=split),tempfile.TemporaryDirectory(prefix='sentinel-lab-') as root:
                with lab.process(root,'watch') as (call,kill):
                    for row in rows[:split]:
                        lab.ingest(call,row)
                    saved=call('preview')
                    kill()
                with lab.process(root,'watch') as (call,_):
                    self.assertEqual(call('preview'),saved)
                    for i in range(split-1,len(rows)):
                        # Redeliver the last committed poll following the restart.
                        state=lab.ingest(call,rows[i])
                        if i==len(baseline)+len(loss):
                            self.assertEqual(state['status'],'stale')
                        self.assertEqual(call('preview'),dict(alerts=int(i>=len(baseline)),
                            escalations=0,recoveries=int(i==len(rows)-1),
                            open=len(baseline)<=i<len(rows)-1))
                with w.connection(Path(root)/'watch.db') as db:
                    self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                    start,end=db.execute('SELECT episode,kind,at_s FROM preview ORDER BY n')
                    self.assertEqual(start[0],end[0])
                    self.assertEqual(tuple(start[1:]),('alert',BASE+157))
                    self.assertEqual(tuple(end[1:]),('recovery',BASE+427))


class Capture(unittest.TestCase):
    def test_collector_misses_sample_immediately_before_disconnect(self):
        # Exercise a real HTTP client against a disposable loopback port only.
        requests=[]
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_GET(self):
                requests.append(self.path)
                at=(len(requests)-1)*30
                stamp=60 if at in (90,120) else at//60*60
                body=(f'{src.TEMP} 25\n{src.RH} 45\n{src.STAMP} {BASE+stamp}\n'
                      f'{src.USB} {int(at!=90)}\nprivate_series 999\n').encode()
                self.send_response(503 if at==60 else 200)
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        real=src.http.client.HTTPConnection
        rows=[]
        with http.server.HTTPServer(('127.0.0.1',0),Handler) as server:
            def local(host,port,timeout):
                self.assertEqual((host,port),('127.0.0.1',9105))
                return real(host,server.server_port,timeout=timeout)
            thread=threading.Thread(target=server.serve_forever,args=(.05,),daemon=True)
            thread.start()
            try:
                with patch.object(src.http.client,'HTTPConnection',local),patch.object(src,'time') as clock:
                    for i in range(13):
                        clock.time.return_value=BASE+i*30
                        rows.append(src.read())
            finally:
                server.shutdown()
                thread.join(3)
        self.assertEqual(requests,['/metrics']*13)
        self.assertIs(rows[2]['collector'],False)
        raw_data=''.join(w.encode(row)+'\n' for row in rows).encode()
        self.assertNotIn(b'private_series',raw_data)
        result=lab.review(io.BytesIO(raw_data),BASE+360)
        self.assertTrue(result['observations']['cached_reconnect_held'])
        self.assertTrue(result['observations']['second_new_reading'])
        self.assertEqual(result['phone_preview'],dict(alerts=1,escalations=0,recoveries=1,open=False))

    def test_normalized(self):
        self.assertEqual(src.snapshot(b'# HELP ignored\nsecret 42\n'+raw,BASE),lab.frame(0,0))
        labelled=b'\n'.join(x.replace(b' ',b'{node="sentinel-01"} ') for x in raw.splitlines())
        self.assertEqual(src.snapshot(labelled,BASE),lab.frame(0,0))

    def test_unknowns(self):
        r=src.snapshot(b'sentinel_temperature_celsius NaN\n',BASE)
        self.assertTrue(r['collector'])
        self.assertIsNone(r['temperature_f'])
        self.assertIsNone(r['sample_s'])
        self.assertIsNone(r['usb'])

    def test_reject_ambiguous(self):
        for data in [b'',raw+raw,b'x'*262145,raw.replace(b'25',b'-500'),
                     raw.replace(b'45',b'104'),raw.replace(b'000.5',b'001.5'),
                     raw.replace(b' 25',b'{node="other"} 25'),
                     raw.replace(b' 25',b'{node="sentinel-01"} 25')]:
            with self.subTest(size=len(data)),self.assertRaises(ValueError):
                src.snapshot(data,BASE)

    def test_local_only(self):
        with patch.object(src.http.client,'HTTPConnection') as factory,patch.object(src.time,'time',return_value=BASE):
            response=factory.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=raw
            response.length=0
            self.assertEqual(src.read(),lab.frame(0,0))
            factory.assert_called_once_with('127.0.0.1',9105,timeout=4)
            response.status=302
            self.assertIs(src.read()['collector'],False)
            response.status=200
            response.read.return_value=raw+raw
            self.assertIsNone(src.read()['collector'])
            factory.return_value.request.side_effect=TimeoutError
            self.assertIs(src.read()['collector'],False)
            self.assertEqual(factory.return_value.close.call_count,4)

    def test_file_review(self):
        stream=io.BytesIO(b''.join((w.encode(lab.frame(s,s//60*60))+'\n').encode()
                                    for s in range(0,241,30)))
        data=lab.review(stream,BASE+301)
        self.assertEqual((data['rows'],data['distinct_advances'],data['source_age_s']),(9,5,61))
        self.assertEqual((data['last_scrape_status'],data['status']),('healthy','stale'))
        self.assertEqual(data['incidents'],1)
        for bad in (b'',b'{"k":1,"k":2}',b'x'*513):
            with self.assertRaises(ValueError):
                lab.review(io.BytesIO(bad),BASE)


class Watch(unittest.TestCase):
    def test_physical_rehearsal(self):
        def observed(rows):
            stream=io.BytesIO(b''.join((w.encode(r)+'\n').encode() for r in rows))
            return lab.review(stream,BASE+180)['observations']
        rows=[lab.frame(0,0),lab.frame(30,0,usb=0),lab.frame(60,0),lab.frame(90,90)]
        evidence=observed(rows)
        self.assertTrue(evidence['cached_reconnect_held'] and evidence['new_reading'])
        self.assertFalse(evidence['second_new_reading'])
        self.assertFalse(observed(rows+[lab.frame(120,90)])['second_new_reading'])
        self.assertTrue(observed(rows+[lab.frame(120,120)])['second_new_reading'])
        self.assertFalse(observed(rows+[lab.frame(120,120),lab.frame(150,120,usb=0)])['new_reading'])
        self.assertFalse(observed(rows[:2]+rows[3:])['cached_reconnect_held'])

    def test_contradiction_invalidates_tentative_clear(self):
        self.feed(0,0,31)
        self.assertEqual(self.feed(30,30)['status'],'healthy')
        conflicted=self.feed(60,30,32)
        self.assertEqual(conflicted['status'],'conflict')
        self.assertTrue(conflicted['held'])
        self.assertEqual(self.feed(90,90)['status'],'healthy')

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'state.db'
        w.watch(self.path,temperature_f=(60,80),humidity_pct=(30,65))
        self.db=self.enterContext(w.connection(self.path))

    def feed(self,*args,**changes):
        r=lab.frame(*args)|changes
        return w.update(self.db,r['scrape_s'],r)

    def test_cache_expiry(self):
        for s in range(0,121,30):
            self.assertEqual(self.feed(s,0)['status'],'healthy')
        self.assertEqual(w.update(self.db,BASE+121)['status'],'stale')
        self.assertEqual(self.feed(150,120)['status'],'stale')
        self.assertEqual(self.feed(180,180)['status'],'healthy')

    def test_restart_partial_channels_and_replay(self):
        first=self.feed(0,0,32,88)
        self.assertEqual(len(first['active']),2)
        self.assertTrue(self.feed(30,0,32,88,0)['held'])
        self.assertTrue(self.feed(60,60,humidity_pct=None)['held'])
        self.assertTrue(self.feed(90,60,temperature_f=None)['held'])
        self.assertTrue(self.feed(120,60)['held'])
        with w.connection(self.path) as db:
            self.assertEqual(w.report(db)['active'],first['active'])
        self.assertEqual(len(self.feed(150,150,25,78)['active']),1)
        self.assertEqual(self.feed(180,180)['active'],[])

    def test_conflict_survives_repeat(self):
        self.feed(0,0,31,78)
        self.assertEqual(self.feed(30,0)['status'],'conflict')
        self.assertEqual(self.feed(60,0,31,78)['status'],'conflict')
        self.assertEqual(self.feed(90,90)['status'],'healthy')
        self.assertEqual(self.feed(90,90,26)['status'],'conflict')
        self.assertEqual(self.feed(120,120)['status'],'healthy')

    def test_regression_and_invalid_clock(self):
        self.feed(30,30,31)
        self.assertTrue(self.feed(60,0)['held'])
        initial=w.load(self.db)
        with self.assertRaises(ValueError):
            self.feed(45,45)
        with self.assertRaises(ValueError):
            w.update(self.db,BASE+65,lab.frame(45,45))
        with self.assertRaises(ValueError):
            w.watch(self.path)
        self.assertEqual(w.load(self.db),initial)
        self.assertTrue(self.feed(90,30,31)['held'])
        self.assertEqual(self.feed(120,120)['status'],'healthy')

    def test_timer_and_failure_change(self):
        self.feed(0,0)
        self.assertEqual(w.update(self.db,BASE+60)['status'],'healthy')
        self.assertEqual(w.update(self.db,BASE+61)['status'],'stale')
        self.feed(90,90,usb=False)
        self.feed(120,120,collector=False)
        self.assertEqual(w.report(self.db)['notices'],{'pending':3})

    def test_duplicates(self):
        for i in range(100):
            self.feed(i*30,i//2*60,31)
            self.feed(i*30,i//2*60,31)
        self.assertEqual(w.report(self.db)['notices'],{'pending':1})

    def test_concurrent_senders(self):
        self.feed(0,0,31)
        barrier=threading.Barrier(4,timeout=5)
        def attempt(i):
            with w.connection(self.path) as db:
                barrier.wait()
                return w.claim(db)
        with ThreadPoolExecutor(4) as pool:
            notice,=filter(None,pool.map(attempt,range(4)))
        self.feed(30,30)
        self.assertIsNone(w.claim(self.db))
        for wrong in [None,notice|{'status':'healthy'},notice|{'id':'other'}]:
            with self.assertRaises(ValueError):
                w.confirm(self.db,notice,wrong)
        self.assertIsNone(w.claim(self.db))
        path=self.path.with_name('receiver.db')
        for i in range(2):
            self.assertEqual(w.witness(path,'store',notice),notice)
        with self.assertRaises(ValueError):
            w.witness(path,'store',notice|{'status':'healthy'})
        w.confirm(self.db,notice,w.witness(path,'lookup',notice))
        self.assertEqual(w.claim(self.db)['incident'],notice['id'])

    def test_restart(self):
        self.assertEqual(lab.demo()['confirmed'],6)

    def test_preview_flapping_restart_and_two_new_samples(self):
        with tempfile.TemporaryDirectory(prefix='sentinel-lab-') as root:
            with lab.process(root,'watch') as (call,kill):
                lab.ingest(call,lab.frame(0,0))
                for i in range(1,22):
                    lab.ingest(call,lab.frame(i*30,i*30,usb=i%2))
                self.assertEqual(call('preview'),dict(alerts=1,recoveries=0,escalations=0,open=True))
                kill()
            with lab.process(root,'watch') as (call,_):
                lab.ingest(call,lab.frame(660,630))
                self.assertTrue(call('preview')['open'])
                lab.ingest(call,lab.frame(690,690))
                self.assertEqual(call('preview'),dict(alerts=1,recoveries=1,escalations=0,open=False))
                lab.ingest(call,lab.frame(720,690,usb=0))
                self.assertEqual(call('preview')['alerts'],2)
            with w.connection(Path(root)/'watch.db') as db:
                a,b,c=db.execute('SELECT episode FROM preview ORDER BY n')
                self.assertEqual(a[0],b[0])
                self.assertNotEqual(b[0],c[0])

    def test_preview_new_danger_is_visible(self):
        self.feed(0,0,usb=False)
        self.feed(30,30,31)
        self.feed(60,60,31)
        self.feed(90,90,31,78)
        self.feed(120,120)
        self.feed(150,150,31,78)
        self.assertEqual(w.preview_counts(self.db),dict(alerts=1,escalations=2,recoveries=0,open=True))
        self.feed(180,180)
        self.feed(210,180)
        self.assertTrue(w.preview_counts(self.db)['open'])
        self.feed(240,240)
        self.assertFalse(w.preview_counts(self.db)['open'])

    def test_preview_gap_resets_recovery(self):
        self.feed(0,0,usb=False)
        self.feed(30,30)
        self.feed(120,120)
        self.assertTrue(w.preview_counts(self.db)['open'])
        self.feed(150,150)
        self.assertFalse(w.preview_counts(self.db)['open'])

    def test_crash_points(self):
        for where in ('before-send','after-store','before-commit','committed'):
            with self.subTest(where=where):
                lab.crash_test(where)


if __name__=='__main__':
    unittest.main()
