"""Negative controls for assignment admission, budget and Windows observer."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
import win_assignments as lab
from win_assignments import budget,trace,encode,decode
from win_trace_checks import sample


class Tests(unittest.TestCase):
    def setUp(self):
        self.packets=list(map(str,range(10)))
        self.provider=budget.Fixture(self.packets)
        self.key=self.provider.issue()

    def test_revocation(self):
        p=self.provider
        for i in range(10):
            self.assertEqual('mock',p.reply(self.key,str(i),'mock',budget.MODEL))
        self.assertEqual(p.spent,budget.LIMIT)
        with self.assertRaises(ValueError):
            p.reply(self.key,'0','mock',budget.MODEL)
        p.revoke()
        with self.assertRaises(ValueError): p.check(self.key)
        with self.assertRaises(ValueError): p.issue()

    def test_scope(self):
        p=self.provider
        for key,value,model in [(self.key,'1',budget.MODEL),(b'other','0',budget.MODEL),
                                (self.key,'0','other'),(self.key,'0 ',budget.MODEL)]:
            with self.assertRaises(ValueError): p.reply(key,value,'mock',model)
        self.assertEqual(p.used,0)
        with patch.object(budget,'LIMIT',9999):
            with self.assertRaises(ValueError): p.reply(self.key,'0','mock',budget.MODEL)
        self.assertEqual(p.used,0)

    def test_expiry(self):
        for clock,deadline in [('time',self.provider.expires),('monotonic',self.provider.deadline)]:
            with patch.object(budget.time,clock,return_value=deadline):
                with self.assertRaises(ValueError): self.provider.check(self.key)

    def test_abort_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            tasks=lab.prepare(Path(tmp))
            packets=[(t.root/'brief.json').read_text() for t in tasks]
            with self.assertRaises(TimeoutError),budget.session(tasks,packets) as call:
                with patch.object(budget.Fixture,'reply',side_effect=TimeoutError):
                    call(0,packets[0],'mock')
            rows=tasks[0].receipts()
            self.assertEqual([r['recipient'] for r in rows],
                             ['baseline','credential-issued','reserve','credential-revoked'])
            self.assertTrue(decode(rows[-1]['answer'])['detail']['uncertain'])
            with self.assertRaises(ValueError): call(0,packets[0],'mock')

    def test_changes(self):
        for _,msg,answer in lab.MESSAGES:
            self.assertEqual(lab.validate(msg,encode(dict(changes={'message.txt':answer}))),answer)
        for text in ['Duration 3 minutes.','Duration 5\nminutes.','Run <5>.','Run 5 %s.',
                     'Duration 5 minutes.','Long 5 '+'m'*100+'.','Duration 5 {user}.']:
            with self.assertRaises(ValueError):
                lab.validate('Duration 5 minutes.',encode(dict(changes={'message.txt':text})))
        with self.assertRaises(ValueError):
            lab.validate('Example.',encode(dict(changes={'extra.txt':'Something else.'})))

    def observed(self):
        mem=bytearray(trace.SIZE)
        check=trace.AssignmentCounts(mem)
        for i,start in [(0,1),(19,1300)]:
            trace.ROW.pack_into(mem,32+i*trace.ROW.size,7,0,start,start+1)
            for op in (10,11,26,27,42,43,58,59)*3:
                check.consume(op,0,start,sample(7,op in (26,27,58,59)))
        for n,i in enumerate(check.relays):
            base=10+n*100
            for role,start,end,port in [(22+n,1,3,0),(i,4,90,5555),(i+1,5,80,5555)]:
                trace.ROW.pack_into(mem,32+role*trace.ROW.size,100+role,port,base+start,base+end)
                if port:
                    for op in (10,11):
                        check.consume(op,0,base+10,sample(100+role))
        return check

    def test_observer(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.observed().verdict(False),[])
            self.assertTrue(self.observed().verdict(True))
            for mutate in (lambda c:c.counts[17].update(rx=1),
                           lambda c:c.flows[21].add(1),
                           lambda c:c.counts[31].update(unexpected=1),
                           lambda c:c.mem.__setitem__(32+trace.ROW.size,102),
                           lambda c:trace.ROW.pack_into(c.mem,32+trace.ROW.size*19,7,0,0,0),
                           lambda c:c.faults.update(schema=1)):
                check=self.observed()
                mutate(check)
                self.assertTrue(check.verdict(False))

    def test_quiet_zero_byte_and_unapproved_endpoints(self):
        with redirect_stdout(io.StringIO()):
            for eid,six,port in [(13,False,5556),(26,True,5555),(42,False,5555),
                                 (58,True,5555),(10,False,5556)]:
                check=self.observed()
                frame=bytearray(sample(102,six,port))
                if eid==13:
                    frame[4:8]=bytes(4)
                check.consume(eid,0,25,frame)
                self.assertIn('assignment 1',check.verdict(False))
            check=self.observed()
            check.counts[2].clear()
            self.assertIn('assignment 1',check.verdict(False))
            check=self.observed()
            check.consume(13,0,12,sample(122))
            self.assertIn('assignment 1',check.verdict(False))

    def test_require_three_exact_access_denials(self):
        class Probe:
            def __init__(self,output):
                self.stdout=io.BytesIO(output)
                self.stderr=io.BytesIO()
            def wait(self,ms): return 0
        for output in (b'0 5 5',b'5 0 5',b'5 5 0',b'5 5 2',b'',b'5 5 5 extra'):
            with self.assertRaises(ValueError): lab.check_probe(Probe(output))
        lab.check_probe(Probe(b'5 5 5\r\n'))


if __name__=='__main__':
    unittest.main()
