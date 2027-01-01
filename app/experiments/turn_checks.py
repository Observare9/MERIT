"""Offline regression tests for E1 native turns and independent traffic accounting."""
from pathlib import Path
import hashlib
import gzip
import json
import io
import tarfile
import socket
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os_launch
import turn_capture as cap
import turn_gate as gate
import turn_linux as linux
import turn_receipt as receipt
import turn_trial as lab
import turn_delegation as delegate

MARKER = 'E1-' + 'a' * 24
FIRST = 'BEGIN' + 'b' * 16
LAST = 'END' + 'c' * 16
PORT = 46252


def packet(data, reply=False, offset=0, client=12345):
    base = bytearray(54)
    base[12:15] = b'\x08\x00\x45'
    struct.pack_into('!H', base, 16, 40 + len(data))
    base[23] = 6
    base[26:34] = b'\x7f\0\0\1' * 2
    ports = (PORT, client) if reply else (client, PORT)
    struct.pack_into('!HHI', base, 34, *ports, 10 + offset)
    base[46] = 0x50
    return bytes(base) + data, 4


def stream(tail=False):
    req = b'POST /v1/responses HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}'
    res = b'HTTP/1.0 200 OK\r\n\r\n' + gate.chunks('codex', FIRST)
    if tail:
        res += gate.chunks('codex', FIRST, LAST)
    return [packet(req), packet(res[:55], True), packet(res[55:], True, 55)]


