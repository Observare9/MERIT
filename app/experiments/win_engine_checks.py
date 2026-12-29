"""Replay synthetic metadata only. No live observer or model in this suite."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import struct
import sys
import threading
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import win_engine
import win_trace as t
from win_trace_checks import sample


class PairedChecks(unittest.TestCase):
    def test_all_ordered_close_states_and_invalid_inputs(self):
        import random
        high=2**63-1
        closes=([0],[50,75,100],[101,160100],[160101,900000])
        def side(base,status,i):
            c=closes[status][i%len(closes[status])]
            return [base+10,base+100,base+20,base+50,base+c if c else 0]
        rows=[side(0,n//4,i)+side(7000,n%4,i) for n in range(16) for i in range(n+1)]
        want=tuple(range(1,17))
        before=repr(rows)
        self.assertEqual(t.close_pairs(rows),want)
        self.assertEqual(repr(rows),before)
        random.Random(3).shuffle(rows)
        for data in (rows,rows[::-1]):
            self.assertEqual(t.close_pairs(data),want)
        self.assertEqual(t.close_pairs([r[5:]+r[:5] for r in rows]),
                         tuple(want[4*b+a] for a in range(4) for b in range(4)))
        good=[10,100,20,50,75]
        self.assertEqual(t.close_pairs([[1,2,1,1,1]+[1,high,1,high,high]])[5],1)
        self.assertEqual(t.close_pairs([good+good]*1024)[5],1024)
        self.assertEqual(t.close_pairs([]),(0,)*16)
        for data in (None,(),[None],[tuple(good+good)],[good],[good+good]*1025):
            self.assertIsNone(t.close_pairs(data))
        for i,value in ((0,0),(1,10),(2,9),(3,19),(3,101),(4,49),(4,-1),
                        (4,high+1),(1,high+1),(0,True),(4,False),(3,50.0)):
            bad=good[:]
            bad[i]=value
            for pair in (good+bad,bad+good):
                self.assertIsNone(t.close_pairs([good+good,pair]))

    def test_counterfactual_visibility_against_all_small_snapshot_choices(self):
        from itertools import product
        durations=(5000,20000,50000,160000)
        def brackets(start,top):
            yield []
            for a in range(start,top+1):
                for b in range(a,top+1):
                    for rest in brackets(b+1,top):
                        yield [[a,b]]+rest
        def brute(lane,tick):
            samples=list(product(*(range(a,b+1) for a,b in lane)))
            result=[]
            for d in durations:
                choices={any(tick-d<point<tick for point in c) for c in samples}
                outside=tick-d<lane[0][0] or tick>lane[-1][1]
                result.append(3 if outside else 1 if len(choices)==2 else 2*int(True in choices))
            return tuple(result)
        high=2**63-1
        seen=set()
        checked=0
        for tick in (160003,high-2):
            for d in durations:
                for left,right in product(brackets(tick-d-2,tick-d+2),brackets(tick-2,tick+2)):
                    if left or right:
                        got=t.visibility_sweep(left+right,tick)
                        self.assertEqual(got,brute(left+right,tick))
                        seen.update(got)
                        checked+=1
        self.assertEqual(checked,63360)
        self.assertEqual(seen,{0,1,2,3})
        self.assertEqual(t.visibility_sweep([[170000,170000],[190000,196000],[200000,200000]],200000),(1,2,3,3))
        self.assertEqual(t.visibility_sweep([[1,high]],200000),(1,1,1,1))
        self.assertEqual(t.visibility_sweep([[1,1],[195000,195000],[200000,200000]],200000),(0,2,2,2))
        for bad in ([],((1,2),),[(1,2)],[[1,2],[2,3]],[[2,1]],[[True,2]],[[1,high+1]],[[1,1]]*201):
            self.assertIsNone(t.visibility_sweep(bad,1))
        for invalid in (0,True,1.0,high+1):
            self.assertIsNone(t.visibility_sweep([[1,2]],invalid))


class CoverageChecks(unittest.TestCase):
    def test_poll_boundaries_and_schema(self):
        high=2**63-1
        windows=[[1,10,20],[2,5,5],[1,20,30],[1,10030,10040],[1,60040,60050],[1,110051,high]]
        events=[[1,60051],[3,7],[1,20],[1,9],[2,6],[1,20],[1,31],[1,10041],[1,high]]
        before=repr((windows,events))
        self.assertEqual(t.poll_coverage(windows,events),(1,1,1,3,1,1,1))
        self.assertEqual(repr((windows,events)),before)
        one=[1,1,1]
        self.assertEqual(t.poll_coverage([one,[1,10002,10002]],[[1,2]]),(0,0,0,0,0,1,0))
        full=[[j,1,1] for j in (1,2,3)]*200
        self.assertEqual(t.poll_coverage(full,[[2,1]]*1024),(0,0,0,1024,0,0,0))
        bad=[[1,10,20],[2,3,4],[1,1,5]]
        self.assertEqual(t.poll_coverage(sorted(bad),[]),(0,)*7)
        for w in (bad,(),full+[one],[one]*201,[[1,5,4]],[[1,1,5],[1,4,6]],[[True,1,2]],[(1,1,1)],[[]]):
            self.assertIsNone(t.poll_coverage(w,[]))
        for e in (None,[[1,1]]*1025,[[1,0]],[[1,high+1]],[[4,1]],[[0,1]],[[1,1.0]],[[1,True]],[[1]]):
            self.assertIsNone(t.poll_coverage([],e))

    def test_snapshot_bounds_against_exhaustive_choices(self):
        from itertools import product
        def brute(lane,tick):
            spans=[]
            for snaps in product(*(range(b,e+1) for b,e in lane)):
                found=[y-x for x,y in zip(snaps,snaps[1:]) if x<=tick<=y]
                if not found:
                    return ()
                spans.extend(found)
            return min(spans),max(spans)

        def lanes(start):
            yield []
            for b in range(start,9):
                for e in range(b,9):
                    for rest in lanes(e+1):
                        yield [[b,e]]+rest

        checked=0
        for lane in lanes(1):
            if lane:
                for tick in range(1,9):
                    self.assertEqual(t.span_bounds(lane,tick),brute(lane,tick))
                    checked+=1
        self.assertEqual(checked,12768)
        lane=[[1,3],[6,8],[12,14]]
        self.assertEqual([t.span_bounds(lane,n) for n in (2,3,7,13)],[(),(3,7),(4,8),()])
        high=2**63-1
        self.assertEqual(t.span_bounds([[1,1],[high,high]],5),(high-1,high-1))
        for bad in ([],((1,2),),[[1,2],[2,3]],[[2,1]],[[True,2]],[[1,high+1]],
                    [[i,i] for i in range(1,202)]):
            self.assertIsNone(t.span_bounds(bad,1))
        for tick in (0,True,1.0,high+1):
            self.assertIsNone(t.span_bounds(lane,tick))

    def test_matches_linear_scan(self):
        import random
        rng=random.Random(7)
        gaps=(0,1,2,9999,10000,10001,49999,50000,50001,60000)
        seen=set()
        hit=[0]*7
        mixed=False
        for case in range(10_000):
            lanes={1:[],2:[],3:[]}
            ticks={}
            windows=[]
            for job,lane in lanes.items():
                at=rng.choice((1,50,2**63-400_000))
                for _ in range(rng.randint(0,4)):
                    lane.append([job,at,at+rng.choice((0,1,5))])
                    at=lane[-1][2]+rng.choice(gaps)
                ticks[job]=[v+d for w in lane for v in w[1:] for d in (-1,0,1) if v+d] or [7]
            while any(lanes.values()):
                windows.append(rng.choice([q for q in lanes.values() if q]).pop(0))
            events=[[j,rng.choice(ticks[j])] for j in rng.choices((1,2,3),k=12)]
            totals=[0]*7
            for job,tick in events:
                own=[(b,e) for j,b,e in windows if j==job]
                hits=sum(b<=tick<=e for b,e in own)
                later=[b for b,_ in own if b>tick]
                earlier=[e for _,e in own if e<tick]
                if hits>1:
                    seen.add(0)
                if earlier and later and not hits:
                    gap=min(later)-max(earlier)
                    seen.add(gap)
                    index=4+(gap>10000)+(gap>50000)
                else:
                    index=0 if not own else 3 if hits else 1 if not earlier else 2
                totals[index]+=1
            grouped=sorted(windows,key=lambda w:w[0])
            got=[t.poll_coverage(w,e) for w in (windows,grouped) for e in (events,events[::-1])]
            if got!=[tuple(totals)]*4:
                self.fail(f'mismatch in case {case}, seed 7')
            hit=[a+b for a,b in zip(hit,totals)]
            mixed |= sum(a[0]!=b[0] for a,b in zip(windows,windows[1:]))>2
        self.assertTrue(all(hit) and mixed and {0,10000,10001,50000,50001}<=seen)


class TeardownChecks(unittest.TestCase):
    def test_late_only_versus_data_and_peer_order(self):
        for side in (1,2):
            for peer,index in ((0,7),(10,8),(20,8),(21,9),(22,10),(23,11)):
                case=[side,10,20,10,11,20,22,peer,1,3]
                out=t.audit_teardown([case])
                self.assertEqual(out[side-1],tuple(int(j in (6,index)) for j in range(12)))
                self.assertFalse(any(out[2-side]))
                for j,value,expected in ((3,0,0),(3,9,1),(3,12,3),(5,21,4),(6,19,5),(6,0,6),(6,20,6)):
                    changed=case[:]
                    changed[j]=value
                    self.assertEqual(t.audit_teardown([changed])[side-1],tuple(int(k==expected) for k in range(12)))
            self.assertEqual(t.audit_teardown([[side,10,20,11,0,0,29,30,0,0]])[side-1][2],1)

    def test_teardown_capacity_and_type_safety(self):
        good=[2,10,20,12,13,14,21,19,3,1]
        self.assertEqual(t.audit_teardown([good]*2048)[1][8],2048)
        for invalid in (False,None,{},[good]*2049,[tuple(good)],[good[:-1]]):
            self.assertIsNone(t.audit_teardown(invalid))
        for j in range(10):
            for v in (True,False,1.0,-1,2**63,None,{},[]):
                self.assertIsNone(t.audit_teardown([good[:j]+[v]+good[j+1:]]))


class AttributionChecks(unittest.TestCase):
    def test_ownership_overlap_and_reversed_closes(self):
        meta=[10,20,1000,2000,1,5,10,20,25,30]
        roster=[[10,1,9],[10,20,25],[10,21,30]]
        events=[[10,13,2000,1000,15],[20,13,1000,2000,15],[10,10,1000,2000,15]]
        self.assertEqual(t.audit_probe(meta,roster,events),(0,0,0,0,0,0,0,1,1,1,0,0,0,2,0,0))
        self.assertEqual(t.audit_probe(meta,[],[]),(0,)*16)
        self.assertEqual(t.audit_probe(meta,[],[[30,13,1,2,4],[10,10,2000,1000,21]])[10:],
                         (1,1,1,0,1,1))

    def test_join_boundaries_prior_absent_and_precedence(self):
        samples=[[1,i,9,10,20,25,30,40,50] for i in range(1,5)]
        samples[2][4:6]=[0,0]
        opens=[[1,i,9,35] for i in range(1,5)]+[[2,4,9,35]]
        closes=[[1,1,20],[1,2,19],[1,3,15],[1,4,13],[1,4,22]]
        for direction in (1,-1):
            self.assertEqual(t.compare_startup(closes[::direction],opens[::direction],samples[::direction]),
                             (2,0,0,0,0,0,0,0,0,0,1,2))

    def test_every_startup_category_and_conflicting_evidence(self):
        close=[1,6,19]
        opened=[1,6,5,45]
        obs=[1,6,5,10,20,22,30,33,50]
        for index,inputs in enumerate((
                ([close]*2,[],[]),([close],[],[[2]+obs[1:]]),([close],[],[obs]),
                ([close],[opened,[1,6,7,45]],[]),([close],[opened],[]),
                ([close],[opened],[obs,obs]),([close],[opened,[1,6,5,51]],[obs]),
                ([[1,6,45]],[opened],[obs]),([[1,6,9]],[opened],[obs]),
                ([[1,6,30]],[opened],[obs]),([close],[opened],[obs]),([[1,6,20]],[opened],[obs]))):
            before=repr(inputs)
            self.assertEqual(t.compare_startup(*inputs),tuple(len(inputs[0]) if j==index else 0 for j in range(12)))
            self.assertEqual(repr(inputs),before)
        self.assertEqual(t.compare_startup([close]*4096,[opened]*4096,[obs]*4096)[0],4096)

    def test_bad_inputs_never_report_zero_errors(self):
        for method,args in ((t.audit_probe,[[1,2,3,4,5,6,7,8,9,10],[[1,2,3]],[[1,13,3,4,8]]]),
                            (t.compare_startup,[[[1,6,15]],[[1,6,5,35]],[[1,6,5,10,20,22,30,33,50]]])):
            for i,group in enumerate(args):
                for invalid in (None,True,123,{},tuple(group),group*4097):
                    self.assertIsNone(method(*args[:i],invalid,*args[i+1:]))
                flat=(method is t.audit_probe and i==0)
                line=group if flat else group[0]
                for j in range(len(line)):
                    for invalid in (False,True,-1,2**64,'1',1.0,[],None):
                        row=line[:j]+[invalid]+line[j+1:]
                        self.assertIsNone(method(*args[:i],row if flat else [row],*args[i+1:]))
        for a,b in ((0,11),(11,0),(11,9),(9,10),(11,33)):
            self.assertIsNone(t.compare_startup([],[],[[1,6,5,10,a,b,30,33,50]]))

    def test_retained_handle_against_changed_receipt(self):
        mem=bytearray(t.INSPECT_SIZE)
        kept=[]
        with redirect_stdout(io.StringIO()):
            for phase in (0,1,2):
                win_engine.clock_control(mem,phase,kept)
            win_engine.verify_controls(mem,kept)
            pid,*times=t.PROBE.unpack_from(mem,t.probe_offset(0))
            t.ROW.pack_into(mem,32+2*t.ROW.size,pid,0,0,0)
            with self.assertRaisesRegex(RuntimeError,'Reused'):
                win_engine.verify_controls(mem,kept)
            times[-1]+=1
            t.PROBE.pack_into(mem,t.probe_offset(0),pid,*times)
            with self.assertRaisesRegex(RuntimeError,'Changed'):
                win_engine.verify_controls(mem,kept)


class LifetimeChecks(unittest.TestCase):
    def test_boundary_and_skew_bins(self):
        classify=t.classify_lifetimes
        lives=[[1,100,200],[2,100,140],[2,160,200]]
        events=[[1,0,x] for x in (99,100,200,201)]+[[2,0,150],[3,0,777]]
        self.assertEqual(classify(lives,events)[0],(2,1,1,1,1,1,0,0,1,0,0))
        for op in range(6):
            ticks=[1,10000,10001,160000,160001]
            events=[[4,op,200000-x] for x in ticks]+[[4,op,300000+x] for x in ticks]
            self.assertEqual(classify([[4,200000,300000]],events[::-1])[op],
                             (0,5,5,0,0,2,2,1,2,2,1))
        for bad in [True, False, 0, -1, 1.5, None, [], {}, '1',2**63]:
            self.assertIsNone(classify([[1,bad,200]],[]))
            self.assertIsNone(classify(lives,[[1,0,bad]]))
        for bad in [True, False, -1, 1.5, None, [], {}, '1',6]:
            self.assertIsNone(classify(lives,[[1,bad,100]]))
        self.assertIsNone(classify([[1,100,100]],[]))
        self.assertIsNone(classify([[1,200,100]],[]))
        self.assertIsNone(classify([[1,100,200]]*129,[]))
        self.assertIsNone(classify([],[[1,0,100]]*65537))

    def test_generated_timing_counts(self):
        import random
        rng=random.Random(10423)
        lives=[[1,500000,800000],[2,3,4],[2,200,800000]]
        rows=[]
        expected=[[0]*11 for _ in range(6)]
        for _ in range(65536):
            op=rng.randrange(6)
            label=rng.choice([1,1,1,2,3])
            tick=rng.randint(1,1300000)
            rows.append([label,op,tick])
            bucket=expected[op]
            if label!=1:
                bucket[label+1]+=1
                continue
            if 500000<=tick<=800000:
                bucket[0]+=1
                continue
            early=tick<500000
            bucket[1 if early else 2]+=1
            gap=min(abs(tick-500000),abs(tick-800000))
            bucket[(5 if early else 8)+(gap>10000)+(gap>160000)]+=1
        original=repr(rows)
        self.assertEqual(t.classify_lifetimes(lives,rows),tuple(map(tuple,expected)))
        self.assertEqual(repr(rows),original)

    def test_probe_all_callback_orders_and_precedence(self):
        from itertools import permutations
        rows=[[1,12,0,1],[1,10,1,2],[1,11,3,3],[1,13,0,4],
              [2,15,0,1],[2,11,1,2],[2,10,3,3],[2,13,0,4]]
        for order in permutations(rows):
            self.assertEqual(t.probe_shape(list(order)),'exact')
        self.assertEqual(t.probe_shape([r[:3]+[500] for r in rows]),'exact')
        self.assertEqual(t.probe_shape(rows[:-1]),'invalid')
        self.assertEqual(t.probe_shape(rows[:-1]+[rows[1]]),'shape')
        rows[1][3]=5
        self.assertEqual(t.probe_shape(rows),'order')
        rows[1][2]=2
        self.assertEqual(t.probe_shape(rows),'bytes')
        rows[0][1]=15
        self.assertEqual(t.probe_shape(rows),'shape')
        rows[-1][0]=True
        self.assertEqual(t.probe_shape(rows),'invalid')

    def test_known_local_exchange_uses_separate_lifetimes(self):
        m=bytearray(t.INSPECT_SIZE)
        self.assertLessEqual(t.PROBE_BASE+3*t.PROBE_PORTS.size,len(m))
        for phase in (0,1,2):
            for invalid in (3,-1):
                with self.assertRaises(RuntimeError):
                    win_engine.clock_control(m,invalid)
            with redirect_stdout(io.StringIO()):
                win_engine.clock_control(m,phase)
            pid,first,last,born,exited=t.PROBE.unpack_from(m,t.probe_offset(phase))
            self.assertTrue(pid and 0<first<=born<exited<=last)
            self.assertNotEqual(pid,win_engine.os.getpid())
            a,b=t.PROBE_PORTS.unpack_from(m,t.PROBE_BASE+phase*t.PROBE_PORTS.size)
            self.assertTrue(a and b and a!=b)
            for start,length in ((t.probe_offset(phase),t.PROBE.size),
                                 (t.PROBE_BASE+phase*t.PROBE_PORTS.size,t.PROBE_PORTS.size)):
                m[start:start+length]=bytes(length)
            if phase==2:
                self.assertIn(m[14],(1,2))
                m[14]=0
            self.assertFalse(any(m))


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.mem=bytearray(t.SIZE)
        self.obs=t.EngineCounts(self.mem)
        self.mem[9:11]=bytes((2,1))
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE,24680,5555,1,1,t.NORMAL)
        for i in (0,1,*range(2,8),19,20,21):
            first,last={0:(10,20),1:(30,90),19:(100,110)}.get(i,(40,80))
            pid=100 if i in (0,1,19) else 100+i
            port={20:5555+t.ROOT_FLAG,21:5555}.get(i,0)
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,pid,port,first,last)
            if i in (0,19):
                for event in (10,11,26,27,42,43,58,59)*3:
                    self.obs.consume(event,0,first+1,sample(pid,event in (26,27,58,59)))
        for pid,port in ((100,5555),(120,5555),(120,8888),(121,8888)):
            for event in (10,11):
                self.obs.consume(event,0,60,sample(pid,False,port))

    def verdict(self,loss=False):
        with redirect_stdout(io.StringIO()):
            # These single-service unit fixtures exercise the pair matcher alone.
            return self.obs.verdict(loss,full=False)

    def test_controls_and_loss(self):
        self.assertFalse(self.verdict())
        self.assertTrue(self.verdict(True))
        self.obs.counts[19].pop('udp6-rx')
        self.assertIn('after',self.verdict())

    def test_unrelated_ignored_and_worker_traffic_detected(self):
        self.obs.consume(10,0,60,sample(999))
        self.obs.consume(10,0,91,sample(121))
        self.assertFalse(self.verdict())
        self.obs.consume(10,0,60,sample(102))
        self.assertIn('parser traffic',self.verdict())

    def test_external(self):
        raw=bytearray(sample(121))
        raw[8]=10
        self.obs.consume(10,0,60,raw)
        self.assertIn('non-loopback or UDP',self.verdict())

    def test_udp(self):
        self.obs.consume(58,0,60,sample(120,True))
        self.assertIn('non-loopback or UDP',self.verdict())

    def test_missing_or_unmatched(self):
        self.obs.consume(10,0,60,sample(121,False,8888))
        self.assertIn('unpaired or missing traffic',self.verdict())

    def test_unregistered_peer(self):
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE,24681,5555,1,1,t.NORMAL)
        self.assertTrue(self.verdict())

    def test_group_boundary(self):
        struct.pack_into('<I',self.mem,32+21*t.ROW.size+4,9999)
        self.assertTrue(self.verdict())

    def test_extra_silent_connection(self):
        self.obs.consume(12,0,60,sample(120,False,9999))
        self.assertTrue(self.verdict())

    def test_equal_totals_swapped_across_connections(self):
        self.mem[10]=2
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE+t.ENGINE_PEER.size,24681,5555,2,1,t.NORMAL)
        for op,pid,n in ((10,100,2),(11,100,1),(10,120,1),(11,120,2)):
            raw=bytearray(sample(pid))
            struct.pack_into('<I',raw,4,n)
            struct.pack_into('!H',raw,18,24681)
            self.obs.consume(op,0,60,raw)
        self.assertFalse(self.verdict())
        # Both endpoints still agree, as do the grand totals.
        a,b=(False,5555,24680),(False,5555,24681)
        self.obs.links[a],self.obs.links[b]=self.obs.links[b],self.obs.links[a]
        self.assertIn('unpaired or missing traffic',self.verdict())

    def test_reversed_direction_with_mirrored_peer(self):
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE,24680,5555,1,2,t.NORMAL)
        self.obs.links[False,5555,24680]={1:[1,2],20:[2,1]}
        self.assertFalse(self.verdict())
        self.obs.links[False,5555,24680]={1:[2,1],20:[1,2]}
        self.assertIn('unpaired or missing traffic',self.verdict())

    def test_duplicate_connection_receipt(self):
        self.mem[10]=2
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE+t.ENGINE_PEER.size,24680,5555,1,1,t.NORMAL)
        self.assertIn('invalid HTTP record',self.verdict())

    def test_empty_or_overflowing_lengths(self):
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE,24680,5555,0,1,t.NORMAL)
        self.assertIn('invalid HTTP record',self.verdict())
        self.mem[10]=255
        self.assertIn('excessive HTTP records',self.verdict())

    def test_cross_job_peer_even_when_totals_match(self):
        self.mem[9]=3
        t.ROW.pack_into(self.mem,32+22*t.ROW.size,122,9999+t.ROOT_FLAG,40,80)
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE+t.ENGINE_PEER.size,24680,9999,1,1,t.NORMAL)
        self.mem[10]=2
        for pid in (100,122):
            for event in (10,11):
                self.obs.consume(event,0,60,sample(pid,False,9999))
        self.assertFalse(self.verdict())
        for pid in (121,122):
            for event in (10,11):
                self.obs.consume(event,0,60,sample(pid,False,9876))
        self.assertTrue(self.verdict())

    def test_valid_reply_without_stop_reason_rejected(self):
        import json
        import protected_pipe
        obj=protected_pipe.sample('local','qwen3.5:9b','BLUE')
        for reason in ('length','error',''):
            obj['done_reason']=reason
            with self.assertRaises(ValueError):
                protected_pipe.decode('local','qwen3.5:9b',json.dumps(obj).encode())
        del obj['done_reason']
        with self.assertRaises((ValueError,KeyError)):
            protected_pipe.decode('local','qwen3.5:9b',json.dumps(obj).encode())

    def test_accounting(self):
        win_engine.reconcile(2,0,{1,2},{1,2},1)
        for args in [(3,0,{1,2},{1,2},1),(2,1,{1,2},{1,2},1),
                     (2,0,{1,2},{1},1),(2,0,{1,2},{1,2},3)]:
            with self.assertRaises(RuntimeError):
                win_engine.reconcile(*args)

    def test_duplicate_pid(self):
        struct.pack_into('<I',self.mem,32+21*t.ROW.size,120)
        self.assertTrue(self.verdict())

    def test_record_life_uses_retained_identity_and_preserves_faults(self):
        from unittest.mock import patch
        mem=self.mem+bytearray(t.INSPECT_SIZE-t.SIZE)
        for i in (*range(2,8),20,21):
            t.LIFE.pack_into(mem,t.SIZE+i*t.LIFE.size,t.row(mem,i)[0],
                             39 if i<8 else 40,79,101,102)
        def times(handle,born,exited,kernel,user):
            self.assertIs(handle,pin)
            born._obj.value=40
            exited._obj.value=79
            return 1
        pin=object()
        with patch.object(win_engine.k,'OpenProcess',side_effect=AssertionError),\
             patch.object(win_engine.k,'GetProcessTimes',side_effect=times),\
             patch.object(win_engine.k,'GetProcessId',side_effect=[515,121]) as identity,\
             patch.object(win_engine.time,'monotonic_ns',return_value=102):
            for handle,reason in [(None,'helper missing handle'),(pin,'helper handle mismatch'),(pin,None)]:
                t.LIFE.pack_into(mem,t.SIZE+21*t.LIFE.size,0,0,0,0,0)
                win_engine.record_life(mem,21,handle,101)
                _,faults=t.worker_audit(mem,2,lifetimes=True)
                self.assertEqual(faults,{reason:1} if reason else {})
            identity.assert_called_with(pin)

    def test_job_shutdown_refreshes_exit_without_extending_observation(self):
        from contextlib import ExitStack
        from unittest.mock import Mock,patch
        mem=self.mem+bytearray(t.INSPECT_SIZE-t.SIZE)
        for i in range(2,8):
            t.LIFE.pack_into(mem,t.SIZE+i*t.LIFE.size,100+i,39,79,101,102)
        job=object.__new__(win_engine.Engine)
        job.root=120
        job.stack=ExitStack()
        job.abort=threading.Event()
        job.complete=True
        job.reader,job.wait,job.release_handles=Mock(),Mock(),Mock()
        job.job=object()
        job.errors=[]
        job.exits={120}
        job.handles={120:object(),121:object()}
        job.seen={pid:win_engine.worker_exit(mem,pid-100,handle,101)
                  for pid,handle in job.handles.items()}
        signaled=set()
        def status(handle,timeout):
            signaled.add(handle)
            return 0
        def times(handle,born,exited,kernel,user):
            born._obj.value=40
            exited._obj.value=79 if handle in signaled else 0
            return 1
        def stats(job,kind,data,size,unused):
            data._obj.total=2
            return 1
        with patch.object(win_engine.k,'GetProcessTimes',side_effect=times),\
             patch.object(win_engine.k,'GetProcessId',side_effect=[120,120,121]),\
             patch.object(win_engine.k,'QueryInformationJobObject',side_effect=stats),\
             patch.object(win_engine.win,'status',side_effect=status),\
             patch.object(win_engine.time,'monotonic_ns',side_effect=[102,103]),\
             patch.object(t,'clock',side_effect=[81,85]),redirect_stdout(io.StringIO()):
            # Only the root received an early exit message. Its helper uses
            # the signaled handle as the sole exit confirmation.
            job.seen[120]()
            self.assertEqual(t.LIFE.unpack_from(mem,t.SIZE+20*t.LIFE.size)[2],0)
            job.close()
        self.assertEqual(job.exits,{120,121})
        for i,stop,closed in [(20,81,102),(21,85,103)]:
            self.assertEqual(t.row(mem,i)[3],stop)
            self.assertEqual(t.LIFE.unpack_from(mem,t.SIZE+i*t.LIFE.size),(100+i,40,79,101,closed))
        self.assertFalse(t.worker_audit(mem,2,lifetimes=True)[1])

    def test_confirmed_lifetime_cannot_rewrite_conflicting_records(self):
        from unittest.mock import patch
        mem=self.mem+bytearray(t.INSPECT_SIZE-t.SIZE)
        def times(handle,born,exited,kernel,user):
            born._obj.value=40
            exited._obj.value=79
            return 1
        offset=t.SIZE+20*t.LIFE.size
        with patch.object(win_engine.k,'GetProcessTimes',side_effect=times),\
             patch.object(win_engine.k,'GetProcessId',return_value=120):
            for old in [(119,40,0,101,102),(120,39,0,101,102),(120,40,78,101,102),
                        (120,40,0,100,102)]:
                t.LIFE.pack_into(mem,offset,*old)
                with self.assertRaisesRegex(RuntimeError,'Conflicting'):
                    win_engine.record_life(mem,20,object(),101,confirm=True)
                self.assertEqual(t.LIFE.unpack_from(mem,offset),old)

    def test_wrong_response_size_despite_peer_agreement(self):
        self.obs.links[False,5555,24680]={1:[1,2],20:[2,1]}
        self.assertIn('unpaired or missing traffic',self.verdict())

    def test_expired_probe_requires_later_ready_and_both_sides(self):
        self.obs.links[False,5555,24680]={1:[1,0],20:[0,1]}
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE,24680,5555,1,0,t.NORMAL)
        self.assertIn('invalid HTTP record',self.verdict())
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE,24680,5555,1,0,t.EXPIRED)
        self.assertIn('unresolved readiness probe',self.verdict())
        self.mem[10]=2
        t.ENGINE_PEER.pack_into(self.mem,t.ENGINE_BASE+t.ENGINE_PEER.size,24681,5555,1,1,t.READY)
        self.obs.links[False,5555,24681]={1:[1,1],20:[1,1]}
        self.assertFalse(self.verdict())
        del self.obs.links[False,5555,24680][20]
        self.assertIn('unpaired or missing traffic',self.verdict())

    def test_empty_internal_connection_is_incomplete(self):
        self.obs.links[False,8888,24680]={20:[1,0],21:[0,1]}
        self.assertTrue(self.verdict())

    def test_meter_rejects_missing_pending_and_excess(self):
        m=win_engine.win_counts.Meter()
        for row in [None,(1,1,0,0),(2,2,2,0),(1,3,2,0),(1,3,2,2),(1,0,0,0)]:
            m.closed={0:row} if row else {}
            with self.assertRaises(RuntimeError),redirect_stdout(io.StringIO()):
                m.verify([1])
        m.closed={0:(1,3,2,1)}
        self.assertEqual(m.verify([1])['received'],2)
        m.active[0]=1
        with self.assertRaises(RuntimeError):
            m.verify([1])

    def test_meter_timeout_needs_same_service_later(self):
        m=win_engine.win_counts.Meter()
        m.closed={0:(1,0,0,0),1:(3,5,5,0)}
        m.expired={0:5555}
        for ready in [{},{1:7777},{0:5555}]:
            m.ready=ready
            with self.assertRaises(RuntimeError),redirect_stdout(io.StringIO()):
                m.verify([1,3])
        m.ready={1:5555}
        self.assertEqual(m.verify([1,3])['startup_timeouts'],1)

    def test_first_task_sampling_is_bounded_and_one_shot(self):
        from unittest.mock import patch
        win=win_engine.StartupWindow()
        done=threading.Event()
        self.assertEqual(win.report(),'not triggered')
        with patch.object(win_engine.time,'monotonic_ns',return_value=1000), patch.object(win_engine.time,'sleep') as wait:
            win.arm()
            for _ in range(200):
                self.assertFalse(win.wait(done))
            self.assertEqual(win.polls,200)
            self.assertEqual(wait.call_count,199)
            done.set()
            self.assertTrue(win.wait(done))
        with patch.object(win_engine.time,'monotonic_ns',return_value=2000):
            win.arm()
            self.assertEqual(win.start,1000)
            self.assertEqual(win.polls,200)

    def test_startup_gap_and_stop(self):
        from unittest.mock import patch
        win=win_engine.StartupWindow()
        done=threading.Event()
        with patch.object(win_engine.time,'monotonic_ns',side_effect=[0,1,3000000,500000000]):
            win.arm()
            self.assertFalse(win.wait(done))
            self.assertEqual(win.gap,3000000)
            done.set()
            self.assertTrue(win.wait(done))
            self.assertEqual(win.polls,1)
            self.assertIn('3.0 ms',win.report())

    def test_reserved_ports_and_ordered_receipts(self):
        import win_service
        from contextlib import ExitStack
        import socket
        with ExitStack() as stack:
            target=stack.enter_context(socket.socket())
            target.bind(('127.0.0.1',0))
            target.listen(1)
            port=target.getsockname()[1]
            pool=win_service.FixtureSockets(stack,port)
            with self.assertRaises(ValueError):
                pool.connect(('127.0.0.1',0),1)
            self.assertEqual(len(pool.remaining),46)
            receipts=[]
            for _ in range(46):
                with pool.connect(('127.0.0.1',port),2) as client,target.accept()[0] as peer:
                    receipts.append([peer.getpeername()[1],1,2])
            self.assertEqual(len(set(pool.order)),46)
            pool.verify(receipts)
            for wrong in [receipts[:-1],receipts[::-1],receipts[:45]+receipts[:1],
                          [[receipts[0][0],False,2]]+receipts[1:]]:
                with self.assertRaises(ValueError):
                    pool.verify(wrong)
            with self.assertRaises(ValueError):
                pool.connect(('127.0.0.1',port),1)
        self.assertEqual(client.fileno(),-1)

    def test_socket_control(self):
        win_engine.win_counts.control()

    def test_pending_control_exact_owner_direction_and_state(self):
        from unittest.mock import patch
        import os
        pid=os.getpid()
        def pending(local,remote,state=3,owner=pid):
            ip=bytes((127,0,0,1))
            raw=struct.pack('<I',state)+ip+struct.pack('!Hxx',local)+ip+struct.pack('!Hxx',remote)+struct.pack('<I',owner)
            return pid,raw
        target=pending(50001,50002)
        other=[pending(50002,50001),pending(50001,50003)]
        with patch.object(win_engine.win,'owned_rows') as table:
            for rows,value in ((other,0),(other+[target],1)):
                table.return_value=rows
                self.assertEqual(win_engine.pending_control(50001,50002),value)
                self.assertEqual(table.call_args.args[0],{pid})
            for rows in ([target,target],[pending(50001,50002,5)],[pending(50001,50002,owner=pid+1)]):
                table.return_value=rows
                with self.assertRaises(RuntimeError):
                    win_engine.pending_control(50001,50002)

    def test_focus_control_order_with_real_sockets_simulated_table(self):
        from unittest.mock import patch
        mem=bytearray(t.FOCUS_SIZE)
        with redirect_stdout(io.StringIO()), patch.object(win_engine,'pending_control',side_effect=[0,0,0,1,0]*2) as lookup:
            for phase in (0,1):
                win_engine.short_controls(mem,phase)
                calls=lookup.call_args_list[-5:]
                self.assertEqual(calls[0],calls[1])
                self.assertEqual(calls[2:],[calls[2]]*3)
                self.assertNotEqual(calls[0],calls[2])
                for j in range(2):
                    a,b,mask=t.CANCEL.unpack_from(mem,t.CANCEL_BASE+(2*phase+j)*t.CANCEL.size)
                    self.assertTrue(0<a<b and mask==2*j)

    def test_focus_rechecks_both_retained_identities(self):
        mem=bytearray(t.FOCUS_SIZE)
        retained=[]
        with redirect_stdout(io.StringIO()):
            win_engine.clock_control(mem,0,retained)
            with self.assertRaisesRegex(RuntimeError,'Missing'):
                win_engine.verify_controls(mem,retained)
            win_engine.clock_control(mem,1,retained)
            win_engine.verify_controls(mem,retained)

    def test_short_control_receipts_fit_unused_space(self):
        page=bytearray(t.SIZE)
        with redirect_stdout(io.StringIO()):
            for phase in (0,1):
                win_engine.short_controls(page,phase)
                ports=struct.unpack_from('<8H',page,t.SHORT_BASE+phase*16)
                self.assertTrue(all(ports))
                self.assertEqual(len(set(ports)),8)
        self.assertFalse(any(page[:t.SHORT_BASE]))
        self.assertLessEqual(t.SHORT_BASE+32,t.ENGINE_BASE)
        self.assertFalse(any(page[t.SHORT_BASE+32:]))

    @staticmethod
    def listener(pid,port,*,state=2,ip=bytes((127,0,0,1))):
        return pid,struct.pack('<I',state)+ip+struct.pack('!Hxx',port)+bytes(8)+struct.pack('<I',pid)

    def poll_listeners(self,rows,*,status=None):
        from unittest.mock import Mock,patch
        job=Mock(root=811,port=54000,seen={811:1,812:2,813:3,814:4},
                 handles={811:'root',812:'peer',813:None,814:'exited',815:'other'})
        job.poll.return_value=None
        done=Mock()
        done.wait.side_effect=[False]*len(rows)+[True]
        mem=bytearray(t.INSPECT_SIZE)
        def live(handle,timeout):
            self.assertIn(handle,('peer','exited'))
            self.assertEqual(timeout,0)
            return status(handle) if status else 0 if handle=='exited' else None
        with patch.object(win_engine.win,'owned_rows',side_effect=rows) as table, \
                patch.object(win_engine.win,'status',side_effect=live), \
                patch.object(t,'clock',side_effect=range(100,180)):
            polls,_,faults=win_engine.sample_attempts(mem,job,{},done,threading.Lock(),service=2)
            self.assertEqual(polls,len(rows))
            self.assertEqual(table.call_count,len(rows))
            for call in table.call_args_list:
                self.assertEqual(call.args[0],{811,812})
        base=t.LISTEN_BASE+t.LISTEN_STRIDE
        self.assertFalse(any(mem[t.LISTEN_BASE:base]))
        self.assertFalse(any(mem[base+t.LISTEN_STRIDE:]))
        self.assertEqual(bool(mem[12]),bool(faults))
        return mem,base,faults

    def test_sample_preserves_actual_query_bounds_across_multiple_polls(self):
        service=self.listener(811,54000)
        ip=bytes((127,0,0,1))
        pending=(811,struct.pack('<I',3)+ip+struct.pack('!Hxx',51111)+ip+
                 struct.pack('!Hxx',52111)+struct.pack('<I',811))
        mem,_,faults=self.poll_listeners([[service,pending],[service,pending],[service]])
        self.assertFalse(faults)
        self.assertEqual(t.row(mem,11),(811,(51111<<16)|52111,100,103))
        self.assertEqual(t.POLL.unpack_from(mem,t.poll_offset(11)),(102,103))
        self.assertEqual(t.POLL.unpack_from(mem,t.poll_offset(12)),(0,0))

    def test_same_poll_pinned_helper_only_and_first_listener_bracket(self):
        service=self.listener(811,54000)
        listening=self.listener(812,55000)
        ordinary=self.listener(812,55000,state=5)
        mem,base,faults=self.poll_listeners([[service],[ordinary],[listening],[listening]])
        self.assertFalse(faults)
        self.assertEqual(t.LISTEN_CONTROL.unpack_from(mem,base),(100,101))
        pos=base+t.LISTEN_CONTROL.size
        self.assertEqual(t.LISTEN_SAMPLE.unpack_from(mem,pos),(812,55000,102,103,104,105))
        self.assertFalse(any(mem[pos+t.LISTEN_SAMPLE.size:]))
        self.assertFalse(any(t.row(mem,11)))

    def test_helper_that_exits_during_poll_is_never_attributed(self):
        live=iter((None,0))
        mem,base,faults=self.poll_listeners([[self.listener(811,54000),self.listener(812,55000)]],
                                          status=lambda h:next(live) if h=='peer' else 0)
        self.assertFalse(faults)
        self.assertFalse(any(mem[base+t.LISTEN_CONTROL.size:]))

    def test_missing_controls_wrong_owner_ambiguous_and_broad_binds_rejected(self):
        service=self.listener(811,54000)
        helper=self.listener(812,55000)
        for snapshots,cause in [
                ([[helper]],'missing service listener control'),
                ([[service,helper,helper]],'ambiguous helper listener'),
                ([[service,helper],[],[helper]],'ambiguous helper listener'),
                ([[service,self.listener(813,55000)]],'unattributed listener row'),
                ([[service,(812,service[1])]],'unattributed listener row'),
                ([[service,self.listener(812,55000,ip=bytes(4))]],'unexpected listener binding'),
                ([[service,self.listener(811,54001)]],'unexpected service listener'),
                ([[service]+[self.listener(812,55000+i) for i in range(t.LISTEN_MAX+1)]],
                 'helper listener overflow')]:
            with self.subTest(cause=cause):
                self.assertEqual(self.poll_listeners(snapshots)[2],[cause])

    def test_focus_sampling_excludes_steady_polls_and_keeps_clocks_separate(self):
        from unittest.mock import Mock,patch
        job=Mock(root=811,port=54000,seen={811},handles={})
        job.poll.return_value=None
        ip=bytes((127,0,0,1))
        pending=struct.pack('<I',3)+ip+struct.pack('!Hxx',50001)+ip+struct.pack('!Hxx',50002)+struct.pack('<I',811)
        for count in (199,200):
            mem=bytearray(t.FOCUS_SIZE)
            def waiting(done):
                window.polls=min(window.polls+1,count)
                return window.wait.call_count>count+1
            window=Mock(polls=0)
            window.wait.side_effect=waiting
            with patch.object(win_engine.win,'owned_rows',return_value=[self.listener(811,54000),(811,pending)]), \
                    patch.object(t,'clock',side_effect=range(10**17,10**17+500)), \
                    patch.object(win_engine.time,'monotonic_ns',side_effect=range(0,300000000,1000000)):
                result=win_engine.sample_attempts(mem,job,{},Mock(),threading.Lock(),service=2,window=window)
            self.assertEqual(result,(count+1,1.0,[] if count==200 else ['incomplete startup coverage']))
            for i in range(count):
                a=10**17+2*i
                self.assertEqual(t.POLL.unpack_from(mem,t.focus_offset(2,i)),(a,a+1))
            self.assertFalse(any(mem[t.INSPECT_SIZE:t.focus_offset(2,0)]))
            self.assertFalse(any(mem[t.focus_offset(3,0):]))
            self.assertEqual(t.POLL.unpack_from(mem,t.poll_offset(11)),(a+2,a+3))

    def test_only_service_connecting_samples_retained(self):
        from unittest.mock import Mock,patch
        def tcp(state,other=b'\x7f\0\0\1'):
            return (state.to_bytes(4,'little')+b'\x7f\0\0\1'+struct.pack('!Hxx',50001)
                    +other+struct.pack('!Hxx',50002)+bytes(4))
        job=Mock(root=911)
        job.poll.return_value=None
        done=Mock()
        done.wait.side_effect=[False,False,True]
        mem=bytearray(t.SIZE)
        seen={}
        with patch.object(win_engine.win,'owned_rows',return_value=[
                (911,tcp(3)),(911,tcp(5)),(911,tcp(2))]) as table:
            polls,gap,faults=win_engine.sample_attempts(mem,job,seen,done,threading.Lock())
            self.assertEqual((polls,faults),(2,[]))
            self.assertIsNotNone(gap)
            self.assertEqual(table.call_args.args[0],{911})
        self.assertEqual(seen,{(911,50001<<16|50002):11})
        self.assertEqual(t.row(mem,11)[:2],(911,50001<<16|50002))
        self.assertFalse(mem[12])
        done.wait.side_effect=[False,True]
        with patch.object(win_engine.win,'owned_rows',return_value=[(911,tcp(3,bytes(4)))]):
            win_engine.sample_attempts(mem,job,seen,done,threading.Lock())
        self.assertTrue(mem[12])

    def test_sample_ambiguity_and_coverage_fail_closed(self):
        from unittest.mock import Mock,patch
        def attempt(port=50001):
            return 911,struct.pack('<I',3)+b'\x7f\0\0\1'+struct.pack('!Hxx',port)+\
                b'\x7f\0\0\1'+struct.pack('!Hxx',50002)+struct.pack('<I',911)
        a=attempt()
        for snapshots,issue,count in [
                ([], 'no polls',0),
                ([[a,a]],'ambiguous attempt',1),
                ([[a],[],[a]],'ambiguous attempt',1),
                ([[a],[],[a],[a]],'ambiguous attempt',1),
                ([[attempt(0)]],'invalid ports',0),
                ([[attempt(50002)]],'invalid ports',0),
                ([[(910,a[1])]],'invalid row',0),
                ([[(911,a[1][:-1])]],'invalid row',0),
                ([[attempt(50100+i) for i in range(9)]],'overflow',8)]:
            with self.subTest(issue=issue,polls=len(snapshots)):
                job,done=Mock(root=911),Mock()
                job.poll.return_value=None
                done.wait.side_effect=[False]*len(snapshots)+[True]
                mem,seen=bytearray(t.SIZE),{}
                with patch.object(win_engine.win,'owned_rows',side_effect=snapshots),\
                     patch.object(t,'clock',side_effect=range(100,120)):
                    polls,_,faults=win_engine.sample_attempts(mem,job,seen,done,threading.Lock())
                self.assertEqual((mem[12],polls,faults,len(seen)),(1,len(snapshots),[issue],count))
                self.assertFalse(any(t.row(mem,19)))
                if count==1:
                    self.assertEqual(t.row(mem,11)[2:],(100,101))

    def test_sample_gap_and_shared_slots(self):
        from unittest.mock import Mock,patch
        mem,seen,lock=bytearray(t.SIZE),{},threading.Lock()
        for i in range(3):
            pid=911+i
            job,done=Mock(root=pid),Mock()
            job.poll.return_value=None
            done.wait.side_effect=[False,False,False,True]
            raw=struct.pack('<I',3)+b'\x7f\0\0\1'+struct.pack('!Hxx',50000+i)+\
                b'\x7f\0\0\1'+struct.pack('!Hxx',50010)+struct.pack('<I',pid)
            with patch.object(win_engine.win,'owned_rows',return_value=[(pid,raw)]),\
                 patch.object(win_engine.time,'monotonic_ns',side_effect=[1,25000001,62500001]):
                self.assertEqual(win_engine.sample_attempts(mem,job,seen,done,lock),(3,37.5,[]))
            self.assertEqual(t.row(mem,11+i)[:2],(pid,(50000+i)<<16|50010))
        self.assertEqual((len(seen),mem[12]),(3,0))

    def test_longer_wait_only_until_first_status_for_each_service(self):
        from http.client import HTTPConnection
        from unittest.mock import Mock,patch
        for patient in (False,True):
            meter=win_engine.win_counts.Meter(patient=patient)
            calls=[('POST','/api/chat',1,50001),('GET','/api/status',3,50001),
                   ('GET','/api/status',1,50001),('GET','/api/status',1,50001),
                   ('GET','/api/status',1,50002),('GET','/api/tags',1,50003)]
            with patch.object(HTTPConnection,'getresponse',return_value=Mock(status=200)),meter.watch():
                for i,(method,route,timeout,port) in enumerate(calls):
                    c=HTTPConnection('127.0.0.1',port,timeout=timeout)
                    c.sock=Mock()
                    c.lab_connection=i
                    meter.active[c.sock]=[i,0,0]
                    c.putrequest(method,route)
                    c.getresponse()
                    if patient and i in (2,4):
                        c.sock.settimeout.assert_called_once_with(8)
                    else:
                        c.sock.settimeout.assert_not_called()
                    self.assertEqual(c.timeout,timeout)
                    self.assertEqual(c.lab_chat,i==0)
            self.assertEqual(meter.ready,{2:50001,3:50001,4:50002})

    def test_paired_lab_does_not_reuse_a_page_after_failure(self):
        from unittest.mock import patch
        block=bytearray(2*t.SIZE)
        def stop(page,dev,patient=False):
            if patient:
                self.assertFalse(any(page))
                raise RuntimeError('fixture interruption')
            page[8]=3
        with patch.object(win_engine,'run',stop),redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(RuntimeError,'fixture interruption'):
                win_engine.compare(block,True)
            self.assertEqual(block[8],4)
            with self.assertRaisesRegex(RuntimeError,'Existing'):
                win_engine.compare(block,True)

    def test_sensor_prompts_disclose_only_four_labels(self):
        import json
        import local_assignment
        expected={'early':('healthy',False,False,False,'WAIT'),
                  'allowed':('stale',True,True,False,'WAIT'),
                  'late':('outage',True,True,False,'WAIT'),
                  'cut':('healthy',False,False,True,'WAIT'),
                  'fresh':('healthy',False,True,True,'REVIEW')}
        prefixes=set()
        for mode,(status,opened,held,linked,label) in expected.items():
            task,word=local_assignment.exercise(mode)
            prefix,raw=task.split('{',1)
            prefixes.add(prefix)
            self.assertEqual(word,label)
            self.assertEqual(json.loads('{'+raw),dict(final_state=status,alert_open=opened,
                                                     cached_reading_held=held,linked_recovery=linked))
        self.assertEqual(len(prefixes),1)
        self.assertFalse(any(ch.isdigit() for ch in prefixes.pop()))

    def test_sensor_model_fixture_refuses_other_modes(self):
        import local_assignment
        with self.assertRaises(KeyError):
            local_assignment.exercise('actual')
        for dev,direct in [(False,True),(True,False),(False,False)]:
            with self.assertRaises(ValueError):
                local_assignment.trial(development=dev,direct=direct,sensor=True)

    def test_idle_counter_never_counts_application_data(self):
        import socket
        counts=win_engine.win_counts
        with socket.create_server(('127.0.0.1',0)) as server, \
             socket.create_connection(server.getsockname(),timeout=4) as client, \
             server.accept()[0] as peer:
            peer.ioctl(socket.SIO_KEEPALIVE_VALS,(1,1000,1000))
            idle=counts.idle_count(client,2.4)
            self.assertEqual(counts.totals(client),(0,idle))
            peer.sendall(b'12345')
            self.assertEqual(counts.idle_count(client,1),0)
            with client.makefile('rb') as inp:
                self.assertEqual(inp.read(5),b'12345')
            self.assertEqual(counts.totals(client),(0,idle+5))


if __name__=='__main__':
    unittest.main()
