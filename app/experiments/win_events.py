"""Read only existing Windows Filtering Platform events for an exact staged exe.
No audit changes, subscriptions, firewall changes or unfiltered queries.
"""
from collections import Counter
from contextlib import ExitStack
import ctypes as c
import json
from pathlib import Path
import re
import sys
import time
import uuid

U = c.c_uint32
P = c.c_void_p
ref = c.byref
api = c.WinDLL('fwpuclnt.dll', winmode=0x800)
APP_ID = uuid.UUID('d78e1e87-8644-4ea5-9437-d809ecefc971').bytes_le
BRIEF = Path(__file__).resolve().parents[1]/'private'/'windows-e1-pending.json'


def sid_text(sid):
    text = P()
    security = c.WinDLL('advapi32.dll', winmode=0x800)
    if not security.ConvertSidToStringSidW(sid, ref(text)):
        raise ValueError('Invalid package identity')
    try:
        return c.wstring_at(text)
    finally:
        c.WinDLL('kernel32.dll', winmode=0x800).LocalFree(text)


class Blob(c.Structure):
    _fields_ = [('size', U), ('data', P)]


class Condition(c.Structure):
    _fields_ = [('key', c.c_ubyte * 16), ('match', U), ('padding', U),
                ('kind', U), ('value', c.POINTER(Blob))]


class Query(c.Structure):
    _fields_ = [('start', c.c_uint64), ('end', c.c_uint64),
                ('count', U), ('conditions', c.POINTER(Condition))]


class Header(c.Structure):
    _fields_ = [('stamp', c.c_uint64), ('flags', U), ('version', U), ('protocol', c.c_ubyte),
                ('local', U*4), ('remote', U*4), ('source', c.c_uint16), ('target', c.c_uint16),
                ('scope', U), ('app', Blob), ('user', P), ('family', U), ('package', P)]


class Event(c.Structure):
    _fields_ = [('header', Header), ('kind', U), ('details', P)]


def now():
    return time.time_ns() // 100 + 116444736000000000


def check(code):
    if code:
        raise OSError('WFP error ' + hex(code & 0xffffffff))


def classify(event, app, sid, ports, start, end):
    h = event.header
    if not start <= h.stamp <= end or not h.flags & 0x20 or not h.app.data or (
            h.app.size != len(app) or c.string_at(h.app.data, h.app.size) != app):
        raise ValueError('Unmatched WFP event')
    if not h.flags & 0x400 or not h.package or sid_text(P(h.package)) != sid:
        return 'unverified-identity'
    # An allow is evidence requiring review even when the target wasn't one of our listeners.
    if event.kind in (6, 8):
        return 'allow'
    if event.kind not in (3, 7):
        return 'other'
    if h.flags & 0x115 != 0x115:
        return 'drop-incomplete'
    proto = {6:'tcp', 17:'udp'}.get(h.protocol)
    if h.version == 0 and h.remote[0] == 0x7f000001:
        family = '4'
    elif h.version == 1 and bytes(h.remote) == b'\0'*15+b'\1':
        family = '6'
    else:
        return 'drop-other'
    return ports.get((proto, family, h.target), 'drop-other')


def app_id(exe):
    # Only the ordinary launcher resolves executable paths. Observer uses inert IDs.
    path = Path(exe)
    if not path.is_absolute() or path.resolve()!=path or not path.is_file():
        raise ValueError('Missing staged executable')
    blob = c.POINTER(Blob)()
    check(api.FwpmGetAppIdFromFileName0(str(path), ref(blob)))
    try:
        if not blob or not blob.contents.data or not 0 < blob.contents.size <= 65536:
            raise ValueError('Missing application ID')
        return c.string_at(blob.contents.data, blob.contents.size)
    finally:
        api.FwpmFreeMemory0(ref(blob))


def read(app, sid, ports, start, end):
    if (c.sizeof(P), c.sizeof(Condition), c.sizeof(Query), c.sizeof(Header), Event.kind.offset) != (
            8, 40, 32, 104, 104):
        raise RuntimeError('Unsupported Windows ABI')
    if not app or not sid or not 0 < end-start < 180*10_000_000 or not 0 <= now()-end < 600*10_000_000:
        raise ValueError('Invalid observation interval')
    with ExitStack() as stack:
        engine, enum = P(), P()
        check(api.FwpmEngineOpen0(None, 10, None, None, ref(engine)))
        stack.callback(api.FwpmEngineClose0, engine)
        buf = c.create_string_buffer(app)
        blob = Blob(len(app),c.addressof(buf))
        condition = Condition((c.c_ubyte*16).from_buffer_copy(APP_ID), 0, 0, 12, c.pointer(blob))
        query = Query(start, end, 1, c.pointer(condition))
        check(api.FwpmNetEventCreateEnumHandle0(engine, ref(query), ref(enum)))
        stack.callback(api.FwpmNetEventDestroyEnumHandle0, engine, enum)
        events = c.POINTER(c.POINTER(Event))()
        count = U()
        check(api.FwpmNetEventEnum2(engine, enum, 257, ref(events), ref(count)))
        if events:
            stack.callback(api.FwpmFreeMemory0, ref(events))
        if count.value > 256 or (count.value and not events):
            raise ValueError('Incomplete WFP window')
        return dict(Counter(classify(events[i].contents, app, sid, ports, start, end)
                            for i in range(count.value)))


