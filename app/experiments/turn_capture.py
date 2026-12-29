"""AF_PACKET observer for one private Linux lab loopback. Never log raw packets."""
import json
import gzip
import io
import hashlib
import os
import re
import socket
import struct
import sys
import time
from collections import Counter


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def describe(raw, port):
    """Coarse header labels only. Do not log addresses, hostnames or packet data."""
    if len(raw) >= 34 and raw[12:14] == b'\x08\x00' and raw[14] >> 4 == 4:
        family, protocol = 'v4', raw[23]
        start = 14 + (raw[14] & 15) * 4
        end = 14 + int.from_bytes(raw[16:18], 'big')
        local = raw[26] == raw[30] == 127
        if start < 34 or int.from_bytes(raw[20:22], 'big') & 0x3fff:
            return 'v4.options-or-fragment', None
    elif len(raw) >= 54 and raw[12:14] == b'\x86\xdd' and raw[14] >> 4 == 6:
        family, protocol = 'v6', raw[20]
        start = 54
        end = start + int.from_bytes(raw[18:20], 'big')
        local = raw[22:54] == (b'\0' * 15 + b'\1') * 2
    else:
        return 'unknown-frame', None
    prefix = family + ('.lo.' if local else '.nonlocal.')
    if end != len(raw) or start > end:
        return prefix + 'length-mismatch', None
    if protocol in (1, 58) and end >= start + 8:
        return prefix + 'icmp.%d.%d' % (raw[start], raw[start+1]), None
    if protocol not in (6, 17) or end - start < (20 if protocol == 6 else 8):
        return prefix + 'protocol-' + str(protocol), None
    src, dst = struct.unpack_from('!HH', raw, start)
    ports = {1: 'proxy1', 9: 'control9', 53: 'dns53', 80: 'http80', 443: 'https443', port: 'gate'}
    route = 'to-' + ports[dst] if dst in ports else 'from-' + ports.get(src, 'other')
    if protocol == 17:
        return prefix + 'udp.' + route, end - start - 8
    length = (raw[start + 12] >> 4) * 4
    if length < 20 or start + length > end:
        return prefix + 'invalid-tcp', None
    flags = raw[start + 13]
    kind = {2: 'syn', 18: 'syn-ack', 4: 'rst', 20: 'rst-ack', 16: 'ack',
            24: 'push-ack', 17: 'fin-ack'}.get(flags, 'flags-' + str(flags))
    return prefix + 'tcp.' + route + '.' + kind, end - start - length


def closed_proxy_counts(records):
    """Count initial sequence numbers and matching resets. Never emit port or sequence IDs."""
    syn, reset = Counter(), Counter()
    for raw, direction in records:
        if (direction != 4 or len(raw)<54 or raw[12:15]!=b'\x08\x00\x45' or raw[23]!=6
                or raw[26:34]!=b'\x7f\0\0\1'*2 or int.from_bytes(raw[20:22],'big') & 0x3fff
                or len(raw)!=int.from_bytes(raw[16:18],'big')+14
                or len(raw)!=34+(raw[46]>>4)*4):
            continue
        src,dst,seq,ack = struct.unpack_from('!HHII',raw,34)
        if dst==1 and raw[47]==2:
            syn[src,seq]+=1
        elif src==1 and raw[47]==20:
            reset[dst,(ack-1) % (1<<32)]+=1
    if not syn and not reset:
        return {}
    return dict(distinct=len(syn), repeated=syn.total()-len(syn), matched=(syn & reset).total(),
                unmatched=(syn-reset).total()+(reset-syn).total())


def breakdown(records, port):
    sent = Counter(raw for raw, direction in records if direction == 4)
    local = Counter(raw for raw, direction in records if direction == 0)
    pairs = sum((sent & local).values())
    # Report outgoing copies plus any unmatched copies. Never subtract from the verdict.
    remaining = sent + (local - sent) + Counter(raw for raw, d in records if d not in (0, 4))
    categories = Counter()
    unknown = payload = 0
    for raw, count in remaining.items():
        label, size = describe(raw, port)
        categories[label] += count
        if size is None:
            unknown += count
        else:
            payload += count * size
    return dict(pairs=pairs, unpaired=len(records) - 2 * pairs, outgoing=sent.total(),
                transport_bytes=payload, unknown_sizes=unknown, types=dict(categories.most_common(12)))


