"""Synthetic desktop admissions and receipts. Only the ephemeral loopback stub listens."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import workspace_app as app

WHO = 'chatgpt:main:fixture'


class DesktopSafety(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, MERIT_ROOM_CALLS_PER_MINUTE='30',
                                     MERIT_CALLS_PER_MINUTE='60', MERIT_CALLS_PER_DAY='1440'))
        self.path = Path(self.enterContext(TemporaryDirectory())) / 'sample.db'
        self.server = self.enterContext(app.server(self.path, 0, {WHO: ('A','main','fixture')}))
        self.db = self.enterContext(closing(app.merit.connect(self.path, True)))
        self.room = app.rooms.create(self.db, dict(mode='selected', members=[WHO]),
                                     self.server.providers)['run']
        self.task = dict(run=self.room, provider=WHO, text='Sample', request_id='demo')

    def count(self, table):
        return self.db.execute('SELECT count(*) FROM ' + table).fetchone()[0]

    def reserve(self, room, now):
        with closing(app.merit.connect(self.path, True)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            app.budget.admit(db, room, now_ms=now)

    def test_titles_round_trip_and_similar_names_stay_distinct(self):
        titles = ['Măra’s Night Shelf — Vol. Ⅱ', 'Mǎra’s Night Shelf – Vol. II',
                  '“Quiet, Please…” 🤫 The ÉLAN Papers', '図書館の猫 🐈 «Notes & Naps»',
                  'Тихая Полка: lost/found №7', 'دفتر القمر 🌙 the moon’s Notebook',
                  "O'Neill", "O'NEILL", "O'Neill", 'é', 'e\u0301']
        runs = [app.merit.create(self.db, t) for t in titles]
        self.assertEqual(len(set(runs)), len(titles))
        self.assertEqual([app.merit.require_run(self.db,r)['title'] for r in runs], titles)

    def test_oversize_empty_and_conflicting_retry(self):
        with patch.object(app.consult, 'ask', return_value=('Demo','fixture','OK',{})) as ask:
            for text in (' ', 'a'*12001, '🐈'*12001):
                with self.assertRaises(ValueError):
                    app.measured_send(self.server,self.db,dict(self.task,text=text))
            self.assertEqual(self.count('dispatch_window'),0)
            os.environ['MERIT_ROOM_CALLS_PER_MINUTE']='1'
            for _ in range(2):
                app.measured_send(self.server,self.db,self.task)
            with self.assertRaisesRegex(ValueError,'conflict'):
                app.measured_send(self.server,self.db,dict(self.task,text='Changed'))
            with self.assertRaises(app.budget.Limit):
                app.measured_send(self.server,self.db,dict(self.task,request_id='next'))
            self.assertEqual((ask.call_count,self.count('dispatch_window'),self.count('sends')),(1,1,1))

    def test_rolling_edges_ties_and_clock_rollback(self):
        os.environ['MERIT_ROOM_CALLS_PER_MINUTE']='3'
        accepted=[]
        for t in [0,600,600,600,999,1000,1599,1600]:
            try:
                self.reserve(self.room, t * 60)
                accepted.append(True)
            except app.budget.Limit:
                accepted.append(False)
        self.assertEqual(accepted,[True,True,True,False,False,True,False,True])
        os.environ['MERIT_CALLS_PER_DAY']='5'
        app.setup(self.path)
        with self.assertRaises(app.budget.Limit):
            self.reserve('new',-100)
        with self.assertRaises(app.budget.Limit):
            self.reserve('new',86_399_999)
        self.reserve('new',86_400_000)
        self.assertEqual(self.count('dispatch_window'),5)

    def test_concurrent_rooms_exact_global_budget(self):
        os.environ['MERIT_CALLS_PER_MINUTE']='8'
        os.environ['MERIT_ROOM_CALLS_PER_MINUTE']='2'
        barrier=Barrier(13,timeout=15)
        def submit(i):
            barrier.wait()
            try:
                self.reserve(str(i%5),1234)
                return True
            except app.budget.Limit:
                return False
        with ThreadPoolExecutor(13) as workers:
            self.assertEqual(sum(workers.map(submit,range(13))),8)
        counts=Counter(r[0] for r in self.db.execute('SELECT room FROM dispatch_window'))
        self.assertEqual(sum(counts.values()),8)
        self.assertLessEqual(max(counts.values()),2)

    def test_limits_roll_back_metered_reservation_and_do_not_consume_a_retry(self):
        rev=app.budget.configure(self.db,self.server.history_nonce,
             dict(revision='',enable=True,ceiling='1',per_call='1',acknowledge=True))['revision']
        task=dict(self.task,run=app.merit.create(self.db,'metered'),provider='gemini',budget_revision=rev)
        self.server.providers={'gemini':('Gemini','flash')}
        with patch.object(app.consult,'ask',return_value=('Demo','fixture','OK',{})) as ask:
            for raw in ('-1','', '0', 'none', '1.1'):
                with patch.dict(os.environ,MERIT_CALLS_PER_DAY=raw), self.assertRaises(app.budget.Limit):
                    app.measured_send(self.server,self.db,task)
            self.assertEqual((ask.call_count,self.count('api_reservations'),self.count('sends')),(0,0,0))
            app.measured_send(self.server,self.db,task)
            self.assertEqual((ask.call_count,self.count('api_reservations')),(1,1))

    def test_overload_drains_fragments_within_a_fixed_budget(self):
        from unittest.mock import Mock
        # A split request must not leave unread headers at close. Even a
        # continuous stream cannot monopolize the accept loop.
        for chunks,wanted in (([b'GET ',b'/ HTTP/1.1',b'\r\n\r\n',b''],4),
                              ([b'x']*16,8),([b'x'*4096]*3,2)):
            sock=Mock()
            sock.recv.side_effect=chunks
            with patch.object(self.server.slots,'acquire',return_value=False), \
                 patch.object(app.time,'monotonic',return_value=2):
                self.server.process_request(sock,('127.0.0.1',1))
            self.assertEqual(sock.recv.call_count,wanted)
            self.assertEqual(sock.sendall.call_count,1)
            self.assertIn(b'503 Busy',sock.sendall.call_args.args[0])
            sock.close.assert_called_once()
        sock=Mock()
        with patch.object(self.server.slots,'acquire',return_value=False), \
             patch.object(app.time,'monotonic',side_effect=[1,1.2]):
            self.server.process_request(sock,('127.0.0.1',1))
        sock.recv.assert_not_called()
        sock.close.assert_called_once()
        self.assertEqual(self.count('sends'),0)

    def test_busy_service_restores_capacity_and_rejects_ambiguous_sizes(self):
        srv=self.server
        thread=Thread(target=srv.serve_forever,args=(.02,),daemon=True)
        thread.start()
        self.addCleanup(thread.join,3)
        self.addCleanup(srv.shutdown)
        def request(path, lengths=()):
            with closing(HTTPConnection('127.0.0.1',srv.server_port,timeout=4)) as conn:
                conn.putrequest('POST' if lengths else 'GET',path)
                for length in lengths:
                    conn.putheader('Content-Length',length)
                conn.endheaders()
                reply=conn.getresponse()
                reply.read()
                return reply.status
        for _ in range(48):
            self.assertTrue(srv.slots.acquire(blocking=False))
        try:
            self.assertEqual(request('/api/state'),503)
        finally:
            for _ in range(48):
                srv.slots.release()
        self.assertEqual(request('/api/state'),200)
        with srv.bulk:
            self.assertEqual(request('/api/restore',('1',)),429)
            self.assertEqual(request('/api/state'),200)
        for path, lengths in (('/api/archive/import',('94371841',)),('/api/restore',('33554433',)),
                              ('/api/document',('1600001',)),('/api/consult',('128001',)),
                              ('/api/consult',('3','4')),('/api/consult',('+2',))):
            self.assertEqual(request(path,lengths),413)
        self.assertEqual(request('/api/state'),200)
        self.assertEqual(self.count('sends'),0)

    def test_hundred_simultaneous_sends_and_interrupted_replies(self):
        seen=[]
        class Stub(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                seen.append(self.path)
                time.sleep(.12)
                if len(seen)%5 == 0:
                    self.close_connection=True
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'OK')
        stub=self.enterContext(HTTPServer(('127.0.0.1',0),Stub))
        thread=Thread(target=stub.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(thread.join,3)
        self.addCleanup(stub.shutdown)
        def mock(_person,_spec,text,**kwargs):
            with closing(HTTPConnection('127.0.0.1',stub.server_port,timeout=4)) as conn:
                conn.request('GET','/'+text)
                reply=conn.getresponse().read().decode()
                return 'Demo','fixture',reply,{}
        ready=Barrier(100,timeout=25)
        def submit(i):
            key='case'+str(i)
            task=dict(self.task,text=key,request_id=key)
            ready.wait()
            with closing(app.merit.connect(self.path,True)) as db:
                try:
                    app.measured_send(self.server,db,task)
                    return key,'saved'
                except app.budget.Limit:
                    return key,'limited'
                except app.UnconfirmedSend:
                    return key,'uncertain'
        with patch.object(app.consult,'ask',new=mock), ThreadPoolExecutor(100) as pool:
            results=dict(pool.map(submit,range(100)))
            sent={k:v for k,v in results.items() if v!='limited'}
            self.assertEqual(len(results),100)
            self.assertGreaterEqual(len(sent),5)
            self.assertLessEqual(len(sent),30)
            self.assertEqual(Counter(seen),Counter('/'+k for k in sent))
            self.assertEqual({k for k,v in sent.items() if v=='uncertain'},{k[1:] for k in seen[4::5]})
            self.assertEqual(dict(self.db.execute('SELECT request_id,state FROM sends')),sent)
            self.assertEqual(self.count('dispatch_window'),len(sent))
            self.assertEqual(self.db.execute("SELECT count(*) FROM events WHERE client='Receipt'").fetchone()[0],len(sent))
            key=seen[4][1:]
            with self.assertRaisesRegex(ValueError,'already attempted'):
                app.measured_send(self.server,self.db,dict(self.task,text=key,request_id=key))
            self.assertEqual(len(seen),len(sent))
            self.assertFalse(self.server.capacity.waiting or self.server.capacity.in_use)
            print('Synthetic burst',dict(Counter(results.values())), 'receipts',len(sent),flush=True)


if __name__ == '__main__':
    unittest.main()