def snapshot(exe, sid, ports, start):
    try:
        result = read(app_id(exe), sid, ports, start, now())
    except (OSError, ValueError, RuntimeError, AttributeError) as exc:
        print('WFP unavailable', str(exc)[:85] if str(exc).startswith('WFP error') else type(exc).__name__)
        return None
    print('WFP recorded events', result or 'none, unconfirmed', flush=True)
    return result


def validated(rows):
    labels = ['desktop-probe','desktop-worker','agy-probe','agy','codex-probe','codex','claude-probe','claude']
    if type(rows) is not list or len(rows)!=len(labels):
        raise ValueError('Incomplete controls')
    identities = set()
    for i, (label, row) in enumerate(zip(labels, rows)):
        if type(row) is not list or len(row)!=6 or row[0]!=label:
            raise ValueError('Wrong test sequence')
        _, path, sid, ports, start, end = row
        if any(type(v) is not int for v in (start,end)):
            raise ValueError('Bad timestamps')
        if not re.fullmatch(r'S-1-15-2-(?:[0-9]{1,10}-){6}[0-9]{1,10}',sid):
            raise ValueError('Bad SID')
        if not re.fullmatch(r'\\device\\harddiskvolume[0-9]+\\users\\[^\\:\x00-\x1f]{1,100}\\appdata\\local\\temp\\me1-[a-z0-9_]{8}\\code\\(?:runtime\\python|agy|claude|codex)\.exe',path):
            raise ValueError('Only temporary E1 app IDs accepted')
        suffix = 'runtime\\python' if label.startswith('desktop-') or label.endswith('-probe') else label
        if not path.endswith('\\'+suffix+'.exe'):
            raise ValueError('Wrong binary')
        root = path.partition('\\code\\')[0]
        if i%2==0:
            identities.add((root,sid))
            previous = (root,sid)
        elif previous!=(root,sid):
            raise ValueError('Probe identity changed')
        expect = set() if label=='desktop-worker' else {'tcp4','tcp6','udp4','udp6','proxy4'}
        if type(ports) is not dict or set(ports)!=expect or any(
                type(p) is not int or not 1024<=p<=65535 for p in ports.values()):
            raise ValueError('Bad port list')
    if len({sid for _,sid in identities})!=4 or len({root for root,_ in identities})!=4:
        raise ValueError('Expected four different identities')
    return rows


def observe():
    # Do not import project code or run commands from the unprivileged test.
    if not sys.flags.isolated or not sys.flags.no_site or not sys.dont_write_bytecode:
        raise ValueError('Use isolated read-only mode')
    if BRIEF.resolve()!=BRIEF or not BRIEF.is_file() or BRIEF.stat().st_nlink!=1:
        raise ValueError('Run the standard test first and leave its prompt open')
    with BRIEF.open('rb') as f:
        raw=f.read(16385)
    if len(raw)>16384:
        raise ValueError('Unexpected size')
    rows=validated(json.loads(raw))
    issues=[]
    for label,path,sid,ports,start,end in rows:
        routes={('udp' if k.startswith('udp') else 'tcp',k[-1],p):k for k,p in ports.items()}
        result=read((path+'\0').encode('utf-16le'),sid,routes,start,end)
        print(label,result or 'no matching events')
        if label.endswith('-probe'):
            if set(result)!=set(ports):
                issues.append(label)
        elif label=='desktop-worker':
            if result:
                issues.append(label)
        elif not result.get('tcp4') or set(result)-{'tcp4','proxy4'}:
            issues.append(label)
    print('Review required:',issues or 'none for scoped WFP evidence')
    print('Existing events only. No packet capture or policy changes.')


if __name__=='__main__':
    if sys.argv[1:]!=['--observe']:
        raise SystemExit('Use --observe')
    try:
        observe()
    except OSError as exc:
        raise SystemExit(str(exc) if str(exc).startswith('WFP error') else 'Observer unavailable')
    except (ValueError,TypeError,AttributeError,RuntimeError,RecursionError):
        raise SystemExit('Missing, expired or invalid test evidence. No verdict.')