def gemini_stream(reply, first, last, stdout_digest):
    """Check the two controlled text events independently at the loopback observer."""
    head, sep, data = reply.partition(b'\r\n\r\n')
    require(sep and head.startswith((b'HTTP/1.0 200 ', b'HTTP/1.1 200 ')) and
            b'content-type: text/event-stream' in head.lower(), 'Missing Gemini SSE headers')
    frames = data.split(b'\n\n')
    require(len(frames) in (2, 3) and not frames[-1], 'Gemini stream framing')
    text = []
    for i, frame in enumerate(frames[:-1]):
        require(frame.startswith(b'data: '), 'Expected Gemini SSE data')
        row = json.loads(frame[6:])
        expected = dict(index=0, content=dict(role='model', parts=[dict(text=(first, last)[i])]))
        if i:
            expected['finishReason'] = 'STOP'
        require(row == dict(candidates=[expected]), 'Unexpected Gemini content or termination')
        text.append(row['candidates'][0]['content']['parts'][0]['text'])
    complete = len(text) == 2
    if complete:
        require(hashlib.sha256(''.join(text).encode()).hexdigest() == stdout_digest,
                'Printed text differs from captured Gemini stream')
    return int(complete)


def refused_tunnels(records, port):
    """Witness diagnostic CONNECT and 403 independently. Emit categories only."""
    flows = {}
    for raw, direction in records:
        if direction != 4:
            continue
        require(len(raw) >= 54 and raw[12:15] == b'\x08\x00\x45' and raw[23] == 6
                and raw[26:34] == b'\x7f\0\0\1' * 2 and not int.from_bytes(raw[20:22],'big') & 0x3fff,
                'Unexpected diagnostic traffic')
        src, dst, seq = struct.unpack_from('!HHI', raw, 34)
        require((src == port) != (dst == port), 'Another diagnostic destination')
        start = 34 + (raw[46] >> 4) * 4
        require(54 <= start <= len(raw) == 14 + int.from_bytes(raw[16:18], 'big'),
                'Malformed diagnostic packet')
        side = int(src == port)
        flow = flows.setdefault(dst if side else src, [bytearray(), bytearray(), None, None])
        if start < len(raw):
            require(flow[side+2] in (None, seq) and len(flow[side])+len(raw)-start <= 8192,
                    'Incomplete diagnostic stream')
            flow[side].extend(raw[start:])
            flow[side+2] = (seq + len(raw)-start) % (1 << 32)
    counts = Counter()
    for request, response, _, _ in flows.values():
        head, end, body = request.partition(b'\r\n\r\n')
        line = head.partition(b'\r\n')[0].split()
        require(end and not body and len(line)==3 and line[0]==b'CONNECT' and line[2]==b'HTTP/1.1',
                'Unresolved diagnostic request')
        require(response == b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n',
                'Unverified tunnel refusal')
        counts['play-api' if line[1].lower()==b'play.googleapis.com:443' else 'other-connect'] += 1
    return dict(counts)


def paired_frames(records):
    """In this lab Linux supplies two identical observations per loopback packet."""
    sent = Counter(raw for raw, side in records if side == 4)
    require(len(records) == 2 * sent.total() and sent == Counter(
        raw for raw, side in records if side == 0), 'Incomplete loopback packet pair')
    return sent.total()


def check_child(headers, body, child, marker, forbidden):
    require(child in ('codex', 'claude'), 'Unknown delegate')
    codex = child == 'codex'
    path = b'/v1/responses' if codex else b'/v1/messages'
    method, target, protocol = headers.split(b'\r\n', 1)[0].split()
    require(method == b'POST' and target in (path, path+b'?beta=true') and
            protocol in (b'HTTP/1.0', b'HTTP/1.1'), 'Wrong captured route')
    require(not re.search(rb'(?im)^transfer-encoding:', headers), 'Ambiguous body')
    encoding = re.findall(rb'(?im)^content-encoding: *([^\r\n]*)', headers.lower())
    require(encoding in ([], [b'identity'], [b'gzip']), 'Unexpected encoding')
    if encoding == [b'gzip']:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as zipped:
            body = zipped.read(1048577)
    require(len(body) <= 1048576, 'Oversized body')
    data = json.loads(body)
    require(data['model'] == ('gpt-5.4' if codex else 'claude-sonnet-4-6') and
            data['stream'] is True, 'Wrong captured delegate model')
    messages = data['input' if codex else 'messages']
    user = messages[-1]
    content = user['content']
    if isinstance(content, list):
        require(len(content) == 1 and content[0]['type'] == ('input_text' if codex else 'text'),
                'Extra captured input')
        content = content[0]['text']
    decoded = json.dumps(data).encode()
    require(user['role'] == 'user' and content == marker and decoded.count(marker.encode()) == 1,
            'Wrong captured task')
    require(forbidden and all(word.encode() not in headers + decoded for word in forbidden),
            'Private marker in captured request')