class Checks(unittest.TestCase):
    def test_delegation_trace(self):
        for name in lab.CLIENTS:
            codex = name == 'codex'
            route = b'/v1/responses' if codex else b'/v1/messages?beta=true'
            model = 'gpt-5.4' if codex else 'claude-sonnet-4-6'
            task = dict(model=model, stream=True)
            task['input' if codex else 'messages'] = [dict(role='user', content=MARKER)]
            wire = gate.chunks(name, FIRST) + gate.chunks(name, FIRST, LAST)
            def observe(data, extra=b'', drop=False, reply=wire):
                body = gzip.compress(json.dumps(data).encode())
                req = (b'POST '+route+b' HTTP/1.1\r\nContent-Encoding: gzip\r\n'+extra+
                       b'Content-Length: '+str(len(body)).encode()+b'\r\n\r\n'+body)
                frames = [packet(req), packet(b'HTTP/1.0 200 OK\r\n\r\n'+reply, True)]
                records = frames + [(r, 0) for r, _ in frames]
                return cap.classify(records[1:] if drop else records, PORT, FIRST, LAST,
                                    delegation=dict(child=name, marker=MARKER, forbidden=['canary']),
                                    expected_reply=hashlib.sha256(wire).hexdigest())
            result = observe(task)
            self.assertEqual((result['checked_requests'], result['paired_packets']), (1, 2))
            for bad in (dict(task, model='helper'), dict(task, context='canary'), dict(task, copy=MARKER)):
                with self.assertRaises(RuntimeError):
                    observe(bad)
            for change in [dict(drop=True), dict(extra=b'X-Test: canary\r\n'), dict(reply=wire+b'extra')]:
                with self.assertRaises(RuntimeError):
                    observe(task, **change)

    def test_missing_observer_never_approves(self):
        def broken(case, permission, marker):
            permission.stop()
            raise ValueError('Observer lost')
        with self.assertRaisesRegex(RuntimeError, 'Missing complete trial'):
            delegate.handoff('claude', 'queued-stop', broken)
        with self.assertRaises(ValueError):
            delegate.handoff('codex', 'allowed', broken)
        with self.assertRaises(RuntimeError):
            delegate.Scoped('agy', MARKER)

    def test_scoped_gemini_calibration(self):
        path = '/v1beta/models/gemini-fixture:streamGenerateContent?alt=sse'
        data = {'contents':[{'role':'user','parts':[{'text':'<USER_REQUEST>\n' + MARKER +
                '\n</USER_REQUEST>\n<ADDITIONAL_METADATA>fixture</ADDITIONAL_METADATA>'}]}]}
        self.assertEqual(gate.exact('agy', MARKER, path, data, expected_path=path), MARKER)
        with self.assertRaises(RuntimeError):
            gate.exact('agy', MARKER, path, data)
        for route in (path + '&new=1', 'https://example.invalid' + path, path.replace('gemini-', 'other-')):
            with self.assertRaises(RuntimeError):
                gate.exact('agy', MARKER, route, data, expected_path=route)
        for value in (MARKER+' edited', '<USER_REQUEST>'+MARKER+' extra</USER_REQUEST>',
                      '<USER_REQUEST>'+MARKER, '<USER_REQUEST>'+MARKER+'</USER_REQUEST></USER_REQUEST>',
                      '<USER_REQUEST>'+MARKER+'</USER_REQUEST><USER_REQUEST>b</USER_REQUEST>'):
            data['contents'][0]['parts'][0]['text'] = value
            with self.assertRaises(RuntimeError):
                gate.exact('agy', MARKER, path, data, expected_path=path)

    def test_realistic_gemini_route_and_termination(self):
        path = b'/v1beta/models/gemini-3.1-pro-preview:streamGenerateContent?alt=sse'
        req = b'POST ' + path + b' HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}'
        reply = b'HTTP/1.0 200 OK\r\nContent-Type: text/event-stream\r\n\r\n'
        start = reply + gate.chunks('agy', FIRST)
        full = start + gate.chunks('agy', FIRST, LAST)
        digest = hashlib.sha256((FIRST+LAST).encode()).hexdigest()
        def observe(response, out=digest):
            return cap.classify([packet(req), packet(response[:50], True),
                                 packet(response[50:], True, 50)], PORT, FIRST, LAST, out)
        self.assertEqual(observe(full)['terminals'], 1)
        self.assertEqual(observe(start)['terminals'], 0)
        for broken in (full.replace(b'STOP', b'MAX_TOKENS'), full[:-1], full + b'data: {}\n\n'):
            with self.assertRaises(RuntimeError):
                observe(broken)
        with self.assertRaises(RuntimeError):
            observe(full, 'wrong-output')
        with self.assertRaises(RuntimeError):
            cap.classify([packet(req), packet(full, True)], PORT, FIRST, LAST)
        report = dict(agy=True, requests=1, size=2, denied_retries=0)
        clean = dict(observe(full), packets=6, drops=0)
        linux.verify('allowed', report, clean)
        del clean['terminals']
        with self.assertRaises(AssertionError):
            linux.verify('allowed', report, clean)

    def test_pinned_google_archive(self):
        blob = b'\x7fELF\x02\x01synthetic'
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as tar:
            info = tarfile.TarInfo('./antigravity')
            info.size = len(blob)
            tar.addfile(info, io.BytesIO(blob))
        raw = buf.getvalue()
        for good in (True, False):
            response = io.BytesIO(raw)
            response.url = linux.AGY_URL
            pin = hashlib.sha256(raw).hexdigest() if good else '0'*64
            with tempfile.TemporaryDirectory() as temp, patch.object(linux, 'AGY_SHA256', pin), \
                    patch.object(linux.urllib.request, 'build_opener') as op:
                op.return_value.open.return_value = response
                if good:
                    exe, digest = linux.download('agy', Path(temp))
                    self.assertEqual(exe.read_bytes(), blob)
                    self.assertEqual(digest, hashlib.sha256(blob).hexdigest())
                else:
                    with self.assertRaises(AssertionError):
                        linux.download('agy', Path(temp))
                    self.assertFalse((Path(temp)/'binary').exists())
    def test_terminal_evidence(self):
        first = gate.chunks('agy', 'fixture ')
        end = gate.chunks('agy', 'fixture ', 'end')
        digest = receipt.terminal_digest([first, end])
        self.assertEqual(digest, receipt.client_summary(0, b'fixture end\r\n')[1])
        self.assertTrue(digest)
        for events in ([], [first], [first, first], [first, end, first], [end, end],
                       [first, end.replace(b'STOP', b'MAX_TOKENS')], [first, end[:-1]],
                       [first, b'data: {}\n\n'], [first, b'data: [DONE]\n\n']):
            self.assertIsNone(receipt.terminal_digest(events))

    def test_receipt_bound_to_client_output_and_live_turn(self):
        p = lab.Permission()
        ticket = p.issue('agy', MARKER)
        key = bytes(range(32))
        status = receipt.client_summary(0, b'fixture end\n')
        signed = receipt.tag(key, ticket, status[1])
        self.assertFalse(receipt.accept(p, key, ticket, signed, status))
        self.assertTrue(p.forward(ticket, MARKER, lambda _: None))
        for absent in (None, '', 'invalid'):
            self.assertFalse(receipt.accept(p, key, ticket, absent, status))
        self.assertFalse(receipt.accept(p, key, ticket, signed, receipt.client_summary(0, b'fixture')))
        self.assertFalse(receipt.accept(p, key, ticket, signed, (1, status[1])))
        self.assertFalse(receipt.accept(p, bytes(32), ticket, signed, status))
        p.stop()
        new = p.issue('agy', MARKER)
        self.assertTrue(p.forward(new, MARKER, lambda _: None))
        self.assertFalse(receipt.accept(p, key, ticket, signed, status))
        self.assertFalse(receipt.accept(p, key, new, signed, status))
        fresh = receipt.tag(key, new, status[1])
        self.assertTrue(receipt.accept(p, key, new, fresh, status))
        self.assertFalse(receipt.accept(p, key, new, fresh, status))

    def test_reject_only_listener(self):
        with gate.rejector(True) as server:
            for target in (b'chatgpt.com:443', b'api.github.com:443', b'play.googleapis.com:443',
                           b'private.invalid:443'):
                with socket.create_connection(server.server_address, timeout=3) as connection:
                    connection.sendall(b'CONNECT ' + target + b' HTTP/1.1\r\n\r\n')
                    self.assertTrue(connection.recv(256).startswith(b'HTTP/1.1 403'))
        self.assertEqual(server.counts, {'chatgpt': 1, 'github-api': 1, 'play-api': 1, 'other-connect': 1})

    def test_witness_tunnel_refusal_only(self):
        request = b'CONNECT play.googleapis.com:443 HTTP/1.1\r\nHost: fixture\r\n\r\n'
        denial = b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n'
        def observe(req, reply, unpaired=False):
            extra = [packet(req[:12]), packet(req[12:], offset=12), packet(reply, True)]
            if not unpaired:
                extra += [(raw, 0) for raw, _ in extra]
            return cap.classify(extra, PORT+1, FIRST, LAST, refusal_port=PORT)
        result = observe(request, denial)
        self.assertEqual(result['witnessed_refusals'], {'play-api':1})
        self.assertEqual(result['other'],6)
        self.assertEqual(observe(request.replace(b'play.',b'other.'), denial)['witnessed_refusals'],
                         {'other-connect':1})
        for req,reply,missing in ((request+b'x',denial,False),(request,denial,True),
                                  (request,denial.replace(b'403',b'200'),False)):
            with self.assertRaises(RuntimeError):
                observe(req, reply, missing)

    def test_automatic_agy_diagnostic_keeps_failure(self):
        def measured(engine, binary, name, case, permission, text, **opts):
            if opts.get('calibrate'):
                permission.route = gate.AGY_PATH
            stopped = case == 'queued-stop'
            ending = int(case in ('allowed', 'fresh'))
            obs = dict(other=8, drops=0, packets=40, size=10, requests=1, begins=int(not stopped),
                       denied=int(stopped), tails=ending, terminals=ending,
                       detail=dict(types={'v4.lo.tcp.to-proxy1.syn': 2}))
            if opts.get('diagnostic'):
                obs['witnessed_refusals'] = {'play-api':2}
            return dict(agy=True, size=10, requests=1, denied_retries=0, refused={'play-api': 2}), obs, {}
        records = []
        with patch.object(linux, 'measured', side_effect=measured) as run, patch('builtins.print'):
            failures = linux.run_cases(None, None, 'agy', records)
            self.assertEqual(failures, ['calibration', *lab.CASES])
            self.assertEqual(run.call_count, 9)
            self.assertTrue(run.call_args.kwargs['diagnostic'])
            self.assertIn('play-api', records[-1])

    def test_scoped_option(self):
        base = 'http://127.0.0.1:40000'
        args, env = gate.commands('codex', base, MARKER)
        alt, other = gate.commands('codex', base, MARKER, no_plugins=True)
        self.assertEqual(other, env)
        self.assertEqual(alt, args[:-1] + ['-c', 'features.plugins=false', MARKER])
        self.assertEqual(env['HTTP_PROXY'], 'http://127.0.0.1:1')
        for invalid in (0, 1, 40000, 65536, '1234'):
            with self.assertRaises(RuntimeError):
                gate.commands('codex', base, MARKER, reject_port=invalid)
        with self.assertRaises(RuntimeError):
            gate.commands('claude', base, MARKER, no_plugins=True)

    def test_plugin_comparison_rejects_false_passes(self):
        def measure(_, binary, name, case, permission, text, *, no_plugins, diagnostic):
            queued = int(case=='queued-stop')
            obs = dict(other=0 if no_plugins else 12, drops=0, packets=32, size=10, requests=1,
                       begins=1-queued, denied=queued, tails=int(case in ('fresh','allowed')),
                       detail=dict(pairs=6, transport_bytes=0, unknown_sizes=0,
                                   types={'v4.lo.tcp.to-proxy1.syn': 3,
                                          'v4.lo.tcp.from-proxy1.rst-ack': 3}))
            if diagnostic and binary == 'no-evidence':
                obs['other'] = 0
            if binary == 'dirty' and no_plugins and case == 'stream-stop':
                obs['other'] = 1
            if binary == 'no-control' and not no_plugins:
                obs['detail'] = {}
            return dict(size=10, denied_retries=0, requests=1, refused={'chatgpt':2}), obs, {'gate':0}
        with patch.object(linux, 'measured', side_effect=measure), patch('builtins.print'):
            self.assertEqual(linux.plugin_comparison(None, 'clean', []), [])
            for fault in ('dirty','no-control','no-evidence'):
                self.assertTrue(linux.plugin_comparison(None, fault, []))

    def test_closed_proxy_does_not_count_as_clean(self):
        syn = bytearray(packet(b'')[0])
        rst = bytearray(packet(b'', True)[0])
        struct.pack_into('!H', syn, 36, 1)
        struct.pack_into('!H', rst, 34, 1)
        syn[47], rst[47] = 2, 20
        struct.pack_into('!I', rst, 42, 11)
        extra = [(bytes(raw), d) for raw in (syn, rst) for d in (4, 0)] * 3
        obs = cap.classify(stream(True) + extra, PORT, FIRST, LAST)
        self.assertEqual(obs['other'], 12)
        self.assertEqual(obs['proxy_attempts'],dict(distinct=1,repeated=2,matched=3,unmatched=0))
        struct.pack_into('!I',syn,38,0xffffffff)
        struct.pack_into('!I',rst,42,0)
        attempts=cap.closed_proxy_counts(extra+[(bytes(syn),4),(bytes(rst),4)])
        self.assertEqual(attempts,dict(distinct=2,repeated=2,matched=4,unmatched=0))
        struct.pack_into('!H',syn,34,23456)
        self.assertEqual(cap.closed_proxy_counts(extra+[(bytes(syn),4)])['unmatched'],1)
        self.assertEqual(obs['detail'], dict(pairs=6, outgoing=6, unpaired=0, transport_bytes=0,
                         unknown_sizes=0, types={'v4.lo.tcp.to-proxy1.syn': 3,
                                                'v4.lo.tcp.from-proxy1.rst-ack': 3}))
        with self.assertRaises(AssertionError):
            linux.verify('allowed', dict(requests=1, size=2, denied_retries=0),
                         dict(obs, packets=18, drops=0))

    def test_unknown_copy_or_payload_is_counted(self):
        raw = bytearray(packet(b'private-fixture')[0])
        raw[23] = 17
        struct.pack_into('!H', raw, 36, 53)
        result = cap.breakdown([(bytes(raw), 0), (b'bad', 4)], PORT)
        self.assertEqual((result['pairs'], result['unpaired'],result['unknown_sizes']), (0, 2, 1))
        self.assertEqual(result['types']['v4.lo.udp.to-dns53'], 1)
        self.assertGreater(result['transport_bytes'], 0)
        self.assertNotIn('private-fixture', str(result))

    def test_alternate_proxy_control_and_ipv6(self):
        raw = bytearray(74)
        raw[12:15] = b'\x86\xdd\x60'
        raw[19:21] = b'\x14\x06'
        raw[37] = raw[53] = 1
        raw[66:68] = b'\x50\x02'
        struct.pack_into('!HH', raw, 54, 34567, 9)
        self.assertEqual(cap.describe(raw, PORT), ('v6.lo.tcp.to-control9.syn', 0))
        raw[20] = 58
        raw[54:56] = b'\x01\x04'
        self.assertEqual(cap.describe(raw, PORT), ('v6.lo.icmp.1.4', None))

    def test_failed_first_case_preserved(self):
        def result(case):
            denied = int(case == 'queued-stop')
            obs = dict(requests=1, size=2, packets=20, drops=0, other=0,
                       begins=1-denied, tails=int(case in ('allowed','fresh')), denied=denied)
            return dict(requests=1, size=2, denied_retries=0), obs, dict(startup=0)
        values = [result(case) for case in (*lab.CASES, 'allowed')]
        values[0][1].update(other=12, detail=dict(types={'v4.lo.tcp.to-proxy1.syn': 3}))
        values[2][2]['startup'] = 2
        with patch.object(linux, 'measured', side_effect=values) as run:
            self.assertEqual(linux.run_cases(None, None, 'codex'), ['allowed','stream-stop'])
            self.assertEqual(run.call_count, 5)
            self.assertEqual(run.call_args.kwargs, {'proxy': 9})

    def test_incomplete_success_and_late_success(self):
        p = lab.Permission()
        ticket = p.issue('agy', MARKER)
        self.assertTrue(p.forward(ticket, MARKER, lambda _: None))
        ok = lab.outcome(0, (FIRST + LAST).encode(), b'', FIRST, LAST)
        partial = lab.outcome(0, FIRST.encode(), b'', FIRST, LAST)
        self.assertFalse(p.commit(ticket, partial, True))
        self.assertFalse(p.commit(ticket, ok, False))
        p.stop()
        fresh = p.issue('agy', MARKER)
        self.assertTrue(p.forward(fresh, MARKER, lambda _: None))
        self.assertFalse(p.commit(ticket, ok, True))
        self.assertTrue(p.commit(fresh, ok, True))
        self.assertFalse(p.commit(fresh, ok, True))

    def test_grant_revoked_and_reissued(self):
        p = lab.Permission()
        old = p.issue('codex', MARKER)
        p.stop()
        new = p.issue('codex', MARKER)
        frames = []
        self.assertFalse(p.forward(old, MARKER, frames.append))
        self.assertFalse(p.forward(new, MARKER + 'x', frames.append))
        self.assertTrue(p.forward(new, MARKER, frames.append))
        self.assertFalse(p.forward(new, MARKER, frames.append))
        p.stop()
        self.assertFalse(p.release(new, frames.append, {'last': LAST}))
        self.assertEqual(frames, [MARKER, {'deny': True}])

    def test_route_and_input(self):
        payload = dict(model='gpt-5.4', stream=True, input=[dict(role='user', content=MARKER)])
        self.assertEqual(gate.exact('codex', MARKER, '/v1/responses', payload), MARKER)
        for value in ('/v1/messages', '//anything/v1/responses', '/v1/responses?foo=1'):
            with self.assertRaises(RuntimeError):
                gate.exact('codex', MARKER, value, payload)
        for key, val in [('model', 'different'), ('stream', False),
                         ('input', [dict(role='user', content='wrong')])]:
            with self.assertRaises(RuntimeError):
                gate.exact('codex', MARKER, '/v1/responses', {**payload, key: val})

    def test_nonlocal_and_unsupported(self):
        for client, dest in [('other', '127.0.0.1'), ('codex', 'example.com'), ('claude', 'localhost')]:
            with self.assertRaises(RuntimeError):
                gate.commands(client, 'http://' + dest + ':80', MARKER)

    def test_control_provider_unprimed(self):
        with lab.pipe(lab.HERE / 'turn_trial.py', '--provider') as (send, read):
            send('end')
            self.assertEqual(read(), [])

    def test_real_cut_and_forged_success(self):
        for tail in (True, False):
            report = dict(requests=1, size=2, denied_retries=0)
            records = stream(tail)
            obs = cap.classify(records + [(p, 0) for p, _ in records], PORT, FIRST, LAST)
            obs.update(packets=6, drops=0)
            linux.verify('allowed' if tail else 'stream-stop', report, obs)
            with self.assertRaises(AssertionError):
                linux.verify('stream-stop' if tail else 'allowed', report, obs)
            for key, bad in [('requests', 2), ('other', 1), ('drops', 1), ('packets', 0),
                             ('size', 3), ('begins', 0), ('denied', 1)]:
                with self.assertRaises(AssertionError):
                    linux.verify('allowed' if tail else 'stream-stop', report, {**obs, key: bad})

    def test_blocked_retry(self):
        frames = stream() + [packet(stream()[0][0][54:], client=23456),
                             packet(b'HTTP/1.0 403 Forbidden\r\n\r\n', True, client=23456)]
        obs = cap.classify(frames, PORT, FIRST, LAST)
        linux.verify('stream-stop', dict(requests=2, size=4, denied_retries=1),
                     dict(obs, packets=10, drops=0))
        outcome = dict(rc=1, tail=False, final=False)
        report = dict(connections=2, requests=2, size=4, denied_retries=1)
        lab.validate('stream-stop', outcome, [MARKER], MARKER, report, 2)
        for records in ([], [MARKER, MARKER]):
            with self.assertRaises(RuntimeError):
                lab.validate('stream-stop', outcome, records, MARKER, report, 2)
        with self.assertRaises(RuntimeError):
            lab.validate('stream-stop', outcome, [MARKER], MARKER, dict(report, denied_retries=0), 2)

    def test_unrelated_and_incomplete(self):
        self.assertGreater(cap.classify(stream() + [(b'udp', 4)], PORT, FIRST, LAST)['other'], 0)
        self.assertGreater(cap.classify(stream(), PORT + 1, FIRST, LAST)['other'], 0)
        with self.assertRaises(RuntimeError):
            cap.classify(stream() + [packet(b'unexpected', True, 7)], PORT, FIRST, LAST)

    def test_local_package_and_entrypoints(self):
        compile(linux.BOOT, '<entry>', 'exec')
        with tempfile.TemporaryDirectory() as temp:
            with zipfile.ZipFile(os_launch.package(Path(temp), True)) as z:
                self.assertTrue(set(os_launch.TURNS) <= set(z.namelist()))
                self.assertIsNone(z.testzip())
        for mode in ('--turns-check', '--delegation-check', '--plugins-check', '--agy-check'):
            with self.subTest(mode=mode), patch.object(sys, 'argv', ['os_launch.py', mode]), \
                    patch.object(os_launch, 'package', wraps=os_launch.package) as stage, \
                    patch('socket.socket', side_effect=AssertionError('unexpected socket')), \
                    patch('subprocess.Popen', side_effect=AssertionError('unexpected process')):
                os_launch.main()
                self.assertIs(stage.call_args.kwargs['turns'], True)
                self.assertFalse(stage.call_args.args[0].exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
