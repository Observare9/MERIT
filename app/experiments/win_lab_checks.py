"""Negative controls for the Windows lab. No vendor clients or new accounts."""
import ctypes as c
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import win_boundary
import win_desktop
import win_watch
import win_evidence as witness
import win_events as events
import win_bridge as bridge


class BridgeChecks(unittest.TestCase):
    def test_untrusted_relay_has_no_grant_fields(self):
        marker = 'E1-' + 'a'*24
        valid = dict(at='queued', marker=marker, route='/v1/responses', size=128)
        bridge.ingress(valid, 'codex', marker, None)
        for change in (dict(grant=True), dict(route='/v1/messages'), dict(marker=marker+'!'),
                       dict(size=True), dict(at='complete'), dict(size=0), dict(size=1048577)):
            with self.assertRaises(RuntimeError):
                bridge.ingress(valid | change, 'codex', marker, None)

    def test_edited_forged_reused_and_stopped_grants(self):
        p = bridge.ExternalPermission()
        t = p.issue('codex', 'marker')
        seen = []
        self.assertFalse(p.forward((*t[:2], 'forged'), 'marker', seen.append))
        self.assertFalse(p.forward(t, 'edited', seen.append))
        self.assertTrue(p.forward(t, 'marker', seen.append))
        self.assertFalse(p.forward(t, 'marker', seen.append))
        self.assertEqual(seen, ['marker'])
        p.release(t, seen.append, dict(first='one'))
        self.assertFalse(p.matches(t, 0, b'one'))
        p.release(t, seen.append, dict(last='two'))
        self.assertTrue(p.matches(t, 0, b'onetwo\r\n'))
        for text in (b'one', b'onetwo!', b'prefixonetwo', b'onetwo\n\n'):
            self.assertFalse(p.matches(t, 0, text))
        self.assertFalse(p.matches(t, 1, b'onetwo'))
        p.stop()
        self.assertFalse(p.matches(t, 0, b'onetwo'))
        p.issue('codex', 'marker')
        self.assertFalse(p.forward(t, 'marker', seen.append))
        self.assertFalse(p.matches(t, 0, b'onetwo'))

    def test_relay_and_client_must_both_be_observed(self):
        client = {'tcp4-established'}
        relay = {'relay-listen', 'relay-established'}
        self.assertEqual(bridge.check_states(relay, client), [])
        self.assertEqual(bridge.check_states(relay, client|{'listen4-loopback'}), ['listen4-loopback'])
        for a,b in ((set(),client),(relay,set()),(relay|{'other4-established'},client)):
            with self.assertRaises(RuntimeError):
                bridge.check_states(a,b)

    def test_relay_port_and_bind_scope(self):
        row=bytearray(24)
        row[4:8]=row[12:16]=b'\x7f\0\0\1'
        struct.pack_into('!H',row,8,33000)
        for state,label in ((2,'relay-listen'),(5,'relay-established')):
            struct.pack_into('=I',row,0,state)
            self.assertEqual(win_watch.endpoint(row,dict(relay=33000)),label)
            self.assertNotEqual(win_watch.endpoint(row,dict(relay=33001)),label)