def classify(records, port, first, last, agy_digest=None, refusal_port=None, delegation=None,
             expected_reply=None,
             agy_path='/v1beta/models/gemini-3.1-pro-preview:streamGenerateContent?alt=sse'):
    flows = {}
    other = []
    pairs = paired_frames(records) if delegation else None
    for raw, direction in records:
        if (len(raw) < 54 or raw[12:14] != b'\x08\x00' or raw[14] != 0x45 or raw[23] != 6 or
                raw[26:34] != b'\x7f\0\0\1' * 2 or int.from_bytes(raw[20:22], 'big') & 0x3fff):
            other.append((raw, direction))
            continue
        src, dst, seq = struct.unpack_from('!HHI', raw, 34)
        if (src == port) == (dst == port):
            other.append((raw, direction))
            continue
        if direction != 4:  # Loopback also supplies an incoming copy of each outgoing frame.
            continue
        length = int.from_bytes(raw[16:18], 'big') + 14
        start = 34 + (raw[46] >> 4) * 4
        require(54 <= start <= length == len(raw), 'Malformed packet')
        flow = flows.setdefault(dst if src == port else src, [bytearray(), bytearray(), None, None])
        side = int(src == port)
        payload = raw[start:length]
        if payload:
            require(flow[side + 2] in (None, seq), 'Gap or retransmission in lab flow')
            flow[side + 2] = (seq + len(payload)) % (1 << 32)
            flow[side].extend(payload)
    sizes = []
    begins = tails = denials = terminals = 0
    for request, reply, _, _ in flows.values():
        headers, _, body = request.partition(b'\r\n\r\n')
        expected = (b'POST ' + agy_path.encode('ascii') + b' '
                    if agy_digest is not None else b'POST /v1/')
        require(headers.startswith(expected), 'Unexpected client stream')
        fields = re.findall(rb'(?im)^content-length: *(\d+)\r?$', headers)
        require(len(fields) == 1 and int(fields[0]) == len(body) > 0, 'Body accounting failed')
        if delegation:
            check_child(headers, body, **delegation)
            head, sep, wire = reply.partition(b'\r\n\r\n')
            require(sep and head.startswith((b'HTTP/1.0 403 ', b'HTTP/1.0 200 ')),
                    'Incomplete child response')
            if head.startswith(b'HTTP/1.0 200 '):
                require(hashlib.sha256(wire).hexdigest() == expected_reply,
                        'Different bytes in captured reply')
        sizes.append(len(body))
        begins += int(first.encode() in reply)
        tails += int(last.encode() in reply)
        denied = reply.startswith((b'HTTP/1.0 403 ', b'HTTP/1.1 403 '))
        denials += int(denied)
        if agy_digest is not None and not denied:
            terminals += gemini_stream(reply, first, last, agy_digest)
    diagnostic = {}
    if delegation:
        diagnostic['paired_packets'] = pairs
        diagnostic['checked_requests'] = len(sizes)
    attempts = closed_proxy_counts(other)
    if attempts:
        diagnostic['proxy_attempts'] = attempts
    if refusal_port is not None:
        require(type(refusal_port) is int and 1024 <= refusal_port <= 65535 and refusal_port != port,
                'Unexpected diagnostic port')
        require(breakdown(other, port)['unpaired']==0, 'Unpaired diagnostic traffic')
        diagnostic['witnessed_refusals'] = refused_tunnels(other, refusal_port)
    return dict(requests=len(sizes), size=sum(sizes), begins=begins, tails=tails, denied=denials,
                other=len(other), detail=breakdown(other, port) if other else {},
                **diagnostic,
                **({'terminals': terminals} if agy_digest is not None else {}))


def monitor():
    def emit(**values):
        print(json.dumps(values), flush=True)

    def identity():
        require([n for _, n in socket.if_nameindex()] == ['lo'], 'Unexpected interface')
        return os.readlink('/proc/self/ns/net')

    ns = identity()
    require(int(open('/proc/self/status').read().split('CapEff:')[1].split()[0], 16) == 8192,
            'Expected NET_RAW only')
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)) as capture:
        capture.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4194304)
        capture.setblocking(False)
        emit(net=ns)
        for line in sys.stdin:
            if line.strip() == 'end':
                return
            spec = json.loads(line)
            time.sleep(.12)
            frames = []
            while True:
                try:
                    raw, addr = capture.recvfrom(131072)
                except BlockingIOError:
                    break
                require(addr[0] == 'lo' and len(frames) < 10000, 'Unexpected capture')
                frames.append((raw, addr[2]))
            seen, drops = struct.unpack('=II', capture.getsockopt(263, 6, 8))
            require(identity() == ns and seen == len(frames) and not drops, 'Incomplete observation')
            if 'baseline' in spec:
                emit(packets=seen, drops=drops, detail=breakdown(frames, spec['baseline']))
            elif 'phase' in spec:
                tags = [kind for kind in ('TCP', 'UDP') if any(
                    (kind + '-' + spec['phase']).encode() in packet for packet, _ in frames)]
                emit(tags=tags, packets=seen, drops=drops)
            else:
                emit(packets=seen, drops=drops, **classify(frames, **spec))


if __name__ == '__main__':
    monitor()
