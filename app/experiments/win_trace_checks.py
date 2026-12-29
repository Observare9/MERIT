"""Synthetic ETW records and local short-flow controls. Never start a trace here."""
from contextlib import redirect_stdout
from pathlib import Path
import io
import struct
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import win_trace as t
import win_trace_lab as lab


def sample(pid,six=False,port=5555):
    loop=bytes(15)+b'\1' if six else b'\x7f\0\0\1'
    return struct.pack('<II',pid,1)+loop*2+struct.pack('!HH',port,24680)


class EventTest(unittest.TestCase):
    def setUp(self):
        self.mem=bytearray(t.SIZE)
        self.obs=t.Counts(self.mem)
        for i in range(len(t.LABELS)):
            start,end=(10,30) if i==0 else (120,140) if i==19 else (35,110) if i==20 else (45,100)
            pid=100 if i in (19,20) else 100+i
            t.ROW.pack_into(self.mem,32+i*t.ROW.size,pid,5555,start,end)
            if i in t.PARSERS or i in (20,21): continue
            early='-early-' in t.LABELS[i]
            ops=(11,) if early and i%2 else (10,) if early else (10,11)
            for op in ((10,11,26,27,42,43,58,59)*3 if i in (0,19) else ops):
                self.obs.consume(op,0,(start+end)//2,sample(pid,op in (26,27,58,59)))
        for i in range(t.EXPECTED):
            peer=31000+i
            t.FLOW.pack_into(self.mem,t.FLOW_BASE+i*t.FLOW.size,peer,10+i,3)
            for pid,tx,rx in ((100,10+i,3),(121,3,10+i)):
                for op,size in ((10,tx),(11,rx)):
                    raw=bytearray(sample(pid))
                    struct.pack_into('<I',raw,4,size)
                    struct.pack_into('!H',raw,18,peer)
                    self.obs.consume(op,0,70,raw)

    def verdict(self,loss=False):
        with redirect_stdout(io.StringIO()):
            return self.obs.verdict(loss)

    def test_calibrated(self):
        t.layout()
        self.assertFalse(self.verdict())
        self.assertTrue(self.verdict(True))
        for i in (0,19):
            self.obs.counts[i].pop('udp6')
            self.assertIn(t.LABELS[i],self.verdict())

    def test_unexpected(self):
        self.obs.consume(10,0,50,sample(200))
        self.obs.consume(10,0,101,sample(101,False,3000))
        self.assertFalse(self.verdict())
        self.obs.consume(10,0,51,sample(101,False,3000))
        self.obs.consume(58,0,55,sample(104,True))
        self.assertEqual(len(self.verdict()),2)

    def test_missing_bytes_or_pid(self):
        self.obs.consume(10,0,65,sample(106))
        self.obs.counts[7].clear()
        self.obs.consume(11,1,68,sample(108))
        self.assertEqual(len(self.verdict()),3)

    def test_truncation_rejected_for_every_role(self):
        self.obs.consume(26,0,20,sample(100,True)[:38],38,10)
        self.assertIn('short network record',self.verdict())
        self.obs.faults.clear()
        self.obs.consume(26,0,70,sample(101,True)[:38],38,10)
        self.assertTrue(self.verdict())
        self.obs.consume(10,0,70,sample(117))
        self.assertIn('local-parser',self.verdict())

    def test_session_number_never_controls_read_length(self):
        import ctypes as c
        data=c.create_string_buffer(sample(100,True)+b'x'*30)
        # Pack independently using the SDK offsets, including logger ID 38 from the lab.
        for logger in (0,1,38,65535):
            for length in (0,3,20,38,44,60):
                record=bytearray(112)
                struct.pack_into('<HHHHQQQ',record,80,1,logger,0,length,0,c.addressof(data),0)
                r=t.Record.from_buffer(record)
                self.assertEqual(t.network_fields(r),data.raw[:min(44,length)])

    def test_both_ipv6_addresses_required(self):
        for at in (23,39):
            raw=bytearray(sample(100,True))
            raw[at]=2
            self.obs.consume(26,0,20,raw,44,10)
        self.assertEqual(self.obs.faults['non-loopback control'],2)

    def test_corrected_windows_control_formats(self):
        # Replay the observed record lengths with fabricated loopback endpoints.
        for i in (0,19):
            self.obs.counts[i].clear()
            for event,size in ((12,44),(15,44),(11,28),(10,36),(13,28),(42,28),(43,28),
                               (28,68),(31,68),(27,52),(26,60),(29,52),(58,52),(59,52)):
                six=event in (26,27,28,29,31,58,59)
                fields=sample(100,six).ljust(size,b'\0')[:44]
                for _ in range(3):
                    self.obs.consume(event,0,130 if i else 20,fields,size,event-16 if six else event)
        self.assertFalse(self.verdict())
        for i in (0,19):
            self.obs.counts[i].subtract({'tcp6-rx':1})
            self.assertIn(t.LABELS[i],self.verdict())

    def test_equal_totals_cannot_hide_disagreement(self):
        for sent,received in (([10,20],[20,10]),([10,10],[9,11]),([5,0],[0,5]),([8,8,8],[7,8,9])):
            self.assertEqual(sum(sent),sum(received))
            left={i:(n,1) for i,n in enumerate(sent)}
            right={i:(1,n) for i,n in enumerate(received)}
            self.assertFalse(t.paired(left,right,left))

    def test_receipts_and_extra_flows(self):
        self.obs.sides[0][31000][0]+=1
        self.obs.sides[1][31000][1]+=1
        self.assertIn('broker/service',self.verdict())
        self.obs.consume(12,0,70,sample(121))
        self.assertIn('extra connection',self.verdict())

    def test_silent_worker_and_extra_early_response(self):
        self.obs.consume(10,0,55,sample(122))
        self.obs.consume(10,0,55,sample(103))
        self.obs.consume(11,0,55,sample(104))
        self.assertIn(t.LABELS[22],self.verdict())
        self.assertIn('codex-early',self.verdict())
        t.ROW.pack_into(self.mem,32+23*t.ROW.size,0,0,0,0)
        self.assertIn(t.LABELS[23],self.verdict())

    def test_local_bursts(self):
        lab.burst(self.mem,0)
        self.assertGreater(t.row(self.mem,0)[3],t.row(self.mem,0)[2])


if __name__=='__main__':
    unittest.main()