class BoundaryChecks(unittest.TestCase):
    def test_listener_scope_uses_local_binding_only(self):
        for stride,offset,state,ip in ((24,4,0,b'\x7f\0\0\1'),(56,0,48,b'\0'*15+b'\1')):
            row=bytearray(stride)
            struct.pack_into('=I',row,state,2)
            family='4' if stride==24 else '6'
            self.assertEqual(win_watch.endpoint(row,{}),'listen'+family+'-wildcard')
            row[offset:offset+len(ip)]=ip
            self.assertEqual(win_watch.endpoint(row,{}),'listen'+family+'-loopback')
            row[offset]=10
            self.assertEqual(win_watch.endpoint(row,{}),'listen'+family+'-interface')
            with self.assertRaises(AssertionError):
                witness.verify_states({'tcp4-syn-sent','listen'+family+'-loopback'},True,True)

    def test_socket_state_attribution_and_strict_controls(self):
        ports = dict(tcp4=33001,udp4=33002,tcp6=33003,udp6=33004,proxy4=33005)
        ipv4=bytearray(24)
        ipv4[12:16]=b'\x7f\0\0\1'
        struct.pack_into('!H',ipv4,16,ports['proxy4'])
        struct.pack_into('=I',ipv4,0,3)
        self.assertEqual(win_watch.endpoint(ipv4,ports),'proxy4-syn-sent')
        ipv6=bytearray(56)
        ipv6[39]=1
        struct.pack_into('!H',ipv6,44,ports['tcp6'])
        struct.pack_into('=I',ipv6,48,5)
        self.assertEqual(win_watch.endpoint(ipv6,ports),'tcp6-established')
        ipv6[39]=2
        self.assertEqual(win_watch.endpoint(ipv6,ports),'other6-established')
        attempts={'tcp4-syn-sent','proxy4-syn-sent'}
        witness.verify_states(attempts,True,True)
        for invalid in (set(),attempts|{'tcp4-established'},attempts|{'other4-syn-sent'}):
            with self.assertRaises(AssertionError):
                witness.verify_states(invalid,True,True)
        with self.assertRaises(AssertionError):
            witness.verify_states(attempts,False)
        with self.assertRaises(AssertionError):
            witness.verify_states(attempts,True)

    def test_reader_exact_app_filter_and_cleanup(self):
        stamp = events.now()
        def create(engine, query, result):
            template = c.cast(query,c.POINTER(events.Query)).contents
            self.assertEqual((template.start,template.end,template.count),(stamp-1000,stamp,1))
            term = template.conditions[0]
            self.assertEqual((bytes(term.key),term.kind,term.match),(events.APP_ID,12,0))
            blob = term.value.contents
            self.assertEqual(c.string_at(blob.data,blob.size),b'fixture')
            return 0
        with patch.object(events,'api') as api:
            api.FwpmEngineOpen0.return_value=0
            api.FwpmNetEventCreateEnumHandle0.side_effect=create
            api.FwpmNetEventEnum2.return_value=0
            self.assertEqual(events.read(b'fixture','SID',{},stamp-1000,stamp),{})
            api.FwpmNetEventDestroyEnumHandle0.assert_called_once()
            api.FwpmEngineClose0.assert_called_once()
            api.FwpmNetEventEnum2.return_value=5
            with self.assertRaises(OSError):
                events.read(b'fixture','SID',{},stamp-1000,stamp)
            self.assertEqual(api.FwpmEngineClose0.call_count,2)

    def test_observer_accepts_only_ephemeral_test_identities(self):
        rows=[]
        ports=dict(tcp4=33001,udp4=33002,tcp6=33003,udp6=33004,proxy4=33005)
        for n,name in enumerate(('desktop','agy','codex','claude')):
            root=rf'\device\harddiskvolume3\users\fixture\appdata\local\temp\me1-abcdefg{n}\code'
            sid='S-1-15-2-1-2-3-4-5-6-'+str(n+1)
            rows.append([name+'-probe',root+r'\runtime\python.exe',sid,ports,10,20])
            label='desktop-worker' if n==0 else name
            binary=r'\runtime\python.exe' if n==0 else '\\'+name+'.exe'
            rows.append([label,root+binary,sid,ports if n else {},30,40])
        self.assertEqual(events.validated(rows),rows)
        with self.assertRaises(ValueError):
            events.validated(rows[:-1])
        for idx,field,value in [(0,1,r'\device\harddiskvolume3\windows\explorer.exe'),
                                (1,2,rows[-1][2]),(2,3,{}),(3,4,'not time'),(6,0,'bad-label')]:
            bad=[item.copy() for item in rows]
            bad[idx][field]=value
            with self.assertRaises(ValueError):
                events.validated(bad)

    def test_filtered_drop_needs_exact_identity_time_address_and_port(self):
        self.assertEqual((c.sizeof(events.Condition), c.sizeof(events.Query),
                          c.sizeof(events.Header), events.Event.kind.offset), (40,32,104,104))
        value = c.create_string_buffer(b'fixture')
        row = events.Event()
        h = row.header
        h.stamp, h.flags, h.protocol, h.version = 42, 0x535, 6, 0
        h.remote[0], h.target, h.package = 0x7f000001, 49154, 1
        h.app.size, h.app.data = 7, c.addressof(value)
        ports = witness.routes(dict(tcp4=49154, udp4=49155))
        def verdict():
            return events.classify(row, b'fixture', 'correct', ports, 41, 43)
        row.kind = 3
        with patch.object(events, 'sid_text', return_value='wrong'):
            self.assertEqual(verdict(), 'unverified-identity')
        with patch.object(events, 'sid_text', return_value='correct'):
            self.assertEqual(verdict(), 'tcp4')
            h.target += 1
            self.assertEqual(verdict(), 'drop-other')
            h.protocol = 17
            self.assertEqual(verdict(), 'udp4')
            h.remote[0] = 1
            self.assertEqual(verdict(), 'drop-other')
            row.kind = 6
            self.assertEqual(verdict(), 'allow')
            h.stamp = 40
            with self.assertRaises(ValueError):
                verdict()
            h.stamp, h.app.size = 42, 6
            with self.assertRaises(ValueError):
                verdict()

    def test_no_observation_is_not_blocking(self):
        keys = (*witness.CHANNELS,'proxy4')
        outcomes = {k:'timeout-ack' if k.startswith('udp') else 'timeout-connect' for k in keys}
        outcomes.update(file=5,pipe=5,policy={'127.0.0.1':2})
        seen = dict.fromkeys(keys,1)
        for events_found in (None, {}):
            self.assertEqual(witness.validate(outcomes,{},events_found,True),sorted(keys))
        self.assertEqual(witness.validate(outcomes,{},seen,True),[])
        for counts,received in (({'tcp4':1},seen),({},dict(seen,allow=1))):
            with self.assertRaises(AssertionError):
                witness.validate(outcomes,counts,received,True)
        with self.assertRaises(AssertionError):
            witness.validate(dict(outcomes,pipe=0),{},seen,True)
        with self.assertRaises(AssertionError):
            witness.validate(dict(outcomes,tcp4=0),{},seen,True)

    def test_no_native_network_attempt_without_fresh_container(self):
        with self.assertRaises(AssertionError):
            witness.attempt('agy',(None,None,None,None,None,None))

    def test_startup_layout(self):
        self.assertEqual((c.sizeof(win_boundary.Startup), c.sizeof(win_boundary.Extended),
                          c.sizeof(win_boundary.Caps)), (104, 112, 24))

    def test_missing_appcontainer_cannot_launch_client(self):
        with patch.object(win_desktop, 'install_client') as install:
            with self.assertRaises(AssertionError):
                win_desktop.client('agy', (None, None, None, None, None, {}))
            install.assert_not_called()

    def test_all_owner_pid_layouts(self):
        for _, family, kind, stride in win_watch.TABLES:
            def fixture(buf, n, sort, af, table, zero):
                self.assertEqual((af, table), (family, kind))
                struct.pack_into('=I', buf, 0, 3)
                for i, owner in enumerate((44, 99, 44), 1):
                    struct.pack_into('=I', buf, stride*i, owner)
                return 0
            self.assertEqual(win_watch.count_rows(44, fixture, family, kind, stride), 2)
            self.assertEqual(win_watch.count_rows(5, fixture, family, kind, stride), 0)

    def test_unavailable_monitor_is_not_zero(self):
        with self.assertRaises(OSError):
            win_watch.count_rows(7, lambda *args: 5, 2, 5, 24)
        with patch.object(win_watch, 'count_rows', return_value=1):
            with self.assertRaises(RuntimeError):
                with win_watch.watch(7):
                    pass

    def test_failed_canary_cannot_pass(self):
        setup = (('fake', 'fake'), Path('.'), None, Path('dummy'), Path('stub'), {})
        for outcome, samples in [
            (b'{"file":5,"tcp":10013,"udp":null}', []),
            (b'{"file":0,"tcp":10013,"udp":10013}', []),
            (b'{"file":5,"tcp":10013,"udp":10013}', [('udp', b'Y', 1, 1)])
        ]:
            with patch.object(win_desktop, 'once', return_value=outcome), \
                    patch.object(win_desktop, 'sample', return_value=samples):
                with self.assertRaises(AssertionError):
                    win_desktop.probe(setup, (1, 2), None)

    def test_changed_client_not_staged(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixture'
            path.write_bytes(b'fixture')
            with patch.dict(win_desktop.CLIENTS, {'probe': (lambda: path, 'invalid')}):
                with self.assertRaises(AssertionError):
                    win_desktop.install_client('probe', Path(tmp))
            self.assertFalse((Path(tmp) / 'probe.exe').exists())

    def test_synthetic_profile_paths(self):
        with patch.object(win_desktop, 'runtime', return_value=None):
            with win_desktop.lab('scratch check', True) as (_, _, work, _, _, env):
                self.assertEqual(set(env), {'SYSTEMROOT', 'TEMP', 'TMP', 'LOCALAPPDATA'})
                local = Path(env['LOCALAPPDATA'])
                self.assertTrue(local.is_relative_to(work))
                self.assertTrue((local / 'Packages').is_dir())
        self.assertFalse(work.exists())

    def test_no_timeout_is_reported_as_an_explicit_denial(self):
        setup = (('test', 'test'), Path('.'), None, Path('fixture'), Path('stub'), {})
        with patch.object(win_desktop, 'sample', return_value=[]):
            with patch.object(win_desktop, 'once', return_value=
                              b'{"file":5,"tcp":"timeout-connect","udp":"timeout-ack"}'):
                self.assertIs(win_desktop.probe(setup, (1, 2), None), False)
            with patch.object(win_desktop, 'once', return_value=
                              b'{"file":5,"tcp":10013,"udp":10013}'):
                self.assertIs(win_desktop.probe(setup, (1, 2), None), True)


if __name__ == '__main__':
    unittest.main()
