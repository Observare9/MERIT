"""Offline synthetic Windows event replays with the measured three-job HTTP profile."""
from contextlib import redirect_stdout
import io
import itertools
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import win_trace as t
from win_trace_checks import sample


class Matrix(unittest.TestCase):
    def setUp(self):
        self.replay()

    def replay(self,split=None,helper_counts=(21,13),*,focus=False):
        patient=self._testMethodName.startswith('test_inspect_patient_')
        self.mem=bytearray(t.FOCUS_SIZE if focus else t.INSPECT_SIZE if self._testMethodName.startswith('test_inspect_') else t.SIZE)
        self.obs=t.EngineCounts(self.mem,inspect=self._testMethodName.startswith('test_inspect_'))
        self.http=[]
        self.helpers=[]
        self.chat=[]
        self.mem[9]=70
        for i in (0,1,*range(2,8),19):
            start,end={0:(10,20),1:(30,90),19:(100,110)}.get(i,(41,80))
            pid=100 if i in (0,1,19) else 100+i
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,pid,0,start,end)
            if i in (0,19):
                for eid in (10,11,26,27,42,43,58,59)*3:
                    self.obs.consume(eid,0,start+1,sample(pid,eid in (26,27,58,59)))
        for i,at in [(8,22),(9,95)]:
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,100,0,at,at+5)
            for six in (False,True):
                struct.pack_into('<HH',self.mem,16+8*(i-8)+4*six,24680,5555)
                for op,n,local,remote in [(12,0,24680,5555),(15,0,5555,24680),
                        (10,713,24680,5555),(11,713,5555,24680),
                        (10,97,5555,24680),(11,97,24680,5555)]:
                    raw=bytearray(sample(100,six))
                    struct.pack_into('<I',raw,4,n)
                    struct.pack_into('!HH',raw,len(raw)-4,remote,local)
                    self.obs.consume(op+16*six,0,at+1,raw)
        def pair(a,b,port,peer,x,y):
            for pid,tx,rx,opening,local,remote in ((a,x,y,12,peer,port),(b,y,x,15,port,peer)):
                for op,n in ((opening,0),(10,tx),(11,rx)):
                    if n or op==opening:
                        if (pid,op,remote,local)==split:
                            self.assertGreater(n,1)
                            n-=1
                        raw=struct.pack('<II',pid,n)+b'\x7f\0\0\1'*2+struct.pack('!HH',remote,local)
                        self.obs.consume(op,0,50,raw)
            return (False,port,peer)
        p=20
        for job,(workers,chats) in enumerate([(20,[]),(25,[(356,457),(357,446),(356,445)]),(25,[(356,457)])]):
            port=20000+job
            for i in range(p,p+workers):
                t.ROW.pack_into(self.mem,32+i*t.ROW.size,100+i,port+t.ROOT_FLAG*(i==p),40,80)
            entries=[(78,0,t.EXPIRED)]*(0 if patient else 2)+[(78,165,t.READY)]
            for chat in chats or [None]:
                entries+=[(110,165,t.READY),(108,1181,t.NORMAL)]*2+[(152,38946,t.NORMAL),(110,165,t.READY)]
                if chat:
                    entries.append((*chat,t.CHAT))
            for x,y,kind in entries:
                j=len(self.http)
                peer=30000+j
                if kind==t.CHAT:
                    self.chat.append(j)
                t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE+j*t.ENGINE_PEER.size,peer,port,x,y,kind)
                self.http.append(pair(100,100+p,port,peer,x,y))
            if chats:
                count=helper_counts[job-1] if patient else 1
                for j in range(count):
                    self.helpers.append(pair(100+p,101+p,21000+job,31000+job+100*j,100,201))
            p+=workers
        self.mem[10]=len(self.http)
        self.assertEqual(len(self.http),37 if patient else 43)

    def verdict(self):
        with redirect_stdout(io.StringIO()):
            return self.obs.verdict(False)

    def test_profile(self):
        self.assertEqual(self.verdict(),[])
        self.assertEqual(sum(self.obs.links[k][1][0] for k in self.http),5617)
        self.assertEqual(sum(self.obs.links[k][1][1] for k in self.http),211315)

    def test_repeated_id_is_never_cleared_by_interval_order(self):
        for bounds,reason in [((31,37,43,50),'disjoint'),((43,50,31,37),'disjoint'),
                              ((31,45,40,50),'overlap'),((31,40,40,50),'touching'),
                              ((31,0,40,50),'indeterminate')]:
            with self.subTest(reason=reason):
                for i,a,b in [(2,*bounds[:2]),(3,*bounds[2:])]:
                    t.ROW.pack_into(self.mem,32+i*t.ROW.size,7890101,0,a,b)
                with redirect_stdout(io.StringIO()) as log:
                    self.assertIn('worker identity or timing',self.obs.verdict(False))
                self.assertIn('parser/parser repeated ID '+reason,log.getvalue())
                self.assertNotIn('7890101',log.getvalue())

    def test_cross_role_collision_and_timing_categories(self):
        for pid,a,b,reason in [(100,40,50,'broker/parser repeated'),(120,40,50,'parser/service repeated'),
                (121,40,50,'parser/helper repeated'),(0,40,50,'missing ID'),(102,0,50,'missing bound'),
                (102,40,40,'same tick'),(102,50,40,'reversed'),(102,29,50,'outside broker'),
                (102,40,91,'outside broker')]:
            with self.subTest(reason=reason):
                t.ROW.pack_into(self.mem,32+2*t.ROW.size,pid,0,a,b)
                with redirect_stdout(io.StringIO()) as log:
                    self.assertIn('worker identity or timing',self.obs.verdict(False))
                self.assertIn(reason,log.getvalue())

    def test_inspect_all_process_receipts_required(self):
        self.inspect_control()
        self.assertLessEqual(t.LIFE.size*t.ENGINE_END+t.SIZE,t.INSPECT_SIZE)
        self.assertEqual(t.worker_audit(self.mem,70,lifetimes=True),
                         ({'parser':6,'service':3,'helper':67},{}))
        for i in (*range(2,8),*range(20,90)):
            offset=t.SIZE+i*t.LIFE.size
            saved=t.LIFE.unpack_from(self.mem,offset)
            t.LIFE.pack_into(self.mem,offset,0,0,0,0,0)
            self.assertIn('worker identity or timing',self.verdict())
            t.LIFE.pack_into(self.mem,offset,*saved)
        self.assertFalse(self.verdict())

    def test_inspect_all_pairs_even_if_both_receipts_agree(self):
        self.inspect_control()
        roster=(1,*range(2,8),*range(20,90))
        attempted=0
        for a,b in itertools.combinations(roster,2):
            pid=t.row(self.mem,a)[0]
            at=32+b*t.ROW.size
            life=t.SIZE+b*t.LIFE.size
            old=t.row(self.mem,b)
            receipt=t.LIFE.unpack_from(self.mem,life)
            t.ROW.pack_into(self.mem,at,pid,*old[1:])
            t.LIFE.pack_into(self.mem,life,pid,*receipt[1:])
            _,issues=t.worker_audit(self.mem,70,lifetimes=True)
            self.assertEqual(sum(issues.values()),1)
            self.assertIn('repeated ID',next(iter(issues)))
            t.ROW.pack_into(self.mem,at,*old)
            t.LIFE.pack_into(self.mem,life,*receipt)
            attempted+=1
        self.assertEqual(attempted,2926)
        self.assertFalse(self.verdict())

    def test_inspect_patient_disputed_workers_excluded_from_success_count(self):
        self.inspect_control()
        # Both handles repeat the same ID. Neither lifetime can be counted,
        # even though the interval on each individual row is valid.
        for i in (40,65):
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,98237645,*t.row(self.mem,i)[1:])
            t.LIFE.pack_into(self.mem,t.SIZE+i*t.LIFE.size,98237645,40,79,101,102)
        checked,issues=t.worker_audit(self.mem,70,lifetimes=True)
        self.assertEqual(checked,{'parser':6,'helper':67,'service':1})
        self.assertEqual(issues,{'service/service repeated ID overlap':1})
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.obs.verdict(False),['worker identity or timing'])
        self.assertNotIn('98237645',log.getvalue())
        self.assertIn('repeated ID',log.getvalue())
        for job in (2,3):
            self.assertIn('service job '+str(job)+' disputed ID',log.getvalue())

    def test_inspect_patient_conflicting_registration_never_counted(self):
        self.inspect_control()
        at=32+41*t.ROW.size
        pid,value,start,stop=t.row(self.mem,41)
        for lo,hi in ((29,stop),(start,91),(0,stop)):
            with self.subTest(bounds=(lo,hi)):
                t.ROW.pack_into(self.mem,at,pid,value,lo,hi)
                checked,issues=t.worker_audit(self.mem,70,lifetimes=True)
                self.assertTrue(issues)
                self.assertEqual(checked,{'parser':6,'helper':66,'service':3})

    def test_inspect_patient_dual_lifetimes_distinct_from_shared_job_bounds(self):
        self.inspect_control()
        # Two non-networking helpers share the start of their job. Their OS
        # intervals need not overlap just because the registration windows do.
        for i in (42,43):
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,98237645,*t.row(self.mem,i)[1:])
        for first,second,relation in (((41,55),(56,79),'disjoint'),((56,79),(41,55),'disjoint'),
                                     ((41,55),(55,79),'touching'),((41,55),(53,79),'overlap'),
                                     ((41,55),(41,55),'identical')):
            with self.subTest(relation=relation):
                for i,bounds in ((42,first),(43,second)):
                    t.LIFE.pack_into(self.mem,t.SIZE+i*t.LIFE.size,98237645,*bounds,101,102)
                with redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(self.obs.verdict(False),['worker identity or timing'])
                self.assertIn('helper/helper repeated ID overlap',log.getvalue())
                self.assertIn('disputed OS intervals '+relation,log.getvalue())
                self.assertNotIn('98237645',log.getvalue())
                self.assertIn("'helper': 65",log.getvalue())

    def test_inspect_patient_disputed_os_intervals_need_two_intact_records(self):
        self.inspect_control()
        for i in (42,43):
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,98237645,*t.row(self.mem,i)[1:])
            t.LIFE.pack_into(self.mem,t.SIZE+i*t.LIFE.size,98237645,41,55,101,102)
        for case in ('different ID','outside OS','invalid monotonic','missing','three rows'):
            with self.subTest(case=case):
                entry={'different ID':(654321,56,79,101,102),'outside OS':(98237645,55,89,101,102),
                       'invalid monotonic':(98237645,56,79,101,101),'missing':(0,0,0,0,0),
                       'three rows':(98237645,56,79,101,102)}[case]
                t.LIFE.pack_into(self.mem,t.SIZE+43*t.LIFE.size,*entry)
                if case=='three rows':
                    t.ROW.pack_into(self.mem,32+44*t.ROW.size,98237645,*t.row(self.mem,44)[1:])
                    t.LIFE.pack_into(self.mem,t.SIZE+44*t.LIFE.size,*entry)
                with redirect_stdout(io.StringIO()) as log:
                    self.assertEqual(self.obs.verdict(False),['worker identity or timing'])
                self.assertNotIn('disputed OS intervals',log.getvalue())
                self.assertNotIn('98237645',log.getvalue())
                self.assertNotIn('654321',log.getvalue())

    def test_inspect_patient_early_late_missing_and_same_tick_distinguished(self):
        self.inspect_control()
        for values,reason in [((40,0,101,102),'missing exit'),((0,79,101,102),'missing creation'),
                    ((40,40,101,102),'same OS tick'),((41,40,101,102),'reversed OS lifetime'),
                    ((40,79,101,101),'same monotonic tick'),((40,79,104,101),'reversed monotonic'),
                    ((29,79,101,102),'creation before broker'),((40,91,101,102),'exit after broker'),
                    ((39,79,101,102),'creation before registration'),((40,81,101,102),'exit after registration'),
                    ((51,79,101,102),'event before creation'),((40,49,101,102),'event after exit')]:
            with self.subTest(reason=reason),redirect_stdout(io.StringIO()) as log:
                t.LIFE.pack_into(self.mem,t.SIZE+40*t.LIFE.size,140,*values)
                self.assertEqual(self.obs.verdict(False),['worker identity or timing'])
                self.assertIn('service job 2 '+reason,log.getvalue())
                self.assertNotIn('20001',log.getvalue())
                self.assertNotIn('140',log.getvalue())

    def test_inspect_patient_parser_registration_order_is_distinct(self):
        self.inspect_control()
        for born,exited,reason in ((42,79,'creation after registration'),(40,41,'exit before resume'),
                                   (40,81,'exit after registration')):
            with self.subTest(reason=reason),redirect_stdout(io.StringIO()) as log:
                t.LIFE.pack_into(self.mem,t.SIZE+2*t.LIFE.size,102,born,exited,101,102)
                self.assertEqual(self.obs.verdict(False),['worker identity or timing'])
                self.assertIn('parser '+reason,log.getvalue())

    def test_inspect_one_byte_reversal_across_all_endpoint_layouts(self):
        self.inspect_control()
        original=self.obs.controls.copy()
        short=[phase.copy() for phase in self.obs.short]
        with redirect_stdout(io.StringIO()):
            for layout in itertools.product((0,1),repeat=4):
                swap=dict(zip((10,11,12,15),layout))
                for arm in (8,9):
                    self.obs.controls[arm,False]=t.Counter({
                        (op,n,b,a) if swap[op] else (op,n,a,b):v
                        for (op,n,a,b),v in original[arm,False].items()})
                for phase in (0,1):
                    for slot in (2,3):
                        self.obs.short[phase][slot]=t.Counter({
                            (op,source^swap.get(op,0),n):v
                            for (op,source,n),v in short[phase][slot].items()})
                self.assertIsNotNone(self.obs.short_results())
                for phase in (0,1):
                    for op in (10,11):
                        ops=self.obs.short[phase][3]
                        old=next(k for k in ops if k[0]==op)
                        bad=(op,1-old[1],old[2])
                        ops[bad]=ops.pop(old)
                        self.assertIsNone(self.obs.short_results())
                        ops[old]=ops.pop(bad)

    def test_inspect_handle_times_and_delayed_events(self):
        self.inspect_control()
        for values,reason in [((777,40,79,101,102),'handle mismatch'),((120,40,79,105,102),'monotonic bounds'),
                ((120,40,79,101,101),'monotonic bounds'),((120,40,0,101,102),'invalid OS lifetime'),
                ((120,52,79,101,102),'event outside OS lifetime'),((120,40,49,101,102),'event outside OS lifetime'),
                ((120,39,79,101,102),'registration mismatch'),((120,40,81,101,102),'registration mismatch')]:
            t.LIFE.pack_into(self.mem,t.SIZE+20*t.LIFE.size,*values)
            with redirect_stdout(io.StringIO()) as log:
                self.assertIn('worker identity or timing',self.obs.verdict(False))
            self.assertIn(reason,log.getvalue())
            self.assertIn('Provisional counts',log.getvalue())

    def test_inspect_byte_direction_matters_in_both_phases(self):
        self.inspect_control()
        for phase in (0,1):
            for j in (2,3):
                ops=self.obs.short[phase][j]
                for op,source,n in list(ops):
                    if op==13:
                        continue
                    ops[op,1-source,n]=ops.pop((op,source,n))
                    self.assertIn('inspection timing or socket coverage',self.verdict())
                    ops[op,source,n]=ops.pop((op,1-source,n))
        self.assertFalse(self.verdict())

    def test_inspect_later_helper_never_resolves_prior_close(self):
        self.inspect_control()
        self.obs.consume(13,0,46,sample(140,False,21001))
        key=self.helpers[0]
        held=self.obs.links.pop(key)
        self.assertIn('unpaired or missing traffic',self.verdict())
        self.obs.links[key]=held
        self.assertEqual(self.verdict(),['unpaired or missing traffic'])
        with redirect_stdout(io.StringIO()) as log:
            self.assertIn('trace loss',self.obs.verdict(True))
        self.assertIn('Provisional counts',log.getvalue())

    def test_reused_or_missing_open_never_hidden_by_matching_totals(self):
        for key in (self.http[self.chat[0]],self.helpers[0]):
            for who in self.obs.links[key]:
                ops=self.obs.operations[key,who]
                opener=12 if ops[12] else 15
                for count in (0,2):
                    ops[opener]=count
                    self.assertIn('unpaired or missing traffic',self.verdict())
                ops[opener]=1
                ops[27-opener]=1
                self.assertTrue(self.verdict())
                del ops[27-opener]
        self.assertFalse(self.verdict())

    def test_direction_per_operation_with_equal_totals(self):
        for key in (self.http[self.chat[0]],self.helpers[1]):
            for who in self.obs.links[key]:
                for op in (10,11,12,15):
                    if (key,who,op) not in self.obs.endpoints:
                        continue
                    pairs=self.obs.endpoints[key,who,op]
                    pair,=pairs
                    pairs.remove(pair)
                    pairs.add(pair[::-1])
                    self.assertTrue(self.verdict())
                    pairs.add(pair)
                    self.assertTrue(self.verdict())
                    pairs.remove(pair[::-1])
        self.assertFalse(self.verdict())

    def test_inconsistent_calibration(self):
        records=self.obs.controls[9,False]
        records[10,713,24680,5555]=records.pop((10,713,5555,24680))
        self.assertIn('endpoint calibration',self.verdict())

    def test_alternate_receive_layout_requires_both_controls(self):
        for records in self.obs.controls.values():
            for op,n,a,b in list(records):
                if op==11:
                    records[op,n,b,a]=records.pop((op,n,a,b))
        self.assertIn('unpaired or missing traffic',self.verdict())
        for k,pairs in list(self.obs.endpoints.items()):
            if k[2]==11:
                self.obs.endpoints[k]={(b,a) for a,b in pairs}
        self.assertFalse(self.verdict())

    def test_swapped_openers_with_unchanged_data(self):
        key=self.http[self.chat[0]]
        for who in self.obs.links[key]:
            ops=self.obs.operations[key,who]
            old=12 if ops[12] else 15
            ops[27-old]=ops.pop(old)
            self.obs.endpoints[key,who,27-old]=self.obs.endpoints.pop((key,who,old))
        self.assertIn('unpaired or missing traffic',self.verdict())

    def test_byte_stream_segmentation_is_allowed(self):
        key=self.http[self.chat[0]]
        self.obs.operations[key,1][10]+=2
        self.assertFalse(self.verdict())

    def test_sequential_reuse_and_interleaved_orphan_close(self):
        key=self.http[self.chat[0]]
        _,service,peer=key
        # Second lifetime has no bytes. The original transfer totals still
        # match exactly. No exception for a close interleaved on another tuple.
        def emit(pid,op,at,dst,src):
            raw=struct.pack('<II',pid,0)+bytes((127,0,0,1))*2+struct.pack('!HH',dst,src)
            self.obs.consume(op,0,at,raw)
        emit(100,13,52,service,peer)
        emit(140,13,52,peer,service)
        self.assertFalse(self.verdict())
        emit(100,12,53,service,peer)
        emit(140,15,54,peer,service)
        self.assertIn('unpaired or missing traffic',self.verdict())
        emit(140,13,54,peer+500,service)
        with redirect_stdout(io.StringIO()) as out:
            self.assertTrue(self.obs.verdict(False))
        self.assertIn('HTTP opening or direction',out.getvalue())
        self.assertIn('one side',out.getvalue())

    def test_two_http_receipts_cannot_claim_one_keepalive_tuple(self):
        j=self.chat[0]
        pos=t.ENGINE_BASE+j*t.ENGINE_PEER.size
        record=t.ENGINE_PEER.unpack_from(self.mem,pos)
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE+self.mem[10]*t.ENGINE_PEER.size,*record)
        self.mem[10]+=1
        self.assertIn('invalid HTTP record',self.verdict())

    def test_earlier_close_cannot_hide_in_later_valid_pair(self):
        # Start each replay with fresh counters in both reductions.
        for key in (self.http[self.chat[0]],self.helpers[0]):
            for side in self.obs.links[key]:
                for at in (45,50,55):
                    with self.subTest(side=side,at=at):
                        self.replay()
                        raw=struct.pack('<II',t.row(self.mem,side)[0],0)+bytes((127,0,0,1))*2
                        self.obs.consume(13,0,at,raw+struct.pack('!HH',*key[1:]))
                        self.assertEqual(bool(self.verdict()),at<=50)
                        self.obs.consume(13,0,56,raw+struct.pack('!HH',*key[1:]))
                        self.assertIn('unpaired or missing traffic',self.verdict())
        self.replay()
        self.assertFalse(self.verdict())

    def test_data_must_fall_within_its_own_endpoint_lifetime(self):
        # Split the byte at the event source. The close arrives before the last byte.
        for key in (self.http[self.chat[0]],self.helpers[0]):
            for side in self.obs.links[key]:
                for op in (10,11):
                    dest,src=next(iter(self.obs.endpoints[key,side,op]))
                    pid=t.row(self.mem,side)[0]
                    raw=struct.pack('<II',pid,1)+bytes((127,0,0,1))*2+struct.pack('!HH',dest,src)
                    for at in (49,50,51,54,55):
                        with self.subTest(side=side,op=op,at=at):
                            self.replay((pid,op,dest,src))
                            self.obs.consume(13,0,54,raw)
                            self.obs.consume(op,0,at,raw)
                            self.assertEqual(bool(self.verdict()),at<50 or at>54)
        self.replay()
        self.assertFalse(self.verdict())

    def test_inspect_patient_two_pre_listener_closes_remain_unresolved(self):
        # Replay the later 22+14 helper split with synthetic IDs and times.
        # A varying number of working links must never absorb earlier closes.
        self.replay(helper_counts=(22,14))
        self.inspect_control()
        for job,pid in ((1,140),(2,165)):
            port=21000+job
            self.obs.consume(13,0,46,sample(pid,False,port))
            offset=t.LISTEN_BASE+job*t.LISTEN_STRIDE+t.LISTEN_CONTROL.size
            t.LISTEN_SAMPLE.pack_into(self.mem,offset,pid+1,port,47,48,49,50)
        for pending in (False,True):
            if pending:
                for job,pid in ((1,140),(2,165)):
                    t.ROW.pack_into(self.mem,32+(10+job)*t.ROW.size,
                                    pid,(24680<<16)|(21000+job),44,45)
                    t.POLL.pack_into(self.mem,t.poll_offset(10+job),44,45)
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
            log=out.getvalue()
            self.assertIn('matched HTTP 37 of 37 helper pairs 36 unresolved 2',log)
            self.assertIn('73/2/0/0/0/0/0 empty connected sides 0',log)
            self.assertIn('helper-sides=36/0/0/0/0/0 unopened/reused/invalid 2/0/0',log)
            self.assertEqual(log.count('absent in a poll after close, seen later'),2)
            self.assertEqual(log.count('sampled connecting '+str(pending)),2)
            self.assertEqual(log.count('cause unconfirmed'),2)
            for private in ('21001','21002','24680','127.0.0.1'):
                self.assertNotIn(private,log)

    def test_inspect_patient_attempt_totals_and_unexplained_closes(self):
        self.inspect_control()
        for count in (0,2):
            if count:
                for pid,port in ((140,21001),(165,21002)):
                    self.obs.consume(13,0,46,sample(pid,False,port))
            with redirect_stdout(io.StringIO()) as log:
                problems=self.obs.verdict(False)
            line=next(x for x in log.getvalue().splitlines() if x.startswith('Attempt comparison'))
            self.assertEqual(line,'Attempt comparison matched/missing/extra/duplicate/bytes/empty '
                'broker=37/0/0/0/0/0 service=37/0/0/0/0/0 helper-sides=34/0/0/0/0/0 '
                f'unopened/reused/invalid {count}/0/0')
            self.assertEqual(bool(problems),bool(count))

    def test_independent_attempts_detect_disagreement(self):
        # Simulate a dropped observation in either reduction alone. The other
        # comparison still balances. The combined verdict must block.
        for key in self.http+self.helpers:
            for side in self.obs.links[key]:
                old=self.obs.attempts.sides.pop((side,*key))
                self.assertIn('attempt comparison',self.verdict())
                self.obs.attempts.sides[side,*key]=old
        self.assertFalse(self.verdict())
        for key in self.helpers:
            saved=self.obs.links.pop(key)
            self.assertTrue(self.verdict())
            self.obs.links[key]=saved
        self.assertFalse(self.verdict())

    def test_reused_attempt_and_ledger_capacity(self):
        key=self.http[0]
        self.obs.attempts.add(1,False,key[1],key[2],12,0)
        self.assertIn('attempt comparison',self.verdict())
        self.replay()
        for i in range(4097):
            self.obs.attempts.add(1,False,5000,i+1,12,0)
        self.assertEqual(len(self.obs.attempts.sides),4096)
        self.assertTrue(self.obs.attempts.overflow)
        self.assertIn('attempt comparison',self.verdict())

    def test_six_unpaired_timeouts_are_diagnosed_and_fail(self):
        for j,k in enumerate(self.http):
            if self.mem[t.ENGINE_BASE+(j+1)*t.ENGINE_PEER.size-1]==t.EXPIRED:
                sides=self.obs.links[k]
                sides.pop(next(i for i in sides if i!=1))
        with redirect_stdout(io.StringIO()) as log:
            self.assertIn('unpaired or missing traffic',self.obs.verdict(False))
        self.assertIn("'timeout': '0/6'",log.getvalue())
        self.assertIn("'task': '4/4'",log.getvalue())
        self.assertIn('6 timeout (78, 0)',log.getvalue())
        self.assertIn('37 of 43',log.getvalue())

    def test_bad_helper_separate_from_http(self):
        x=next(iter(self.obs.links[self.helpers[0]].values()))
        x[1]+=1
        with redirect_stdout(io.StringIO()) as log:
            self.assertTrue(self.obs.verdict(False))
        self.assertIn('43 of 43',log.getvalue())
        self.assertIn('byte mismatch',log.getvalue())
        self.assertIn('helper2',log.getvalue())
        self.assertIn('service2',log.getvalue())

    def test_two_pages_and_delayed_events(self):
        buf=bytearray(2*t.SIZE)
        with memoryview(buf) as pages,pages[:t.SIZE] as a,pages[t.SIZE:] as b:
            a[:]=self.mem
            a[:8]=b'MERIT-E1'
            a[8]=3
            first,second=t.EngineCounts(a),t.EngineCounts(b)
            self.assertIs(t.destination(first,second,120),first)
            self.assertFalse(t.ordered(a,b))
            b[:]=a
            t.ROW.pack_into(b,32,100,0,120,130)
            self.assertFalse(t.ordered(a,b))
            b[11]=1
            self.assertTrue(t.ordered(a,b))
            for stamp in (120,80,100,121,50):
                self.assertIs(t.destination(first,second,stamp),first if stamp<120 else second)
            b[8]=4
            self.assertFalse(t.ordered(a,b))
            b[8]=3
            t.ROW.pack_into(b,32,100,0,110,130)
            self.assertFalse(t.ordered(a,b))

    def test_loss_invalidates_good_counts(self):
        with redirect_stdout(io.StringIO()):
            self.assertIn('trace loss',self.obs.verdict(True))

    def attempt(self,pid,pair,begin,last):
        t.ROW.pack_into(self.mem,32+11*t.ROW.size,pid,pair,begin,last)
        t.POLL.pack_into(self.mem,t.poll_offset(11),begin,last)

    def inspect_control(self):
        self.mem[13]=1
        self.mem[14]=0 if self.obs.focus else 2
        self.mem[11]=1
        for job in range(3):
            t.LISTEN_CONTROL.pack_into(self.mem,t.LISTEN_BASE+job*t.LISTEN_STRIDE,44,45)
        for i in (*range(2,8),*range(20,90)):
            t.LIFE.pack_into(self.mem,t.SIZE+i*t.LIFE.size,t.row(self.mem,i)[0],40,79,101,102)
        t.ROW.pack_into(self.mem,32+10*t.ROW.size,100,24680<<16|5555,20,22)
        self.obs.consume(13,0,21,sample(100))
        for phase,at in enumerate((23,96)):
            for j in range(4):
                src,dest=40000+j,42000+j
                struct.pack_into('<HH',self.mem,t.SHORT_BASE+phase*16+j*4,src,dest)
                if self.obs.focus and j<2:
                    t.CANCEL.pack_into(self.mem,t.CANCEL_BASE+(phase*2+j)*t.CANCEL.size,at+j,at+j+1,2*j)
                ops=[13] if j<2 else [12,15,13,13] if j==2 else [12,15,10,11,13,13]
                for op in ops:
                    raw=bytearray(sample(100))
                    if op==15 or (op==11 and not phase) or (op==10 and phase):
                        struct.pack_into('!HH',raw,16,src,dest)
                    else:
                        struct.pack_into('!HH',raw,16,dest,src)
                    self.obs.consume(op,0,at+int(self.obs.focus and j==1),raw)

        for phase,base in enumerate((27,90) if self.obs.focus else (27,90,92)):
            pid=500+phase
            t.PROBE.pack_into(self.mem,t.probe_offset(phase),pid,base,base+2,base,base+(1 if phase==2 else 2))
            t.PROBE_PORTS.pack_into(self.mem,t.PROBE_BASE+phase*t.PROBE_PORTS.size,51001,51002)
            for proc,local,remote,ops in (
                (pid,51001,51002,((12,0),(10,1),(11,3),(13,0))),
                (100,51002,51001,((15,0),(11,1),(10,3),(13,0)))):
                for op,size in ops:
                    raw=struct.pack('<II',proc,size)+bytes((127,0,0,1))*2+struct.pack('!HH',remote,local)
                    self.obs.consume(op,0,base+1+int(phase==2 and proc==100 and op==13),raw)

    def startup_replay(self,orphans=True,omit=False):
        # Tiny synthetic time axis. Exercise all 200 records separately below.
        self.replay(helper_counts=(22,13),focus=True)
        self.inspect_control()
        for i,(_,dest,src) in enumerate(self.helpers):
            service=140 if dest==21001 else 165
            for pid,local,remote in ((service,src,dest),(service+1,dest,src)):
                if omit and i==0 and pid==service:
                    continue
                raw=bytearray(sample(pid))
                struct.pack_into('!HH',raw,16,remote,local)
                self.obs.consume(13,0,51,raw)
        for j,pid in ((2,140),(3,165)):
            for i,a in enumerate((51,55,58)):
                t.POLL.pack_into(self.mem,t.focus_offset(j,i),a,a+1)
            if orphans:
                self.obs.consume(13,0,52 if j==2 else 54,sample(pid,False,20999+j))
                offset=t.LISTEN_BASE+t.LISTEN_STRIDE*(j-1)+t.LISTEN_CONTROL.size
                t.LISTEN_SAMPLE.pack_into(self.mem,offset,pid+1,20999+j,55,56,57,58)

    def test_inspect_patient_focus_cannot_clear_orphans(self):
        from unittest.mock import patch
        with patch.object(t,'FOCUS_POLLS',3):
            self.startup_replay()
            self.assertEqual(len(self.helpers),35)
            self.assertEqual(self.verdict(),['unpaired or missing traffic'])
            self.assertEqual(self.obs.coverage_summary,{'during-query':1,'gap<=1ms':1})
            self.assertEqual(self.obs.span_summary,{'<=1ms to <=1ms':2})
            self.assertEqual(len(self.obs.clock_summary),2)
            with redirect_stdout(io.StringIO()):
                self.assertIn('trace loss',self.obs.verdict(True))
            self.assertIsNone(self.obs.coverage_summary)
            self.obs.clock_rows[1].pop()
            self.assertIn('inspection timing or socket coverage',self.verdict())
            self.assertIsNone(self.obs.coverage_summary)

    def test_inspect_patient_focus_clean_http_cannot_clear_missing_terminal(self):
        from unittest.mock import patch
        with patch.object(t,'FOCUS_POLLS',3):
            self.startup_replay(False,omit=True)
            self.assertEqual(self.verdict(),['missing paired close records'])
            self.assertEqual(self.obs.pair_summary,{'in-life/in-life':34,'absent/in-life':1})
            self.assertEqual(self.obs.missing_sides,1)

    def test_inspect_patient_focus_requires_coverage_even_without_orphans(self):
        from unittest.mock import patch
        with patch.object(t,'FOCUS_POLLS',3):
            for job,index,a,b in ((1,0,51,52),(2,0,48,49),(3,1,0,0),(2,2,59,58),
                                   (2,1,51,52),(2,1,52,55),(3,2,78,81)):
                self.startup_replay(False)
                self.assertEqual(self.verdict(),[])
                t.POLL.pack_into(self.mem,t.focus_offset(job,index),a,b)
                self.assertIn('inspection timing or socket coverage',self.verdict())
                self.assertIsNone(self.obs.coverage_summary)
            for offset in (14,t.probe_offset(2),t.PROBE_BASE+2*t.PROBE_PORTS.size):
                self.startup_replay(False)
                self.mem[offset]=1
                self.assertIn('inspection timing or socket coverage',self.verdict())

    def test_inspect_patient_focus_requires_known_pending_state_and_time(self):
        from unittest.mock import patch
        with patch.object(t,'FOCUS_POLLS',3):
            for j,mask in ((0,1),(0,2),(1,0),(1,6),(1,255)):
                self.startup_replay()
                self.mem[t.CANCEL_BASE+(j+1)*t.CANCEL.size-1]=mask
                self.assertIn('inspection timing or socket coverage',self.verdict())
                self.assertIsNone(self.obs.span_summary)
            self.startup_replay()
            self.obs.cancel_ticks[1,1]+=2
            self.assertIn('inspection timing or socket coverage',self.verdict())
            self.assertIsNone(self.obs.coverage_summary)

    def pair_replay(self,missing=1):
        self.replay(helper_counts=(22,14),focus=True)
        self.inspect_control()
        # Expand only the end of the job and the trailing controls to fit
        # a real >16 ms delay in a short synthetic time axis.
        shift=200000
        for i in (1,9,19,*range(20,90)):
            pid,v,a,b=t.row(self.mem,i)
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,pid,v,a+(shift if i in (9,19) else 0),b+shift)
            if i>=20:
                t.LIFE.pack_into(self.mem,t.SIZE+i*t.LIFE.size,pid,40,52 if i==41 else 79+shift,101,102)
        offset=t.probe_offset(1)
        pid,*bounds=t.PROBE.unpack_from(self.mem,offset)
        t.PROBE.pack_into(self.mem,offset,pid,*(v+shift for v in bounds))
        self.obs.clock_rows[1]=[(*r[:-1],r[-1]+shift) for r in self.obs.clock_rows[1]]
        for j in (0,1):
            pos=t.CANCEL_BASE+(2+j)*t.CANCEL.size
            a,b,mask=t.CANCEL.unpack_from(self.mem,pos)
            t.CANCEL.pack_into(self.mem,pos,a+shift,b+shift,mask)
            self.obs.cancel_ticks[1,j]+=shift
        for i,(_,dest,src) in enumerate(self.helpers):
            service=140 if dest==21001 else 165
            for pid,local,remote in ((service,src,dest),(service+1,dest,src)):
                if i==missing and pid==service:
                    continue
                raw=bytearray(sample(pid))
                struct.pack_into('!HH',raw,16,remote,local)
                self.obs.consume(13,0,160053 if i==0 and pid==141 else 51,raw)
        for job,pid in ((2,140),(3,165)):
            for i in range(200):
                a=51+i*1000
                t.POLL.pack_into(self.mem,t.focus_offset(job,i),a,a+100)
            self.obs.consume(13,0,40051 if job==2 else 40700,sample(pid,False,20999+job))
            pos=t.LISTEN_BASE+t.LISTEN_STRIDE*(job-1)+t.LISTEN_CONTROL.size
            t.LISTEN_SAMPLE.pack_into(self.mem,pos,pid+1,20999+job,42,43,44,45)

    def test_inspect_patient_pair_focus_field_replay(self):
        self.pair_replay()
        with redirect_stdout(io.StringIO()) as stream:
            self.assertEqual(self.obs.verdict(False),['worker identity or timing','missing paired close records',
                                                     'unpaired or missing traffic'])
        out=stream.getvalue()
        self.assertIn('helper pairs 36 unresolved 2',out)
        self.assertIn('peer-by-exit',out)
        self.assertIn('Provisional timestamps only',out)
        self.assertIn('Startup comparison withheld',out)
        self.assertNotIn('21001',out)
        self.assertNotIn('160053',out)
        self.assertEqual(self.obs.pair_summary,{'in-life/in-life':34,'in-life/late>16ms':1,'absent/in-life':1})
        self.assertEqual(self.obs.missing_summary,{'different-job':1,'different-tuple-after-or-tied':1})
        self.assertIsNone(self.obs.coverage_summary)
        self.assertIsNone(self.obs.span_summary)
        self.assertEqual(self.obs.provisional[0],{'during-query':1,'gap<=1ms':1})
        self.assertEqual(self.obs.provisional[2],((0,0,2,0),(0,0,2,0),(0,0,0,2),(0,0,0,2)))
        with redirect_stdout(io.StringIO()):
            self.assertIn('trace loss',self.obs.verdict(True))
        self.assertIsNone(self.obs.provisional)
        self.pair_replay(missing=0)
        self.assertIn('worker identity or timing',self.verdict())
        self.assertEqual(self.obs.pair_summary,{'in-life/in-life':35,'absent/late>16ms':1})

    def test_inspect_patient_pair_focus_never_salvages_other_faults(self):
        for defect in ('clock','direction','early','service','mask','ledger','identity',
                       'duplicate','overflow','late-data','lookup','mixed','parser','count'):
            with self.subTest(defect=defect):
                self.pair_replay()
                if defect=='clock':
                    self.obs.clock_rows[0].pop()
                elif defect=='direction':
                    self.obs.close_order[self.helpers[0],41].clear()
                elif defect=='early':
                    self.obs.timing['helper'].append([141,4,39])
                elif defect=='service':
                    self.obs.timing['service'].append([140,4,200080])
                elif defect=='mask':
                    self.mem[t.CANCEL_BASE+t.CANCEL.size-1]=2
                elif defect=='ledger':
                    self.obs.attempts.overflow=True
                elif defect=='identity':
                    t.LIFE.pack_into(self.mem,t.SIZE+42*t.LIFE.size,141,40,52,101,102)
                elif defect=='duplicate':
                    self.obs.timing['helper'].append([141,4,160053])
                elif defect=='overflow':
                    self.obs.timing_overflow=True
                elif defect=='late-data':
                    self.obs.timing['helper'].append([141,2,53])
                elif defect=='lookup':
                    t.POLL.pack_into(self.mem,t.focus_offset(3,199),0,0)
                elif defect=='mixed':
                    self.obs.consume(13,0,53,sample(142,False,21003))
                elif defect=='parser':
                    self.obs.consume(13,0,55,sample(102))
                else:
                    self.obs.links[self.helpers[-1]][65][0]+=1
                self.assertIn('worker identity or timing',self.verdict())
                self.assertIsNone(self.obs.provisional)
                self.assertIsNone(self.obs.startup_summary)

    def test_inspect_patient_focus_400_actual_slots(self):
        self.replay(helper_counts=(22,13),focus=True)
        self.inspect_control()
        roots={20000:20,20001:40,20002:65}
        chats={self.http[i] for i in self.chat}
        for job,slot in enumerate(roots.values(),1):
            pid,port,start,_=t.row(self.mem,slot)
            t.ROW.pack_into(self.mem,32+slot*t.ROW.size,pid,port,start,1000)
            t.LIFE.pack_into(self.mem,t.SIZE+slot*t.LIFE.size,pid,40,999,101,102)
            if job!=1:
                for i in range(200):
                    t.POLL.pack_into(self.mem,t.focus_offset(job,i),51+3*i,52+3*i)
        self.assertEqual(t.focus_offset(3,199)+t.POLL.size,t.CANCEL_BASE)
        self.assertEqual(self.obs.startup_coverage(roots,set(),chats),{})
        t.POLL.pack_into(self.mem,t.focus_offset(3,199),0,0)
        self.assertIsNone(self.obs.startup_coverage(roots,set(),chats))

    def test_inspect_patient_late_helper_close_poll_overlap_and_two_orphans(self):
        self.replay(helper_counts=(22,14))
        self.inspect_control()
        _,dest,src=self.helpers[0]
        # Actual threshold is 160000 ticks. Keep the synthetic worker's registration
        # open for one final event. A paired close is distinct from the two orphans.
        t.ROW.pack_into(self.mem,32+41*t.ROW.size,141,20001,40,80)
        t.LIFE.pack_into(self.mem,t.SIZE+41*t.LIFE.size,141,40,52,101,102)
        for pid,local,remote,at in [(140,src,dest,51),(141,dest,src,54)]:
            raw=bytearray(sample(pid))
            struct.pack_into('!HH',raw,16,remote,local)
            self.obs.consume(13,0,at,raw)
        for pid,port in ((140,21001),(165,21002)):
            self.obs.consume(13,0,46,sample(pid,False,port))
        self.attempt(140,src<<16|dest,47,51)
        for start,reason in [(49,'lookup-overlaps-open'),(51,'lookup-after-open'),(52,'invalid-lookup-window')]:
            t.POLL.pack_into(self.mem,t.poll_offset(11),start,51)
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(self.obs.verdict(False),['worker identity or timing',
                    'inspection timing or socket coverage','unpaired or missing traffic'])
            log=out.getvalue()
            self.assertIn('helper job 2 open-and-data-inside',log)
            self.assertIn('helper close early 0 late 1',log)
            self.assertIn('peer-by-exit',log)
            self.assertIn(reason,log)
            self.assertIn('Startup comparison withheld',log)
            self.assertIn('helper pairs 36 unresolved 2',log)
            self.assertNotIn('21001',log)
        # Closing late cannot hide a helper sending after death.
        t.LIFE.pack_into(self.mem,t.SIZE+41*t.LIFE.size,141,40,49,101,102)
        self.assertIn('worker identity or timing',self.verdict())
        self.assertNotIn('helper job 2 open-and-data-inside',str(self.obs.teardown_summary))

    def test_inspect_patient_reversed_close_not_attributed_to_pair(self):
        self.inspect_control()
        _,dest,src=self.helpers[0]
        raw=bytearray(sample(141))
        struct.pack_into('!HH',raw,16,dest,src)
        self.obs.consume(13,0,54,raw)
        t.LIFE.pack_into(self.mem,t.SIZE+41*t.LIFE.size,141,40,52,101,102)
        self.assertIn('worker identity or timing',self.verdict())
        self.assertIn('unbound-close-side',str(self.obs.teardown_summary))
        self.assertNotIn('open-and-data-inside',str(self.obs.teardown_summary))

    def test_inspect_patient_exit_probe_requires_real_receipts(self):
        self.inspect_control()
        for mode in (0,1,2,3):
            self.mem[14]=mode
            self.assertEqual(bool(self.verdict()),mode not in (1,2))
        self.mem[14]=2
        self.obs.clock_rows[2].pop()
        self.assertIn('inspection timing or socket coverage',self.verdict())

    def test_inspect_patient_three_causes_same_summary(self):
        # The same eight events and four child events can hide three distinct faults.
        for cause in ('label-later','close-direction','start-overlap'):
            self.replay(helper_counts=(22,14))
            self.inspect_control()
            events=self.obs.clock_rows[0]
            if cause=='label-later':
                pid,*meta=t.PROBE.unpack_from(self.mem,t.probe_offset(0))
                t.PROBE.pack_into(self.mem,t.probe_offset(0),141,*meta)
                events[:]=[(141 if who==pid else who,*rest) for who,*rest in events]
            elif cause=='close-direction':
                for pos in (3,7):
                    who,op,dest,src,n,tick=events[pos]
                    events[pos]=who,op,src,dest,n,tick
            else:
                t.ROW.pack_into(self.mem,32+8*t.ROW.size,100,0,22,28)
            for label,target in ((140,21001),(165,21002)):
                self.obs.consume(13,0,46,sample(label,False,target))
            with redirect_stdout(io.StringIO()) as log:
                self.assertEqual(self.obs.verdict(False),['inspection timing or socket coverage',
                                                         'unpaired or missing traffic'])
            output=log.getvalue()
            self.assertIn('Control before exact rows 8 child 4 bound False early 0 late 0',output)
            self.assertIn('Control after exact rows 8 child 4 bound True',output)
            self.assertIn(cause,output)
            self.assertIn('matched HTTP 37 of 37 helper pairs 36 unresolved 2',output)
            self.assertIn('Startup comparison withheld',output)
            self.assertNotIn('cancel-like True',output)
            for private in ('21001','21002','51001','51002','127.0.0.1'):
                self.assertNotIn(private,output)

    def test_inspect_patient_retention_required_and_reuse_of_controls(self):
        self.inspect_control()
        self.mem[13]=0
        self.assertEqual(self.verdict(),['inspection timing or socket coverage'])
        self.assertIn('retained identities unconfirmed',self.obs.clock_summary)
        self.mem[13]=1
        self.assertFalse(self.verdict())
        self.obs.clock_rows[0].clear()
        self.assertEqual(self.verdict(),['inspection timing or socket coverage'])
        self.assertNotIn('retained identities unconfirmed',self.obs.clock_summary)

    def test_inspect_patient_startup_summary_requires_intact_evidence(self):
        self.replay(helper_counts=(22,14))
        self.inspect_control()
        for job,pid in ((1,140),(2,165)):
            self.obs.consume(13,0,46,sample(pid,False,21000+job))
            offset=t.LISTEN_BASE+t.LISTEN_STRIDE*job+t.LISTEN_CONTROL.size
            t.LISTEN_SAMPLE.pack_into(self.mem,offset,pid+1,21000+job,47,48,49,50)
        self.assertEqual(self.verdict(),['unpaired or missing traffic'])
        self.assertIn("'before-negative-poll': 2",self.obs.startup_summary)
        with redirect_stdout(io.StringIO()):
            self.assertIn('trace loss',self.obs.verdict(True))
        self.assertIsNone(self.obs.startup_summary)
        self.mem[12]=1
        self.assertIn('inspection timing or socket coverage',self.verdict())
        self.assertIsNone(self.obs.startup_summary)

    def test_inspect_patient_clock_controls_are_required_and_directional(self):
        self.inspect_control()
        self.assertFalse(self.verdict())
        for phase in (0,1):
            events=self.obs.clock_rows[phase]
            self.assertEqual(len(events),8)
            for pos in range(8):
                old=events[pos]
                owner,op,d,s,size,stamp=old
                for replacement in [(owner,op,s,d,size,stamp),(owner,op,d,s,size+1,stamp),
                                    (owner,op,d,s,size,stamp+50),(0,op,d,s,size,stamp)]:
                    events[pos]=replacement
                    self.assertIn('inspection timing or socket coverage',self.verdict())
                events[pos]=old
            for side in (3,7):
                owner,op,d,s,size,stamp=events[side]
                events[side]=owner,op,s,d,size,stamp
            self.assertIn('inspection timing or socket coverage',self.verdict())
            events.clear()
            self.assertIn('inspection timing or socket coverage',self.verdict())
            self.replay()
            self.inspect_control()

    def test_inspect_patient_clock_child_outside_bound(self):
        self.inspect_control()
        for phase in (0,1):
            offset=t.probe_offset(phase)
            old=t.PROBE.unpack_from(self.mem,offset)
            pid,a,b,c,d=old
            for bad in ((pid,a,b,c+2,d),(pid,a,b,c,d-2),(pid,a,b,0,d),
                        (pid,a,b,c,b+1),(0,a,b,c,d),(140,a,b,c,d)):
                t.PROBE.pack_into(self.mem,offset,*bad)
                self.assertIn('inspection timing or socket coverage',self.verdict())
            t.PROBE.pack_into(self.mem,offset,*old)
        self.assertFalse(self.verdict())

    def test_inspect_patient_latest_disagreement_with_unpaired_closes(self):
        # The report did not reveal which event or which boundary. Exercise both.
        for early in (True,False):
            self.replay(helper_counts=(22,14))
            self.inspect_control()
            for pid,port in ((140,21001),(165,21002)):
                self.obs.consume(13,0,46,sample(pid,False,port))
            t.LIFE.pack_into(self.mem,t.SIZE+41*t.LIFE.size,141,
                             51 if early else 40,79 if early else 49,101,102)
            with redirect_stdout(io.StringIO()) as out:
                self.assertEqual(self.obs.verdict(False),['worker identity or timing','unpaired or missing traffic'])
            log=out.getvalue()
            self.assertIn('Clock control before exact bracket True early 0 late 0',log)
            self.assertIn('Clock control after exact bracket True early 0 late 0',log)
            self.assertIn('Timing exception helper accept before/after/ambiguous/unknown '+
                          ('22/0/0/0' if early else '0/22/0/0'),log)
            self.assertIn('matched HTTP 37 of 37 helper pairs 36 unresolved 2',log)
            self.assertIn('Close comparison withheld',log)
            self.assertNotIn('cancel-like True',log)
            for value in ('51001','51002','21001','127.0.0.1','24680'):
                self.assertNotIn(value,log)

    def test_inspect_patient_timing_overflow_blocks(self):
        self.inspect_control()
        self.obs.timing_count=65536
        self.obs.consume(13,0,55,sample(140,False,21001))
        self.assertTrue(self.obs.timing_overflow)
        self.assertIn('worker identity or timing',self.verdict())

    def test_inspect_short_controls_never_clear_ambiguous_side(self):
        self.inspect_control()
        self.obs.consume(13,0,46,sample(140,False,21001))
        self.obs.consume(13,0,47,sample(165,False,21002))
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
        self.assertEqual(log.getvalue().count('cancel-like True'),2)
        self.assertEqual(log.getvalue().count('cause unconfirmed'),2)

    def test_inspect_patient_attempt_needs_own_initiating_exchange(self):
        self.inspect_control()
        # A service was seen trying to connect to the broker's ephemeral
        # port. A later broker-initiated request on that tuple cannot cover it.
        _,service,peer=self.http[self.chat[0]]
        _,other_dest,other_src=self.helpers[-1]
        for src,dest in ((service,peer),(other_src,other_dest)):
            self.attempt(140,src<<16|dest,41,45)
            self.assertEqual(self.verdict(),['inspection timing or socket coverage'])

    def test_inspect_patient_helper_listener_brackets_are_diagnostic_only(self):
        self.inspect_control()
        self.obs.consume(13,0,46,sample(140,False,21001))
        self.obs.consume(13,0,47,sample(165,False,21002))
        offset=t.LISTEN_BASE+t.LISTEN_STRIDE+t.LISTEN_CONTROL.size
        for stamps,label in [((0,0,43,45),'seen before close'),
                             ((42,43,46,47),'close overlaps first positive poll'),
                             ((47,48,49,50),'absent in a poll after close, seen later'),
                             ((45,46,47,48),'close overlaps preceding negative poll'),
                             ((44,45,47,48),'close between negative and positive polls'),
                             ((0,0,48,49),'first seen after close, no earlier poll')]:
            with self.subTest(stamps=stamps), redirect_stdout(io.StringIO()) as out:
                t.LISTEN_SAMPLE.pack_into(self.mem,offset,141,21001,*stamps)
                self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
                log=out.getvalue()
                self.assertIn('Helper LISTEN service 2 '+label,log)
                self.assertIn('Helper LISTEN service 3 no matching sample',log)
                self.assertIn('matched HTTP 37 of 37 helper pairs 34 unresolved 2',log)
                for private in ('21001','21002','24680','127.0.0.1','141','166'):
                    self.assertNotIn(private,log)
        with redirect_stdout(io.StringIO()) as out:
            self.assertIn('trace loss',self.obs.verdict(True))
        self.assertNotIn('Helper LISTEN service',out.getvalue())

    def test_inspect_patient_helper_listener_coverage_fail_closed(self):
        self.inspect_control()
        self.assertLessEqual(t.LISTEN_BASE+3*t.LISTEN_STRIDE,t.INSPECT_SIZE)
        for job in range(3):
            base=t.LISTEN_BASE+t.LISTEN_STRIDE*job
            for stamps in ((0,0),(39,40),(40,80),(49,47)):
                t.LISTEN_CONTROL.pack_into(self.mem,base,*stamps)
                self.assertEqual(self.verdict(),['inspection timing or socket coverage'])
            t.LISTEN_CONTROL.pack_into(self.mem,base,44,45)
        offset=t.LISTEN_BASE+t.LISTEN_STRIDE+t.LISTEN_CONTROL.size
        for receipt in ((140,21001,0,0,41,42),(166,21002,0,0,41,42),
                        (142,21001,0,0,41,42),(141,21002,0,0,41,42),
                        (141,21001,39,42,43,44),(141,21001,0,42,43,44),
                        (141,21001,44,43,47,48),(141,21001,42,48,47,48),
                        (141,21001,41,42,78,80),(141,21001,41,42,48,47)):
            with self.subTest(receipt=receipt):
                t.LISTEN_SAMPLE.pack_into(self.mem,offset,*receipt)
                self.assertEqual(self.verdict(),['inspection timing or socket coverage'])
        t.LISTEN_SAMPLE.pack_into(self.mem,offset,141,21001,41,42,44,45)
        self.assertFalse(self.verdict())
        t.LISTEN_SAMPLE.pack_into(self.mem,offset+t.LISTEN_SAMPLE.size,141,21001,41,42,44,45)
        self.assertEqual(self.verdict(),['inspection timing or socket coverage'])

    def test_inspect_patient_close_timeline_uses_verified_later_helper(self):
        self.inspect_control()
        # Deliver later exchanges first. The observer must compare event stamps
        # and use that helper's OS creation, not its job's launch or arrival order.
        self.obs.consume(13,0,46,sample(140,False,21001))
        self.obs.consume(13,0,47,sample(165,False,21002))
        t.LIFE.pack_into(self.mem,t.SIZE+41*t.LIFE.size,141,48,79,101,102)
        t.LIFE.pack_into(self.mem,t.SIZE+66*t.LIFE.size,166,46,79,101,102)
        for j,stamp in zip(self.chat,(45,46,50,45)):
            self.obs.opened_at[self.http[j],1]=stamp
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
        output=log.getvalue()
        self.assertIn('Close timing service 2 before later helper creation',output)
        self.assertIn('Close timing service 3 after later helper creation',output)
        self.assertIn('broker task opens before/tied/after (1, 1, 1)',output)
        self.assertIn('broker task opens before/tied/after (1, 0, 0)',output)
        self.assertEqual(output.count('refusal counts match True'),2)
        self.assertEqual(output.count('listener state unknown'),2)
        for hidden in ('21001','21002','24680','127.0.0.1','141','166'):
            self.assertNotIn(hidden,output)
        # Ties cannot distinguish a close before creation from one after.
        t.LIFE.pack_into(self.mem,t.SIZE+41*t.LIFE.size,141,46,79,101,102)
        self.obs.refused[16]=4
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
        self.assertIn('Close timing service 2 tied with later helper creation',log.getvalue())
        self.assertEqual(log.getvalue().count('refusal counts match False'),2)

    def test_inspect_patient_ambiguous_later_helper_never_receives_close_attribution(self):
        self.inspect_control()
        self.obs.consume(13,0,46,sample(140,False,21001))
        # A second job member also serves that port, using a new client port.
        for pid,tx,rx,opening,local,remote in ((140,25,37,12,31999,21001),(142,37,25,15,21001,31999)):
            for op,n in ((opening,0),(10,tx),(11,rx)):
                raw=bytearray(sample(pid))
                struct.pack_into('<I',raw,4,n)
                struct.pack_into('!HH',raw,16,remote,local)
                self.obs.consume(op,0,55,raw)
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
        self.assertIn('matching helpers 2',log.getvalue())
        self.assertNotIn('cancel-like True',log.getvalue())
        self.assertNotIn('Close timing service',log.getvalue())

    def test_inspect_patient_conflicting_sample_or_controls_withhold_timeline(self):
        self.inspect_control()
        self.obs.consume(13,0,46,sample(140,False,21001))
        # Same tuple but a contradictory local endpoint or a sample after the close.
        for src,dest,last in ((21001,24680,45),(24680,21001,49)):
            self.attempt(140,src<<16|dest,43,last)
            with redirect_stdout(io.StringIO()) as log:
                self.assertIn('unpaired or missing traffic',self.obs.verdict(False))
            self.assertNotIn('Close timing service',log.getvalue())
            self.assertNotIn('cancel-like True',log.getvalue())
        self.attempt(140,24680<<16|21001,43,45)
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
        self.assertIn('Close timing service 2',log.getvalue())
        self.assertIn('sampled connecting True',log.getvalue())
        with redirect_stdout(io.StringIO()) as log:
            self.assertIn('trace loss',self.obs.verdict(True))
        self.assertNotIn('Close timing service',log.getvalue())

    def test_inspect_patient_attempt_cannot_be_after_open_or_outside_lifetime(self):
        self.inspect_control()
        _,dest,src=self.helpers[0]
        t.LIFE.pack_into(self.mem,t.SIZE+40*t.LIFE.size,140,42,79,101,102)
        for begin,last,valid in [(41,45,False),(42,48,True),(45,50,True),
                                 (46,51,False),(51,55,False),(78,80,False)]:
            with self.subTest(begin=begin,last=last):
                self.attempt(140,src<<16|dest,begin,last)
                self.assertEqual(self.verdict(),[] if valid else ['inspection timing or socket coverage'])

    def test_inspect_patient_cancel_diagnosis_requires_intact_evidence(self):
        for issue in ('identity','loss','sampler','refusal','absent HTTP','control','parser',
                      'other helper','IPv6','extra byte'):
            with self.subTest(issue=issue):
                self.setUp()
                self.inspect_control()
                for pid,port in ((140,21001),(165,21002)):
                    self.obs.consume(13,0,46,sample(pid,False,port))
                if issue=='identity':
                    t.LIFE.pack_into(self.mem,t.SIZE+40*t.LIFE.size,0,0,0,0,0)
                elif issue=='sampler':
                    self.mem[12]=1
                elif issue=='refusal':
                    self.obs.refused.clear()
                elif issue=='absent HTTP':
                    self.obs.links.pop(self.http[0])
                elif issue=='control':
                    self.obs.short[1][2][16,1,0]=1
                elif issue=='parser':
                    self.obs.consume(13,0,46,sample(102))
                elif issue=='other helper':
                    self.obs.consume(13,0,46,sample(141,False,21001))
                elif issue=='IPv6':
                    self.obs.consume(29,0,46,sample(140,True,21001))
                elif issue=='extra byte':
                    self.obs.consume(10,0,46,sample(140,False,21001))
                with redirect_stdout(io.StringIO()) as out:
                    self.assertIn('unpaired or missing traffic',self.obs.verdict(issue=='loss'))
                self.assertNotIn('cancel-like True',out.getvalue())
                self.assertNotIn('Close timing service',out.getvalue())
                self.assertIn('Close comparison withheld',out.getvalue())

    def test_inspect_patient_short_controls_reject_unexplained_operations(self):
        self.inspect_control()
        for phase,slot,op in itertools.product((0,1),(2,3),(14,16,18)):
            with self.subTest(phase=phase,slot=slot,op=op):
                ops=self.obs.short[phase][slot]
                ops[op,1,0]=1
                self.assertEqual(self.verdict(),['inspection timing or socket coverage'])
                del ops[op,1,0]
        self.assertFalse(self.verdict())

    def test_inspect_patient_sampler_fault_survives_complete_pairs(self):
        self.inspect_control()
        # Even a pending sample on a subsequently paired tuple cannot clear
        # an independent sampler failure, e.g. the tuple disappeared and recurred.
        _,dest,src=self.helpers[0]
        self.attempt(140,src<<16|dest,41,45)
        self.assertFalse(self.verdict())
        self.mem[12]=1
        self.assertEqual(self.verdict(),['inspection timing or socket coverage'])
        self.obs.consume(13,0,46,sample(140,False,21001))
        self.assertCountEqual(self.verdict(),['inspection timing or socket coverage',
                                             'unpaired or missing traffic'])

    def test_inspect_patient_observed_counts_and_independent_faults(self):
        # Recreate counts only. The screenshot did not identify which process
        # tripped the guard, so vary that fault independently of the two closes.
        self.inspect_control()
        self.assertEqual(sum(self.obs.links[k][1][0] for k in self.http),5149)
        self.assertFalse(self.verdict())
        for pid,port in [(140,21001),(165,21002)]:
            self.obs.consume(13,0,46,sample(pid,False,port))
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
        self.assertIn('matched HTTP 37 of 37 helper pairs 34 unresolved 2',out.getvalue())
        for count in (21,13):
            self.assertIn('same target exchanges '+str(count)+' before first True',out.getvalue())
        for pid,a,b in ((103,41,80),(102,41,41),(102,41,0)):
            t.ROW.pack_into(self.mem,32+2*t.ROW.size,pid,0,a,b)
            self.assertEqual(self.verdict(),['worker identity or timing','unpaired or missing traffic'])

    def test_inspect_close_after_readiness_or_reversed_is_not_a_match(self):
        self.inspect_control()
        self.obs.consume(13,0,56,sample(140,False,21001))
        raw=bytearray(sample(165,False,21002))
        struct.pack_into('!HH',raw,16,24680,21002)
        self.obs.consume(13,0,47,raw)
        with redirect_stdout(io.StringIO()) as log:
            self.assertTrue(self.obs.verdict(False))
        self.assertEqual(log.getvalue().count('cancel-like False'),2)

    def test_inspect_every_accepted_control_required(self):
        self.inspect_control()
        for phase in (0,1):
            for j in (2,3):
                ops=self.obs.short[phase][j]
                self.obs.short[phase][j]=t.Counter({(13,1,0):1})
                self.assertIn('inspection timing or socket coverage',self.verdict())
                self.obs.short[phase][j]=ops
        self.assertFalse(self.verdict())

    def test_inspect_accepted_controls_reject_excess_closes(self):
        self.inspect_control()
        for phase in (0,1):
            for j in (2,3):
                ops=self.obs.short[phase][j]
                ops[13,1,0]+=1
                self.assertIn('inspection timing or socket coverage',self.verdict())
                ops[13,1,0]-=1
        self.assertFalse(self.verdict())

    def test_inspect_refusal_requires_one_close_with_optional_retries(self):
        self.inspect_control()
        for events,valid in [({},False),({16:4},False),({13:2},False),({13:1,12:1},False),
                             ({13:1},True),({13:1,16:4},True)]:
            with self.subTest(events=events):
                self.obs.refused=t.Counter(events)
                self.assertEqual(self.verdict(),[] if valid else ['inspection timing or socket coverage'])

    def test_inspect_mixed_cancel_layout_rejected(self):
        self.inspect_control()
        self.obs.short[1][0]=t.Counter({(13,0,0):1})
        self.assertIn('inspection timing or socket coverage',self.verdict())

    def test_inspect_cancel_not_full_refusal(self):
        self.inspect_control()
        self.obs.short[0][0][16,1,0]=4
        self.assertIn('inspection timing or socket coverage',self.verdict())

    def test_inspect_refused_never_waives_unpaired(self):
        self.inspect_control()
        self.assertFalse(self.verdict())
        # Service 2 tries the same loopback destination before a verified
        # exchange with its helper on another source port.
        self.attempt(140,24680<<16|21001,41,45)
        self.obs.consume(13,0,46,sample(140,False,21001))
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(self.obs.verdict(False),['unpaired or missing traffic'])
        self.assertIn('refusal pattern True',log.getvalue())
        self.assertIn('sampled destination confirmed later True',log.getvalue())
        self.obs.consume(10,0,47,sample(140,False,21001))
        with redirect_stdout(io.StringIO()) as log:
            self.assertTrue(self.obs.verdict(False))
        self.assertIn('refusal pattern False',log.getvalue())

    def test_inspect_no_equivalence_across_services(self):
        self.inspect_control()
        self.attempt(140,24680<<16|21002,41,45)
        self.obs.consume(13,0,46,sample(140,False,21002))
        with redirect_stdout(io.StringIO()) as log:
            self.assertTrue(self.obs.verdict(False))
        self.assertIn('sampled destination confirmed later False',log.getvalue())

    def test_inspect_missing_and_unsafe_control(self):
        self.inspect_control()
        self.attempt(140,24680<<16|21001,41,45)
        self.assertIn('inspection timing or socket coverage',self.verdict())
        self.obs.consume(10,0,21,sample(100))
        self.assertIn('unexpected refusal control traffic',self.verdict())

    def test_each_helper_group_required(self):
        for key in self.helpers:
            sides=self.obs.links.pop(key)
            self.assertIn('missing helper traffic for active service',self.verdict())
            self.obs.links[key]=sides

    def test_self_test_inside_work_still_fails(self):
        for n in (713,97):
            raw=bytearray(sample(100))
            struct.pack_into('<I',raw,4,n)
            for op in (10,11):
                self.obs.consume(op,0,60,raw)
        self.assertIn('unpaired or missing traffic',self.verdict())

    def test_each_counter_control_required(self):
        for flows in self.obs.calibrations.values():
            for six in (True,False):
                data=flows.pop(six)
                self.assertIn('TCP counter controls',self.verdict())
                flows[six]=data
        self.obs.consume(10,0,23,sample(100,False,4444))
        self.assertIn('extra calibration flow',self.verdict())

    def test_overlapping_control_fails(self):
        t.ROW.pack_into(self.mem,32+8*t.ROW.size,100,0,22,31)
        self.assertIn('calibration interval',self.verdict())

    def test_each_chat_required(self):
        for j in self.chat:
            pos=t.ENGINE_BASE+(j+1)*t.ENGINE_PEER.size-1
            self.mem[pos]=t.NORMAL
            self.assertIn('task inventory or readiness',self.verdict())
            self.mem[pos]=t.CHAT

    def test_readiness_cannot_be_deferred(self):
        self.mem[t.ENGINE_BASE+3*t.ENGINE_PEER.size-1]=t.NORMAL
        self.assertIn('request before service ready',self.verdict())

    def test_each_flow_and_side_required(self):
        for key in self.http+self.helpers:
            sides=self.obs.links.pop(key)
            self.assertTrue(self.verdict())
            self.obs.links[key]=sides
            for who in list(sides):
                counts=sides.pop(who)
                self.assertTrue(self.verdict())
                sides[who]=counts

    def test_agreeing_but_wrong_http_bytes(self):
        for k in self.http:
            a,b=self.obs.links[k].values()
            for direction in (0,1):
                a[direction]+=1
                b[1-direction]+=1
                self.assertTrue(self.verdict())
                a[direction]-=1
                b[1-direction]-=1

    def test_each_worker_external_and_parser(self):
        for i in (*range(2,8),*range(20,90)):
            raw=bytearray(sample(100+i))
            raw[8]=10
            self.obs.consume(10,0,53,raw)
            self.assertTrue(self.verdict())
            self.obs.faults.clear()
            self.obs.parser_events=0
        self.assertFalse(self.verdict())


    def test_inspect_patient_independent_flow_accounting(self):
        self.inspect_control()
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(self.obs.verdict(False),[])
        self.assertIn('71/0/0/0/0/0/0 empty connected sides 0',out.getvalue())
        for pid,port in ((140,21001),(165,21002)):
            self.obs.consume(13,0,46,sample(pid,False,port))
        with redirect_stdout(io.StringIO()) as out:
            self.assertIn('unpaired or missing traffic',self.obs.verdict(False))
        self.assertIn('71/2/0/0/0/0/0 empty connected sides 0',out.getvalue())
        self.assertNotIn('21001',out.getvalue())

    def test_pairwise_byte_counts_do_not_prove_overlapping_lifetimes(self):
        key=self.http[0]
        # Both directions balance, each lifetime is locally valid, yet
        # initiator closed before observed responder opened. Preserve doubt.
        self.obs.operations[key,1][13]=1
        self.obs.closed_at[key,1]=51
        self.obs.opened_at[key,20]=52
        self.obs.data_bounds[key,20]=(52,52)
        with redirect_stdout(io.StringIO()) as out:
            self.assertIn('flow cross-check',self.obs.verdict(False))
        self.assertIn('/0/0/0/0/1/0 empty connected sides 0',out.getvalue())

    def test_census_duplicate_close_and_loss(self):
        key=self.http[0]
        self.obs.operations[key,1][13]=2
        self.obs.closed_at[key,1]=55
        with redirect_stdout(io.StringIO()) as out:
            self.assertFalse(self.obs.census_check(len(self.obs.links),True))
        self.assertIn('/0/0/1/0/0/1 empty connected sides 0',out.getvalue())


if __name__=='__main__':
    unittest.main()
