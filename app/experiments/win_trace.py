"""64-bit Windows lab observer. Standard library only. No ETL, no payload or elevation request."""
from collections import Counter
import ctypes as c
import mmap
import os
import struct
import sys
import threading
import time
import uuid

NAME = r'Local\MERIT-E1-network-v2'
ASSIGN_NAME=NAME+'-assign-v1'
SIZE = 4096
ENGINE_NAME=NAME+'-qwen-both-v5'
COMPARE_NAME=ENGINE_NAME+'-comparison'
INSPECT_NAME=ENGINE_NAME+'-inspect-v7'
INSPECT_SIZE=2*SIZE
# Normal lab writes one fixed record per observed worker to the second page.
# Process ID from the retained handle, creation, exit, monotonic open/close.
LIFE=struct.Struct('<IQQQQ')
ENGINE_END=96
# Remaining space on the existing lifetime page. Each of the three jobs
# owns disjoint slots: a service listener control plus up to five helpers.
# Store the time window of the last poll without the listener if available,
# and the first poll with it. No payload or additional trace providers.
LISTEN_CONTROL=struct.Struct('<QQ')
LISTEN_SAMPLE=struct.Struct('<IHQQQQ')
LISTEN_MAX=5
LISTEN_BASE=SIZE+ENGINE_END*LIFE.size
LISTEN_STRIDE=LISTEN_CONTROL.size+LISTEN_MAX*LISTEN_SAMPLE.size
# Client and server ports, request bytes, response bytes, startup probe disposition.
ENGINE_PEER=struct.Struct('<HHIIB')
NORMAL,EXPIRED,READY,CHAT=range(4)
ENGINE_BASE=2400
ENGINE_CAPACITY=(SIZE-ENGINE_BASE)//ENGINE_PEER.size
ROOT_FLAG=65536
ROW = struct.Struct('<IIQQ')
SHORT_BASE=32+ENGINE_END*ROW.size
# Lifetime slots 8, 9 and 10 are outside the parser and model rosters.
PROBE=struct.Struct('<IQQQQ')
PROBE_PORTS=struct.Struct('<HH')
PROBE_BASE=LISTEN_BASE+3*LISTEN_STRIDE


# Slots 11..18 hold bounds for the final socket-table poll on each attempt.
POLL=struct.Struct('<QQ')
FOCUS_NAME=ENGINE_NAME+'-startup-v2'
FOCUS_POLLS=200
CANCEL_BASE=INSPECT_SIZE+3*FOCUS_POLLS*POLL.size
# End of prior lookup, start of later lookup and the observed pending-state mask.
CANCEL=struct.Struct('<QQB')
FOCUS_SIZE=CANCEL_BASE+4*CANCEL.size


def focus_offset(job,index):
    require(1<=job<=3 and 0<=index<FOCUS_POLLS,'Outside startup page')
    return INSPECT_SIZE+((job-1)*FOCUS_POLLS+index)*POLL.size


def poll_offset(slot):
    return SIZE+slot*LIFE.size


def probe_offset(phase):
    return SIZE+(8+phase)*LIFE.size


TIME_OPS=('connect','accept','send','receive','close','other')
TIME_INDEX={12:0,15:1,10:2,11:3,13:4}

NET = uuid.UUID('7dd42a49-5329-4832-8dfd-43d979153a88').bytes_le
LABELS = ('before',) + tuple(f'{kind}-{case}-{role}' for kind in ('codex','claude')
          for case in ('allowed','early','late','fresh') for role in ('relay','client')) + ('local-parser','gemini-parser','after',
          'broker','mock-service') + tuple(f'{kind}-{case}-parser' for kind in ('local','gemini')
          for case in ('allowed','early','late','cut','wrong','fresh'))
PARSERS=(17,18,*range(22,34))
FLOW=struct.Struct('<III')
FLOW_BASE=1024
EXPECTED=46
P, U, Q, W = c.c_void_p, c.c_uint32, c.c_uint64, c.c_wchar_p
ref = c.byref
CALLBACK = c.WINFUNCTYPE(None, P)


class Properties(c.Structure):
    # WNODE_HEADER (48), EVENT_TRACE_PROPERTIES, then logger name space.
    _fields_ = [('size', U), ('provider', U), ('context', Q), ('stamp', Q),
                ('guid', c.c_ubyte*16), ('clock', U), ('flags', U)] + [
                (k, U) for k in ('buffer','min','max','maxfile','mode','flush','enable','age',
                                 'number','free','lost','written','loglost','realtimelost')] + [
                ('thread', P), ('fileoffset', U), ('nameoffset', U), ('name', c.c_wchar*128)]


class Log(c.Structure):
    # EVENT_TRACE_LOGFILEW, Windows x64 SDK. Retain callbacks until ProcessTrace returns.
    _fields_ = [('file', W), ('logger', W), ('time', Q), ('read', U), ('mode', U),
                ('current', c.c_ubyte*88), ('header', c.c_ubyte*280), ('buffer_cb', P),
                ('size', U), ('filled', U), ('lost', U), ('event_cb', CALLBACK),
                ('kernel', U), ('context', P)]


class Record(c.Structure):
    # EVENT_RECORD has a four-byte ETW_BUFFER_CONTEXT before the two USHORTs.
    _fields_ = [('header', c.c_ubyte*80), ('processor', c.c_uint16), ('logger_id', c.c_uint16),
                ('extra', c.c_uint16), ('length', c.c_uint16),
                ('extensions', P), ('data', P), ('context', P)]


def require(ok, why):
    if not ok:
        raise RuntimeError(why)


def layout():
    require(probe_offset(2)+PROBE.size<=poll_offset(11) and POLL.size<=LIFE.size
            and poll_offset(18)+POLL.size<=SIZE+20*LIFE.size,'Control slot overlap')
    require(PROBE.size==LIFE.size and PROBE_BASE+3*PROBE_PORTS.size<=INSPECT_SIZE,'Listener page overflow')
    require(c.sizeof(P)==8 and Log.event_cb.offset==424 and c.sizeof(Log)==448
            and Properties.name.offset==120 and Record.logger_id.offset==82
            and Record.length.offset==86 and Record.extensions.offset==88
            and Record.data.offset==96 and c.sizeof(Record)==112, 'Windows x64 required')


def network_fields(r):
    return c.string_at(r.data,min(r.length,44)) if r.data and r.length else b''


def clock():
    return 116444736000000000 + time.time_ns()//100


def row(mem, i):
    return ROW.unpack_from(mem, 32 + i*ROW.size)


def worker_audit(mem,n,*,lifetimes=False,observed=None,detail=None):
    """Count anomalies without logging identifiers, addresses or absolute times."""
    broker,_,begin,end=row(mem,1)
    previous={broker:('broker',begin,end)}
    faults=Counter()
    checked=Counter()
    rows={i:row(mem,i) for i in (*range(2,8),*range(20,20+n))}
    repeats=Counter(r[0] for r in rows.values())
    repeats[broker]+=1
    disputed={}
    # Same ordinal as the task and traffic summaries. Never print a raw port,
    # process ID, absolute timestamp or a list of individual worker lifetimes.
    jobs={}
    for i,(_,value,_,_) in rows.items():
        if i>=20 and value>=ROOT_FLAG:
            key=value%ROOT_FLAG
            jobs[key]='?' if key in jobs else len(jobs)+1
    for i,(pid,value,start,stop) in rows.items():
        role='parser' if i<8 else 'service' if value>=ROOT_FLAG else 'helper'
        label=role if i<8 else role+' job '+str(jobs.get(value%ROOT_FLAG,'?'))
        def note(reason):
            if detail is not None:
                detail[label+' '+reason]+=1
        if not pid:
            faults[role+' missing ID']+=1
            note('missing ID')
        elif pid in previous:
            other,a,b=previous[pid]
            if not (0<a<b and 0<start<stop):
                kind='indeterminate'
            else:
                gap=max(start,a)-min(stop,b)
                kind='disjoint' if gap>0 else 'touching' if gap==0 else 'overlap'
            faults[other+'/'+role+' repeated ID '+kind]+=1
        else:
            previous[pid]=(role,start,stop)
        if pid and repeats[pid]>1:
            note('disputed ID')
        if not start or not stop:
            faults[role+' missing bound']+=1
            note('missing registration start' if not start else 'missing registration end')
        elif start>=stop:
            faults[role+(' same tick' if start==stop else ' reversed')]+=1
            note('same registration tick' if start==stop else 'reversed registration')
        elif start<begin or stop>end:
            faults[role+' outside broker']+=1
            note('registration before broker' if start<begin else 'registration after broker')
        if not lifetimes:
            continue
        handle_pid,born,exited,opened,closed=LIFE.unpack_from(mem,SIZE+i*LIFE.size)
        if not handle_pid:
            faults[role+' missing handle']+=1
            note('missing handle')
        elif handle_pid!=pid:
            faults[role+' handle mismatch']+=1
            note('handle mismatch')
        elif not 0<opened<closed:
            faults[role+' monotonic bounds']+=1
            note('missing monotonic bound' if not opened or not closed else
                 'same monotonic tick' if opened==closed else 'reversed monotonic bounds')
        elif not begin<=born<exited<=end:
            faults[role+' invalid OS lifetime']+=1
            note('missing creation' if not born else 'missing exit' if not exited else
                 'same OS tick' if born==exited else 'reversed OS lifetime' if born>exited else
                 'creation before broker' if born<begin else 'exit after broker')
        elif not (born<=start<exited<=stop if role=='parser' else start<=born<exited<=stop):
            faults[role+' registration mismatch']+=1
            note('exit after registration' if exited>stop else
                 'creation before registration' if role!='parser' else
                 'creation after registration' if born>start else 'exit before resume')
        elif observed and i in observed and not born<=observed[i][0]<=observed[i][1]<=exited:
            faults[role+' event outside OS lifetime']+=1
            note('event before creation' if observed[i][0]<born else
                 'event after exit' if observed[i][1]>exited else 'reversed event span')
        elif pid and 0<begin<=start<stop<=end:
            if repeats[pid]==1:
                checked[role]+=1
            elif detail is not None and pid!=broker and repeats[pid]==2:
                # A helper's registration starts at job launch, which can be
                # earlier than its own birth. Compare only two intact handle
                # records. Neither row is verified, even with disjoint times.
                if pid in disputed:
                    previous_label,a,b=disputed[pid]
                    gap=max(born,a)-min(exited,b)
                    kind=('identical' if (born,exited)==(a,b) else 'disjoint' if gap>0
                          else 'touching' if gap==0 else 'overlap')
                    detail[previous_label+'/'+label+' disputed OS intervals '+kind]+=1
                else:
                    disputed[pid]=(label,born,exited)
    return checked,faults


def paired(broker,server,expected):
    return (bool(expected) and broker.keys()==server.keys()==expected.keys() and
            all(tx>0 and rx>0 and (tx,rx)==tuple(broker[p])==tuple(reversed(server[p]))
                for p,(tx,rx) in expected.items()))


class Counts:
    silent=PARSERS
    services=(20,21)
    def __init__(self, mem):
        self.mem = mem
        self.counts = [Counter() for _ in LABELS]
        self.faults = Counter()
        self.flows = [set() for _ in LABELS]
        self.formats = Counter()
        self.sides=({}, {})

    def consume(self, event, version, stamp, raw, length=None, op_code=None):
        if event in (17,49):  # This provider gives these failures no PID.
            return
        if len(raw)<4:
            self.faults['short record'] += 1
            return
        pid = int.from_bytes(raw[:4], 'little')
        if not pid:
            return
        for i in range(len(LABELS)):
            target, port, start, end = row(self.mem, i)
            if pid == target and start and start <= stamp <= (end or 2**64-1):
                break
        else:
            return
        protocol = 'udp' if event in (42,43,58,59) else 'tcp'
        six = event in (*range(26,35),58,59)
        if i in (0,19):
            self.formats[(event,version,op_code,length,raw[8:40]==(bytes(15)+b'\x01')*2)] += 1
        op = event - (16 if six else 0)
        if version or op not in (10,11,12,13,14,15,16,18,42,43) or (op_code is not None and op_code!=op):
            self.faults['schema'] += 1
            return
        counter = self.counts[i]
        if i in self.silent:
            counter['unexpected'] += 1
            return
        if len(raw)<(44 if six else 20) or (length is not None and len(raw)!=min(length,44)):
            self.faults['short network record'] += 1
            return
        loop = (bytes(15)+b'\x01') if six else b'\x7f\x00\x00\x01'
        pos = 8 + 2*len(loop)
        local = raw[8:pos] == loop*2
        if i in (0,19):
            if not local:
                self.faults['non-loopback control']+=1
                return
            if op in (10,11,42,43):
                size=int.from_bytes(raw[4:8],'little')
                if size!=1 and not (protocol=='udp' and size==9):
                    self.faults['unexpected control size '+str(size)]+=1
                counter[protocol+('6' if six else '4')+('' if op in (10,42) else '-rx')]+=1
            return
        dest, src = struct.unpack_from('!HH', raw, pos)
        if not local or six or protocol != 'tcp' or not port or (port==src)==(port==dest):
            counter['unexpected'] += 1
            return
        peer = dest if src==port else src
        if i in self.services:
            side=self.sides[i-20]
            if not peer or (len(side)>=EXPECTED and peer not in side):
                self.faults['extra connection']+=1
                return
            totals=side.setdefault(peer,[0,0])
            if op in (10,11):
                totals[op-10]+=int.from_bytes(raw[4:8],'little')
        self.flows[i].add(peer)
        counter['events'] += 1
        if op in (10,11):
            counter['tx' if op==10 else 'rx'] += int.from_bytes(raw[4:8],'little')

    def verdict(self, loss):
        problems = list(self.faults)
        if loss:
            problems.append('trace loss')
        for i in (0,19):
            counts=self.counts[i]
            print(LABELS[i], dict(counts))
            pid,_,start,end=row(self.mem,i)
            if not pid or not 0<start<end or not all(counts[k+s]==3 for k in ('tcp4','tcp6','udp4','udp6') for s in ('','-rx')):
                problems.append(LABELS[i])
        for i in PARSERS:
            pid,_,start,end=row(self.mem,i)
            if not pid or not 0<start<end or self.counts[i]:
                problems.append(LABELS[i])
        print('Parser windows',len(PARSERS),'network events',sum(self.counts[i].total() for i in PARSERS))
        p,q=(row(self.mem,i) for i in (20,21))
        expected={}
        for i in range(EXPECTED):
            peer,received,replied=FLOW.unpack_from(self.mem,FLOW_BASE+i*FLOW.size)
            expected[peer]=(received,replied)
        valid=(len(expected)==EXPECTED and all(0<x<=65535 for x in expected)
               and p[0]==row(self.mem,0)[0]==row(self.mem,19)[0] and p[0]!=q[0] and q[0]
               and 0<p[1]==q[1]<=65535 and 0<p[2]<=q[2]<q[3]<=p[3]
               and row(self.mem,0)[3]<=p[2] and p[3]<=row(self.mem,19)[2]
               and all(q[2]<=row(self.mem,i)[2]<row(self.mem,i)[3]<=q[3] for i in range(22,34))
               and not any(self.counts[i]['unexpected'] for i in (20,21))
               and paired(*self.sides,expected))
        print('Broker and mock service flows',*(len(side) for side in self.sides),
              'matched to receiver',bool(valid))
        if not valid:
            problems.append('broker/service')
        for i in range(1,17,2):
            a,b=self.counts[i:i+2]
            p,q=row(self.mem,i),row(self.mem,i+1)
            print(LABELS[i][:-6], 'relay', dict(a), 'client', dict(b), 'flow counts',
                  len(self.flows[i]),len(self.flows[i+1]))
            if (not all(p+q) or p[0]==q[0] or p[1]!=q[1] or not p[2]<=q[2]<q[3]<=p[3]
                    or a['unexpected'] or b['unexpected']
                    or len(self.flows[i])!=1 or self.flows[i]!=self.flows[i+1] or
                    not a['rx'] or a['rx']!=b['tx'] or a['tx']!=b['rx'] or
                    (('-early-' in LABELS[i]) != (b['rx']==0))):
                problems.append(LABELS[i][:-6])
        return problems


class AssignmentCounts(Counts):
    """One probe and one client/relay pair per independent task. No provider claims."""
    silent=range(22,32)
    services=()
    relays=(*range(1,19,2),20)

    def verdict(self,loss):
        problems=list(self.faults)
        if loss:
            problems.append('trace loss')
        before,after=row(self.mem,0),row(self.mem,19)
        if not (before[0] and before[0]==after[0] and
                0<before[2]<before[3]<after[2]<after[3]):
            problems.append('control intervals')
        for index in (0,19):
            if any(self.counts[index][name+suffix]!=3 for name in ('tcp4','tcp6','udp4','udp6')
                   for suffix in ('','-rx')):
                problems.append(LABELS[index])
        used={before[0]}
        last=before[3]
        for n,i in enumerate(self.relays):
            probe,relay,client=[row(self.mem,j) for j in (22+n,i,i+1)]
            ids={probe[0],relay[0],client[0]}
            a,b=self.counts[i:i+2]
            if (len(ids)!=3 or 0 in ids or used & ids or
                    not last<=probe[2]<probe[3]<=relay[2]<=client[2]<client[3]<=relay[3]<=after[2] or
                    probe[1] or self.counts[22+n] or not 1024<=client[1]==relay[1]<=65535 or
                    a['unexpected'] or b['unexpected'] or self.flows[i]!=self.flows[i+1] or
                    len(self.flows[i])!=1 or 0 in self.flows[i] or
                    not (a['rx']==b['tx']>0 and b['rx']==a['tx']>0)):
                problems.append('assignment '+str(n+1))
            used.update(ids)
            last=relay[3]
            print('Case',n+1,'probe events',self.counts[22+n].total(),
                  'client tx/rx',b['tx'],b['rx'],'relay rx/tx',a['rx'],a['tx'])
        return problems


def flow_census(rows, lost):
    """Return aggregate counts only. The caller still verifies roles, controls and trace health."""
    # Return tuple (paired, orphan_close, orphan_other, ambiguous, mismatch, disjoint, lost)
    # or None for malformed input. No exceptions on arbitrary JSON values. No mutation.
    # lost: exact int 0..2**31-1. rows: exact list of <=4096 exact lists each holding
    # [family, low_port, high_port, role, opened, first, last, closed, tx, rx].
    # Every field exact int, no bool. family 4 or 6. 1<=low_port<high_port<=65535.
    # role 1 initiator, 2 responder, 0 for close only, 3 for incomplete/ambiguous side.
    # All timestamps and both counters are nonnegative <=2**63-1. Time 0 means absent.
    # Role 0 requires only closed>0, with opened,first,last,tx,rx all 0.
    # Roles 1 and 2 require opened>0, closed absent or strictly later. For data (tx+rx>0)
    # require opened<=first<=last and last<=closed if present. Else first=last=0.
    # Role 3 fields need only the numeric ranges. The controller flags damaged sides.
    # Group by (family,low_port,high_port) regardless of input order. Exactly one count per group.
    # Singleton role 0 => orphan_close. Other singleton => orphan_other.
    # Non-singleton unless exactly one initiator and one responder => ambiguous (including duplicates).
    # For the exact pair, if either side's known close strictly precedes the other's open => disjoint.
    # Then if tx != opposite rx for either side => mismatch. Else paired (including both empty).
    # Copy lost unchanged. No verdict or raw identifiers. Linear expected time and space.
    if type(lost) is not int or not 0 <= lost <= 2**31 - 1:
        return None
    if type(rows) is not list or len(rows) > 4096:
        return None

    limit = 2**63 - 1
    groups = {}
    for row in rows:
        if type(row) is not list or len(row) != 10:
            return None
        for value in row:
            if type(value) is not int:
                return None
        family, low_port, high_port, role, opened, first, last, closed, tx, rx = row
        if family not in (4, 6) or not 1 <= low_port < high_port <= 65535:
            return None
        if not 0 <= role <= 3:
            return None
        for value in (opened, first, last, closed, tx, rx):
            if not 0 <= value <= limit:
                return None
        if role == 0:
            if closed == 0 or opened or first or last or tx or rx:
                return None
        elif role in (1, 2):
            if opened == 0 or (closed and closed <= opened):
                return None
            if tx or rx:
                if not opened <= first <= last or (closed and last > closed):
                    return None
            elif first or last:
                return None

        key = (family, low_port, high_port)
        group = groups.get(key)
        if group is None:
            groups[key] = [1, row, None]
        else:
            group[0] += 1
            if group[0] == 2:
                group[2] = row

    paired = orphan_close = orphan_other = ambiguous = mismatch = disjoint = 0
    for count, left, right in groups.values():
        if count == 1:
            if left[3] == 0:
                orphan_close += 1
            else:
                orphan_other += 1
        elif count != 2 or (left[3], right[3]) not in ((1, 2), (2, 1)):
            ambiguous += 1
        elif (left[7] and left[7] < right[4]) or (right[7] and right[7] < left[4]):
            disjoint += 1
        elif left[8] != right[9] or right[8] != left[9]:
            mismatch += 1
        else:
            paired += 1

    return (paired, orphan_close, orphan_other, ambiguous, mismatch, disjoint, lost)


def reconcile(expected, seen):
    # Synthetic independent lifecycle ledger, aggregate counts only.
    # Two exact lists, each <=4096 rows. Rows exact lists of five exact ints (never bool):
    # [owner,peer,attempt,sent,received]. Owner,peer and attempt in 1..2147483647,
    # owner != peer. Counters 0..2**63-1 inclusive. These are local labels, not real IDs.
    # Both lists in initiator orientation. Each key (owner,peer,attempt) is an independent
    # attempt. Never match by target or by totals. 0/0 byte rows are real observations.
    # Return None for any malformed JSON input, without exceptions or mutation. Otherwise
    # return tuple (matched,missing,extra,duplicate,mismatch,empty) counts by unique key.
    # If repeated on EITHER side count duplicate once, exclude key from every other bucket.
    # Otherwise expected only => missing, seen only => extra. For keys in both:
    # unequal counters => mismatch; equal 0/0 => empty; remaining => matched.
    # No verdict. Unordered. Expected linear time/space. No imports, I/O or globals.
    for rows in (expected, seen):
        if type(rows) is not list or len(rows) > 4096:
            return None
        for row in rows:
            if type(row) is not list or len(row) != 5:
                return None
            for value in row:
                if type(value) is not int:
                    return None
            owner, peer, attempt, sent, received = row
            for label in (owner, peer, attempt):
                if not 1 <= label <= 2147483647:
                    return None
            if owner == peer:
                return None
            for counter in (sent, received):
                if not 0 <= counter <= 2**63 - 1:
                    return None

    # A value of None marks a key repeated on that side.
    expected_by_key = {}
    seen_by_key = {}
    for rows, table in ((expected, expected_by_key), (seen, seen_by_key)):
        for owner, peer, attempt, sent, received in rows:
            key = (owner, peer, attempt)
            table[key] = None if key in table else (sent, received)

    matched = missing = extra = duplicate = mismatch = empty = 0
    keys = set(expected_by_key)
    keys.update(seen_by_key)
    for key in keys:
        # The default 0 keeps an absent key distinct from a repeated one.
        wanted = expected_by_key.get(key, 0)
        found = seen_by_key.get(key, 0)
        if wanted is None or found is None:
            duplicate += 1
        elif key not in seen_by_key:
            missing += 1
        elif key not in expected_by_key:
            extra += 1
        elif wanted != found:
            mismatch += 1
        elif wanted == (0, 0):
            empty += 1
        else:
            matched += 1
    return (matched, missing, extra, duplicate, mismatch, empty)


class AttemptLedger:
    """Second reduction of the same local events, before the pair table merges them.

    HTTP has an independent broker inventory. For helpers we can only compare
    connect vs accept observations. Neither reduction can see a wholly absent
    helper pair. Port pairs are run-local surrogates. Reuse is inconclusive.
    """
    def __init__(self):
        self.sides={}
        self.overflow=False

    def add(self,slot,six,dest,src,op,size):
        key=(slot,six,min(dest,src),max(dest,src))
        if len(self.sides)>=4096 and key not in self.sides:
            self.overflow=True
            return
        # Keep multiplicity even if an opening would overwrite an earlier timestamp.
        state=self.sides.setdefault(key,[None,0,0,0,0])
        if op in (12,15):
            state[0]=(op,dest,src)
            state[1]+=1
        elif op==13:
            state[2]+=1
        elif op in (10,11):
            state[op-7]+=size

    def report(self,mem,roots,workers,orientation):
        if self.overflow or not orientation or mem[10]>ENGINE_CAPACITY:
            return None
        wanted,broker,services,opens,accepts=[],[],[],[],[]
        orphan=reused=invalid=0
        for j in range(mem[10]):
            client,server,tx,rx,_=ENGINE_PEER.unpack_from(mem,ENGINE_BASE+j*ENGINE_PEER.size)
            if server not in roots or client==server:
                return None
            wanted.append([65536+roots[server],server,client,tx,rx])
        for (slot,six,_,_), (opening,count,closes,tx,rx) in self.sides.items():
            if count>1 or closes>1:
                reused+=1
                continue
            if not opening:
                orphan+=1
                continue
            op,dest,src=opening
            index=orientation.get((six,op))
            if index not in (0,1):
                return None
            local,remote=(dest,src) if index==0 else (src,dest)
            if op==12:
                client,server=local,remote
            else:
                client,server=remote,local
                tx,rx=rx,tx
            if slot==1 and op==12 and server in roots:
                root=roots[server]
                bucket=broker
            else:
                root=roots.get(workers.get(slot))
                if root is None:
                    invalid+=1
                    continue
                if slot==root and op==15 and roots.get(server)==slot:
                    bucket=services
                elif slot==root and op==12 and server not in roots:
                    bucket=opens
                elif slot!=root and op==15 and server not in roots:
                    bucket=accepts
                else:
                    invalid+=1
                    continue
            bucket.append([65536+root,server,client+65536*int(six),tx,rx])
        return (reconcile(wanted,broker),reconcile(wanted,services),
                reconcile(opens,accepts),orphan,reused,invalid)

    def check(self,mem,roots,workers,orientation,internal):
        summary=self.report(mem,roots,workers,orientation)
        if summary is None or None in summary:
            print('Attempt comparison incomplete')
            return False
        print('Attempt comparison matched/missing/extra/duplicate/bytes/empty',
              *(label+'='+'/'.join(map(str,c)) for label,c in
                zip(('broker','service','helper-sides'),summary[:3])),
              'unopened/reused/invalid','/'.join(map(str,summary[3:])))
        http=(mem[10],0,0,0,0,0)
        return (bool(internal) and bool(mem[10]) and
                summary==(http,http,(internal,0,0,0,0,0),0,0,0))


def classify_lifetimes(lives, events):
    # Pure Python 3. JSON values. No mutation, imports, globals, I/O or verdict.
    # Exact lists only (outer and rows), exact ints (not bool). Any malformed input -> None.
    # lives <=128 entries [label,start,end], events <=65536 [label,op,tick].
    # label 1..2**32-1, 0<=op<6. All ticks including start/end 1..2**63-1.
    # Require start < end. Finalized intervals only. Repeated labels valid but ambiguous.
    # For each event, if absent label classify unknown; if repeated classify ambiguous
    # even when only one interval contains the tick. Else inside if start<=tick<=end,
    # before if tick<start, after if tick>end. No tolerance. Events may be unordered.
    # Return tuple of 6 tuples in op order 0..5, counts per op in this order:
    # (inside,before,after,ambiguous,unknown,early_small,early_mid,early_large,
    #  late_small,late_mid,late_large). For every before or after also count once in
    # corresponding early or late bin by positive distance from violated boundary.
    # Small <=10000 ticks, mid 10001..160000, large >160000. Do not emit raw inputs.
    # Expected linear time. Extra space bounded by labels, independent of event count.
    if type(lives) is not list or type(events) is not list:
        return None
    if len(lives) > 128 or len(events) > 65536:
        return None
    max_label = 2**32 - 1
    max_tick = 2**63 - 1

    # label -> (start, end), or None once the label is repeated.
    spans = {}
    for row in lives:
        if type(row) is not list or len(row) != 3:
            return None
        label, start, end = row
        if type(label) is not int or type(start) is not int or type(end) is not int:
            return None
        if not (1 <= label <= max_label and 1 <= start < end <= max_tick):
            return None
        spans[label] = None if label in spans else (start, end)

    counts = [[0] * 11 for _ in range(6)]
    for row in events:
        if type(row) is not list or len(row) != 3:
            return None
        label, op, tick = row
        if type(label) is not int or type(op) is not int or type(tick) is not int:
            return None
        if not (1 <= label <= max_label and 0 <= op < 6 and 1 <= tick <= max_tick):
            return None

        total = counts[op]
        if label not in spans:
            total[4] += 1
            continue
        span = spans[label]
        if span is None:
            total[3] += 1
            continue

        start, end = span
        if tick < start:
            total[1] += 1
            distance = start - tick
            first_bin = 5
        elif tick > end:
            total[2] += 1
            distance = tick - end
            first_bin = 8
        else:
            total[0] += 1
            continue

        if distance <= 10000:
            total[first_bin] += 1
        elif distance <= 160000:
            total[first_bin + 1] += 1
        else:
            total[first_bin + 2] += 1

    return tuple(tuple(total) for total in counts)


def probe_shape(rows):
    # Pure Python 3. Exact list of exactly eight exact lists, each four exact ints.
    # Row [side,op,bytes,tick]. side=1 client, 2 server. 1<=tick<=2**63-1.
    # op 12 connect, 15 accept, 10 send, 11 receive, 13 close. No bool as int.
    # Expect client connect(0), send(1), receive(3), close(0).
    # Expect server accept(0), receive(1), send(3), close(0).
    # Each required (side,op) exactly once, numbers in parentheses are exact byte counts.
    # Input in any arrival order. In event time each side follows the given order,
    # ties allowed. No cross-side ordering, no timing tolerance or normalization.
    # Return one string with strict precedence. 'invalid' for bad schema or ranges
    # (including invalid op, side, or byte count outside 0..2**32-1). Then 'shape'
    # if duplicates, wrong side roles or missing operations. Then 'bytes' if any size
    # is wrong. Then 'order' if any per-side chronology is reversed. Else 'exact'.
    # Never raise on malformed JSON input. No imports, I/O, mutation, globals or raw output.
    if type(rows) is not list or len(rows) != 8:
        return 'invalid'
    for row in rows:
        if type(row) is not list or len(row) != 4:
            return 'invalid'
        for value in row:
            if type(value) is not int:
                return 'invalid'
        side, op, size, tick = row
        if (side not in (1, 2) or op not in (10, 11, 12, 13, 15)
                or not 0 <= size <= 2**32 - 1 or not 1 <= tick <= 2**63 - 1):
            return 'invalid'
    expected = {
        (1, 12): 0, (1, 10): 1, (1, 11): 3, (1, 13): 0,
        (2, 15): 0, (2, 11): 1, (2, 10): 3, (2, 13): 0,
    }
    seen = {}
    for side, op, size, tick in rows:
        key = (side, op)
        if key not in expected or key in seen:
            return 'shape'
        seen[key] = (size, tick)
    for key in expected:
        if seen[key][0] != expected[key]:
            return 'bytes'
    for side, ops in ((1, (12, 10, 11, 13)), (2, (15, 11, 10, 13))):
        for earlier, later in zip(ops, ops[1:]):
            if seen[(side, earlier)][1] > seen[(side, later)][1]:
                return 'order'
    return 'exact'


def audit_probe(meta, roster, events):
    # Pure Python. JSON exact lists and exact integers, never bool. Invalid input -> None.
    # meta = [child,parent,client,server,lo,start,born,exited,end,hi].
    # roster <=128 rows [label,birth,death] of OTHER processes. Require birth<death.
    # events unordered <=8 rows [label,op,local,remote,tick]. Allowed op 10,11,12,13,15.
    # All labels 1..2**32-1, ports client/server/local/remote 1..65535, ticks 1..2**63-1.
    # Return tuple of independent integer counts (no verdict). In order:
    # child==parent, client==server, lo>start, start>born, born>=exited, exited>end, end>hi,
    # number of roster entries with label==child and death<born, then same label birth>exited,
    # then remaining same-label entries (overlap incl ties). Then event counts:
    # tick outside closed start/end, unordered port pair differs from client/server,
    # owner not child or parent, known owner with bad ordered ports on op13,
    # known owner with bad ordered ports on all other ops, child tick outside born/exited.
    # Child expects local=client remote=server, parent reverse. Count all applicable faults.
    # No mutation, imports, globals, I/O, exceptions, or raw output. Use int counts.
    label_max = 2**32 - 1
    port_max = 65535
    tick_max = 2**63 - 1

    def valid_row(row, limits):
        return (
            type(row) is list
            and len(row) == len(limits)
            and all(type(value) is int and 1 <= value <= limit
                    for value, limit in zip(row, limits))
        )

    meta_limits = (label_max, label_max, port_max, port_max) + (tick_max,) * 6
    if not valid_row(meta, meta_limits):
        return None
    if type(roster) is not list or len(roster) > 128:
        return None
    if type(events) is not list or len(events) > 8:
        return None
    for row in roster:
        if not valid_row(row, (label_max, tick_max, tick_max)) or row[1] >= row[2]:
            return None
    for row in events:
        limits = (label_max, 15, port_max, port_max, tick_max)
        if not valid_row(row, limits) or row[1] not in (10, 11, 12, 13, 15):
            return None

    child, parent, client, server, lo, start, born, exited, end, hi = meta

    # The first two roster counts are independent; the third takes entries in neither.
    ended_before = 0
    began_after = 0
    overlapping = 0
    for label, birth, death in roster:
        if label != child:
            continue
        before = death < born
        after = birth > exited
        ended_before += int(before)
        began_after += int(after)
        overlapping += int(not before and not after)

    outside_window = 0
    wrong_pair = 0
    unknown_owner = 0
    bad_order_13 = 0
    bad_order_other = 0
    child_outside_life = 0
    for label, op, local, remote, tick in events:
        ports = (local, remote)
        outside_window += int(tick < start or tick > end)
        wrong_pair += int(ports != (client, server) and ports != (server, client))
        unknown_owner += int(label != child and label != parent)

        # Assumption: when child == parent, both roles apply, and a failure of
        # either expected orientation counts once for the event.
        bad_order = (
            (label == child and ports != (client, server))
            or (label == parent and ports != (server, client))
        )
        if op == 13:
            bad_order_13 += int(bad_order)
        else:
            bad_order_other += int(bad_order)

        child_outside_life += int(label == child and (tick < born or tick > exited))

    return (
        int(child == parent),
        int(client == server),
        int(lo > start),
        int(start > born),
        int(born >= exited),
        int(exited > end),
        int(end > hi),
        ended_before,
        began_after,
        overlapping,
        outside_window,
        wrong_pair,
        unknown_owner,
        bad_order_13,
        bad_order_other,
        child_outside_life,
    )


def compare_startup(closes, exchanges, samples):
    # Diagnostic only. JSON exact lists of exact ints, never bool. Invalid -> None.
    # Each input <=4096 rows. closes [job,target,tick], exchanges [job,target,helper,opened],
    # samples [job,target,helper,born,prior_start,prior_end,first_seen,last_seen,exit].
    # job 1..3, target 1..65535, helper 1..2**32-1, all times 1..2**63-1.
    # born<=first_seen<=last_seen<=exit and born<exit. Both prior fields zero (absent)
    # or born<=prior_start<=prior_end<=first_seen. No mutation, imports, globals or I/O.
    # Count each close in one bin, in precedence order below. Return tuple of 12 int counts.
    # 0 multiple closes on same target (count ALL), 1 target used by any other job
    # (exchange or sample), 2 no exchange on target, 3 multiple distinct exchange helpers,
    # 4 no sample on target, 5 multiple samples or helper differs from exchange helper,
    # 6 ANY exchange opened outside inclusive sampled helper lifetime,
    # 7 close at/after earliest exchange, 8 close before birth,
    # 9 close at or after first_seen, 10 close strictly before prior_start,
    # 11 otherwise (includes ties with prior_start). Order independent. Expected linear time.
    # Use target as grouping label. No causality claims, verdict, or raw output.
    max_time = 2**63 - 1
    max_helper = 2**32 - 1

    # Shared shape, type, job and target checks.
    for rows, width in ((closes, 3), (exchanges, 4), (samples, 9)):
        if type(rows) is not list or len(rows) > 4096:
            return None
        for row in rows:
            if type(row) is not list or len(row) != width:
                return None
            for value in row:
                if type(value) is not int:
                    return None
            if not (1 <= row[0] <= 3 and 1 <= row[1] <= 65535):
                return None

    # Field-specific range and ordering checks.
    for _, _, tick in closes:
        if not 1 <= tick <= max_time:
            return None
    for _, _, helper, opened in exchanges:
        if not (1 <= helper <= max_helper and 1 <= opened <= max_time):
            return None
    for _, _, helper, born, prior_start, prior_end, first_seen, last_seen, exit_time in samples:
        if not 1 <= helper <= max_helper:
            return None
        if not (1 <= born <= first_seen <= last_seen <= exit_time <= max_time and born < exit_time):
            return None
        prior_absent = prior_start == 0 and prior_end == 0
        if not (prior_absent or born <= prior_start <= prior_end <= first_seen):
            return None

    # Per-target aggregates.
    close_counts = {}
    for _, target, _ in closes:
        close_counts[target] = close_counts.get(target, 0) + 1

    target_jobs = {}
    # target -> [first helper, has other helpers, min opened, max opened]
    exchange_info = {}
    for job, target, helper, opened in exchanges:
        target_jobs.setdefault(target, set()).add(job)
        info = exchange_info.get(target)
        if info is None:
            exchange_info[target] = [helper, False, opened, opened]
        else:
            if helper != info[0]:
                info[1] = True
            info[2] = min(info[2], opened)
            info[3] = max(info[3], opened)

    # target -> [row count, representative row]; the row is only used when count is 1.
    sample_info = {}
    for row in samples:
        job, target = row[0], row[1]
        target_jobs.setdefault(target, set()).add(job)
        info = sample_info.get(target)
        if info is None:
            sample_info[target] = [1, row]
        else:
            info[0] += 1

    counts = [0] * 12
    for job, target, tick in closes:
        if close_counts[target] > 1:
            counts[0] += 1
            continue
        if any(other != job for other in target_jobs.get(target, ())):
            counts[1] += 1
            continue
        exchange = exchange_info.get(target)
        if exchange is None:
            counts[2] += 1
            continue
        exchange_helper, multiple_helpers, min_opened, max_opened = exchange
        if multiple_helpers:
            counts[3] += 1
            continue
        sample = sample_info.get(target)
        if sample is None:
            counts[4] += 1
            continue
        sample_count, row = sample
        if sample_count > 1 or row[2] != exchange_helper:
            counts[5] += 1
            continue
        _, _, _, born, prior_start, _, first_seen, _, exit_time = row
        if min_opened < born or max_opened > exit_time:
            counts[6] += 1
        elif tick >= min_opened:
            counts[7] += 1
        elif tick < born:
            counts[8] += 1
        elif tick >= first_seen:
            counts[9] += 1
        elif prior_start != 0 and tick < prior_start:
            counts[10] += 1
        else:
            counts[11] += 1

    return tuple(counts)


def audit_teardown(rows):
    # Pure Python 3. Count late terminal events; no verdict. Invalid JSON input -> None.
    # Exact list <=2048 rows, each exact list of 10 exact ints (no bool).
    # [side,born,died,opened,first_data,last_data,close,peer_close,tx,rx]
    # side 1 initiator or 2 responder. All times/counts 0..2**63-1. 0 means absent.
    # Require 0<born<died. Require first_data and last_data either both 0 if tx==rx==0,
    # or 0<first_data<=last_data when any bytes. Other contradictions are diagnostics.
    # Return tuple of two tuples (side 1 then 2), each with 12 integer counts.
    # Exactly one of first 7 bins per row in this precedence order:
    # 0 missing open, 1 open outside [born,died], 2 no data, 3 data before open,
    # 4 data after death, 5 close present and (close<=open or close<last_data),
    # 6 other. For bin 6 with close>died, additionally count in one of bins 7..11:
    # 7 missing peer close, 8 peer close<=died, 9 died<peer close<close,
    # 10 peer close==close, 11 peer close>close. No tolerance. No causality claim.
    # No imports, I/O, globals, mutation, exceptions or raw output. O(n) time O(1) space.
    if type(rows) is not list or len(rows) > 2048:
        return None

    maximum = (1 << 63) - 1
    side1 = [0] * 12
    side2 = [0] * 12

    for row in rows:
        if type(row) is not list or len(row) != 10:
            return None
        for value in row:
            if type(value) is not int or not 0 <= value <= maximum:
                return None

        side, born, died, opened, first_data, last_data, close, peer_close, tx, rx = row

        if side != 1 and side != 2:
            return None
        if not 0 < born < died:
            return None
        if tx == 0 and rx == 0:
            if first_data != 0 or last_data != 0:
                return None
        elif not 0 < first_data <= last_data:
            return None

        counts = side1 if side == 1 else side2

        if opened == 0:
            counts[0] += 1
        elif not born <= opened <= died:
            counts[1] += 1
        elif first_data == 0:
            counts[2] += 1
        elif first_data < opened:
            counts[3] += 1
        elif last_data > died:
            counts[4] += 1
        elif close != 0 and (close <= opened or close < last_data):
            counts[5] += 1
        else:
            counts[6] += 1
            if close > died:
                if peer_close == 0:
                    counts[7] += 1
                elif peer_close <= died:
                    counts[8] += 1
                elif peer_close < close:
                    counts[9] += 1
                elif peer_close == close:
                    counts[10] += 1
                else:
                    counts[11] += 1

    return (tuple(side1), tuple(side2))


def poll_coverage(windows,events):
    """Count events relative to query brackets. Overlap does not prove observation."""
    from bisect import bisect_right

    def valid(rows,limit,width):
        return type(rows) is list and len(rows)<=limit and all(
            type(r) is list and len(r)==width and all(type(v) is int for v in r)
            and r[0]<=3 and all(1<=v<2**63 for v in r) for r in rows)

    if not valid(windows,600,3) or not valid(events,1024,2):
        return None
    spans={job:([],[]) for job in (1,2,3)}
    for job,begin,end in windows:
        begins,ends=spans[job]
        if begin>end or len(begins)==200 or (ends and begin<ends[-1]):
            return None
        begins.append(begin)
        ends.append(end)
    totals=[0]*7
    for job,tick in events:
        begins,ends=spans[job]
        i=bisect_right(begins,tick)-1
        if not begins:
            kind=0
        elif i<0:
            kind=1
        elif tick<=ends[i]:
            kind=3
        elif i==len(begins)-1:
            kind=2
        else:
            gap=begins[i+1]-ends[i]
            kind=4 if gap<=10_000 else 5 if gap<=50_000 else 6
        totals[kind]+=1
    return tuple(totals)


def close_pairs(rows):
    """Service first, helper second. A missing record never becomes a timestamp."""
    if type(rows) is not list or len(rows)>1024:
        return None
    counts=[0]*16
    for r in rows:
        if type(r) is not list or len(r)!=10 or any(type(v) is not int for v in r):
            return None
        cell=0
        for born,end,opened,last,close in (r[:5],r[5:]):
            if not (1<=born<=opened<=last<=end<2**63 and born<end):
                return None
            if close!=0 and not last<=close<2**63:
                return None
            late=close-end
            status=0 if close==0 else 1 if late<=0 else 2 if late<=160_000 else 3
            cell=4*cell+status
        counts[cell]+=1
    return tuple(counts)


def valid_lane(lane,tick):
    def good(v):
        return type(v) is int and 0<v<2**63
    if type(lane) is not list or not 1<=len(lane)<=200 or not good(tick):
        return None
    prev_end=0
    for q in lane:
        if type(q) is not list or len(q)!=2 or not all(map(good,q)):
            return None
        if not prev_end<q[0]<=q[1]:
            return None
        prev_end=q[1]
    return True


def visibility_sweep(lane,tick):
    """Counterfactual only. One unknown integer snapshot per closed query."""
    if not valid_lane(lane,tick):
        return None
    codes=[]
    for d in (5000,20000,50000,160000):
        lo,hi=tick-d+1,tick-1
        if tick-d<lane[0][0] or tick>lane[-1][1]:
            codes.append(3)
        elif any(lo<=a and b<=hi for a,b in lane):
            codes.append(2)
        else:
            codes.append(int(any(a<=hi and b>=lo for a,b in lane)))
    return tuple(codes)


def span_bounds(lane,tick):
    """Hypothetical span if each query sampled once, anywhere in its bracket."""
    if not valid_lane(lane,tick):
        return None
    if len(lane)<2 or not lane[0][1]<=tick<=lane[-1][0]:
        return ()
    spans=[(max(c,tick)-min(b,tick),d-a)
           for (a,b),(c,d) in zip(lane,lane[1:]) if a<=tick<=d]
    return min(lo for lo,_ in spans),max(hi for _,hi in spans)


class EngineCounts(Counts):
    """Keep metadata only for the disposable broker, six parsers and its jobs."""
    def __init__(self,mem,*,inspect=False):
        super().__init__(mem)
        self.inspect=inspect
        self.attempts=AttemptLedger()
        self.refused=Counter()
        self.short=[[Counter() for _ in range(4)] for _ in range(2)]
        self.close_order={}
        self.opened_at={}
        self.closed_at={}
        self.data_bounds={}
        self.first={}
        self.sent_to={}
        self.links={}
        self.operations={}
        self.calibrations={8:{},9:{}}
        self.controls={}
        self.endpoints={}
        self.parser_events=0
        self.observed={}
        self.focus=inspect and len(mem)==FOCUS_SIZE
        self.missing_sides=0
        self.pair_summary=None
        self.missing_summary=None
        self.provisional=None
        self.sweep_summary=None
        self.coverage_summary=None
        self.span_summary=None
        self.pending_summary=None
        self.cancel_ticks={}
        self.clock_rows=[[],[]] if self.focus else [[],[],[]]
        self.poll_counts=Counter()
        self.teardown_summary=[]
        self.clock_summary=[]
        self.startup_summary=None
        self.time_summary=[]
        self.timing={'parser':[],'service':[],'helper':[]}
        self.timing_count=0
        self.timing_overflow=False

    def consume(self,event,version,stamp,raw,length=None,op_code=None):
        if event in (17,49):
            return  # PID-less failure events cannot be attributed.
        if len(raw)<4:
            self.faults['short record']+=1
            return
        pid=int.from_bytes(raw[:4],'little')
        if not pid:
            return
        for i in (0,19,1,*range(2,11 if self.inspect else 10),*range(20,ENGINE_END)):
            target,_,start,end=row(self.mem,i)
            if target==pid and start and start<=stamp<=(end or 2**64-1):
                break
        else:
            if not self.inspect:
                return
            for phase in range(len(self.clock_rows)):
                owner,start,end,_,_=PROBE.unpack_from(self.mem,probe_offset(phase))
                if owner and pid in (owner,row(self.mem,0)[0]) and start and start<=stamp<=(end or 2**64-1):
                    i=-1
                    break
            else:
                return
        if i in (0,19):
            return super().consume(event,version,stamp,raw,length,op_code)
        if i>=20 or 2<=i<8:
            lo,hi=self.observed.get(i,(stamp,stamp))
            self.observed[i]=(min(lo,stamp),max(hi,stamp))
            if self.inspect:
                if self.timing_count>=65536:
                    self.timing_overflow=True
                else:
                    role='parser' if i<8 else 'service' if row(self.mem,i)[1]>=ROOT_FLAG else 'helper'
                    code=event-16 if 26<=event<=34 else event
                    self.timing[role].append([pid,TIME_INDEX.get(code,5),stamp])
                    self.timing_count+=1
        if 2<=i<8:
            self.parser_events+=1
            return
        six=event in (*range(26,35),58,59)
        op=event-16 if six else event
        loop=bytes(15)+b'\1' if six else b'\x7f\0\0\1'
        pos=8+2*len(loop)
        if (version or op not in (10,11,12,13,14,15,16,18,42,43) or
                (op_code is not None and op_code!=op) or len(raw)<pos+4 or
                (length is not None and len(raw)!=min(length,44))):
            self.faults['unrecognized event']+=1
            return
        if raw[8:pos]!=loop*2 or op in (42,43):
            self.faults['non-loopback or UDP']+=1
            return
        dest,src=struct.unpack_from('!HH',raw,pos)
        a,b=sorted((dest,src))
        if not a or a==b or (len(self.links)>=1024 and (six,a,b) not in self.links):
            self.faults['invalid or excessive connections']+=1
            return
        if i==-1:
            length=int.from_bytes(raw[4:8],'little') if op in (10,11) else 0
            if not self.clock_event(pid,stamp,op,six,dest,src,length):
                self.faults['changed timing control']+=1
            return
        if i==10:
            pair=row(self.mem,10)[1]
            if six or sorted((pair>>16,pair&65535))!=[a,b] or op in (10,11,15):
                self.faults['unexpected refusal control traffic']+=1
            self.refused[op]+=1
            return
        if i in self.calibrations:
            if self.inspect and not six:
                for j in range(4):
                    local,remote=struct.unpack_from('<HH',self.mem,SHORT_BASE+16*(i-8)+4*j)
                    if (a,b)==tuple(sorted((local,remote))):
                        n=int.from_bytes(raw[4:8],'little') if op in (10,11) else 0
                        self.short[i-8][j][op,int(src==local),n]+=1
                        if self.focus and j<2 and op==13:
                            self.cancel_ticks[i-8,j]=stamp
                        return
            # Same process owns both sockets in this bidirectional TCP_INFO
            # self-test. One connection per family, outside every model job.
            flows=self.calibrations[i]
            if six not in flows:
                flows[six]=(a,b,Counter())
            low,high,sizes=flows[six]
            if (a,b)!=(low,high):
                self.faults['extra calibration flow']+=1
            if op in (10,11):
                sizes[op,int.from_bytes(raw[4:8],'little')]+=1
            if op in (10,11,12,15):
                n=int.from_bytes(raw[4:8],'little') if op in (10,11) else 0
                self.controls.setdefault((i,six),Counter())[op,n,dest,src]+=1
            return
        self.attempts.add(i,six,dest,src,op,int.from_bytes(raw[4:8],'little') if op in (10,11) else 0)
        sides=self.links.setdefault((six,a,b),{})
        side=((six,a,b),i)
        if op in (12,15):
            self.opened_at[side]=stamp
        if op==13:
            self.closed_at[side]=stamp
        if op in (10,11,12,15):
            self.endpoints.setdefault(((six,a,b),i,op),set()).add((dest,src))
        if self.inspect:
            key=(six,a,b)
            self.first[key]=min(stamp,self.first.get(key,stamp))
            if op==13:
                self.close_order.setdefault((key,i),set()).add((dest,src))
        totals=sides.setdefault(i,[0,0])
        self.operations.setdefault(((six,a,b),i),Counter())[op]+=1
        if op in (10,11):
            totals[op-10]+=int.from_bytes(raw[4:8],'little')
            first,last=self.data_bounds.get(side,(stamp,stamp))
            self.data_bounds[side]=(min(first,stamp),max(last,stamp))

    def orientation(self):
        """Learn the reporting side of each operation from known local transfers."""
        mapping={}
        for i in (8,9):
            for six in (False,True):
                client,server=struct.unpack_from('<HH',self.mem,16+8*(i-8)+4*six)
                records=self.controls.get((i,six),{})
                if not client or not server or client==server or sum(records.values())!=6:
                    return {}
                for op,n,owner in ((12,0,client),(15,0,server),(10,713,client),
                                   (11,713,server),(10,97,server),(11,97,client)):
                    pairs=[(a,b) for code,size,a,b in records if (code,size)==(op,n)]
                    if len(pairs)!=1 or set(pairs[0])!={client,server}:
                        return {}
                    index=pairs[0].index(owner)
                    if mapping.setdefault((six,op),index)!=index:
                        return {}
        return mapping

    def directional(self,key,initiator,responder,ports,orientation):
        if not orientation or not initiator or not responder or initiator==responder:
            return False
        for i,opening,local in ((initiator,12,ports[0]),(responder,15,ports[1])):
            ops=self.operations.get((key,i),Counter())
            if ops[opening]!=1 or ops[12]+ops[15]!=1:
                return False
            # Event time, not delivery order. Data can share a clock tick with
            # an endpoint transition but cannot precede or outlive that side.
            opened=self.opened_at.get((key,i))
            span=self.data_bounds.get((key,i))
            if opened is None or span is None or span[0]<opened:
                return False
            # A later successful exchange must not absorb an earlier orphan
            # close when the two endpoints happen to reuse the same ports.
            if ops[13]:
                closed=self.closed_at.get((key,i))
                if ops[13]!=1 or closed is None or closed<=opened or span[1]>closed:
                    return False
            for op in (opening,10,11):
                if not ops[op]:
                    continue
                pairs=self.endpoints.get((key,i,op),set())
                if len(pairs)!=1 or next(iter(pairs))[orientation[key[0],op]]!=local:
                    return False
        return True

    def timing_report(self,n):
        # Only events already attributed to a registered lab process enter this
        # bounded second calculation. Never print PID, port, time or payload.
        lives=[]
        for i in (*range(2,8),*range(20,20+n)):
            pid,born,exited,_,_=LIFE.unpack_from(self.mem,SIZE+i*LIFE.size)
            lives.append([pid,born,exited])
        self.time_summary.clear()
        ok=not self.timing_overflow
        for role,events in self.timing.items():
            bins=classify_lifetimes(lives,events)
            if bins is None:
                self.time_summary.append(role+' invalid')
                print('Timing records invalid',role)
                ok=False
                continue
            for op,counts in zip(TIME_OPS,bins):
                if any(counts[1:]):
                    self.time_summary.append(f'{role} {op} early {counts[1]} late {counts[2]} '
                        f'disputed {counts[3]+counts[4]} bins '+ '/'.join(map(str,counts[5:])))
                    print('Timing exception',role,op,'before/after/ambiguous/unknown',
                          '/'.join(map(str,counts[1:5])),'early/late bins',counts[5:8],counts[8:])
                    ok=False
        if self.timing_overflow:
            self.time_summary.append('overflow')
            print('Timing record capacity reached')
        return ok

    def clock_event(self,pid,stamp,op,six,dest,src,size):
        for phase in range(len(self.clock_rows)):
            control,start,end,_,_=PROBE.unpack_from(self.mem,probe_offset(phase))
            if not control or pid not in (control,row(self.mem,0)[0]) or not start<=stamp<=(end or 2**64-1):
                continue
            records=self.clock_rows[phase]
            if six or op not in TIME_INDEX or len(records)>=8:
                self.faults['unexpected timing control event']+=1
            else:
                records.append((pid,op,dest,src,size,stamp))
            return True
        return False

    def clock_report(self,local_index):
        self.clock_summary.clear()
        orientation=self.orientation()
        if local_index is None or not orientation:
            print('Clock control direction unavailable')
            return False
        used={row(self.mem,i)[0] for i in (1,*range(2,8),*range(20,20+self.mem[9]))}
        ok=True
        if self.focus and (self.mem[14] or any(PROBE.unpack_from(self.mem,probe_offset(2)))
                           or any(PROBE_PORTS.unpack_from(self.mem,PROBE_BASE+2*PROBE_PORTS.size))):
            self.clock_summary.append('unexpected stress record in startup mode')
            ok=False
        if self.mem[13]!=1:
            self.clock_summary.append('retained identities unconfirmed')
            ok=False
        # Audit raw process labels before aggregation. Never print identities or ticks.
        roster=[]
        for i in (*range(2,8),*range(20,20+self.mem[9])):
            owner,birth,death,_,_=LIFE.unpack_from(self.mem,SIZE+i*LIFE.size)
            # Missing or reversed worker records independently fail worker_audit.
            # Keep the original registered-label check even for those slots.
            if owner and 0<birth<death<2**63:
                roster.append([owner,birth,death])
        parent=row(self.mem,1)[0]
        labels=('same-owner','same-port','start-overlap','birth-before-start','bad-lifetime',
                'exit-after-end','end-overlap','label-earlier','label-later','label-overlap',
                'outside-phase','port-pair','unknown-owner','close-direction','other-direction','child-time')
        for phase,events in enumerate(self.clock_rows):
            pid,start,end,born,exited=PROBE.unpack_from(self.mem,probe_offset(phase))
            client,server=PROBE_PORTS.unpack_from(self.mem,PROBE_BASE+phase*PROBE_PORTS.size)
            lo=(row(self.mem,8)[3],row(self.mem,1)[3],
                PROBE.unpack_from(self.mem,probe_offset(1))[2])[phase]
            hi=(row(self.mem,1)[2],row(self.mem,9)[2] if self.focus else
                PROBE.unpack_from(self.mem,probe_offset(2))[1],
                row(self.mem,9)[2])[phase]
            reused=pid in used
            valid=(pid and pid not in used and 0<lo<=start<=born<exited<=end<=hi
                   and client and server and client!=server)
            used.add(pid)
            rows=[]
            times=[]
            ordered=[]
            for owner,op,dest,src,size,stamp in events:
                index=local_index if op==13 else orientation[False,op]
                ports=(dest,src)
                ordered.append([owner,op,ports[index],ports[1-index],stamp])
            audit=audit_probe([pid,parent,client,server,lo,start,born,exited,end,hi],roster,ordered)
            faults=({'invalid-input':1} if audit is None else
                    {name:n for name,n in zip(labels,audit) if n})
            if any(pid==PROBE.unpack_from(self.mem,probe_offset(j))[0] for j in range(3) if j!=phase):
                faults['same-control-label']=1
            if reused:
                faults['registered-label-reuse']=1
            if faults:
                valid=False
            for owner,op,dest,src,size,stamp in events:
                if {dest,src}!={client,server} or not start<=stamp<=end:
                    valid=False
                    break
                index=local_index if op==13 else orientation[False,op]
                side=1 if (dest,src)[index]==client else 2
                # The source of ownership is the process, independent of the
                # endpoint order learned from the other controls.
                if owner!=(pid if side==1 else row(self.mem,1)[0]):
                    valid=False
                rows.append([side,op,size,stamp])
                if owner==pid:
                    times.append([pid,TIME_INDEX[op],stamp])
            shape=probe_shape(rows)
            bins=classify_lifetimes([[pid,born,exited]],times)
            early=sum(c[1] for c in bins) if bins else None
            late=sum(c[2] for c in bins) if bins else None
            label=('before','after','delayed peer')[phase]
            if phase==2:
                mode={1:'eof',2:'reset'}.get(self.mem[14])
                label+=' '+(mode or 'unknown')
                if not mode:
                    valid=False
                    faults['missing-exit-result']=1
            if phase==2 and shape=='exact':
                peer_tick=next(t for side,op,_,t in rows if side==2 and op==13)
                # A reset can terminate both endpoints before the server code
                # explicitly closes its socket. Report the observed order.
                label+=(' event-after-exit' if peer_tick>exited else ' event-by-exit')
                child_tick=next(t for side,op,_,t in rows if side==1 and op==13)
                delta=child_tick-exited
                lag=('in-life' if delta<=0 else 'within-1ms' if delta<=10000 else
                     'within-16ms' if delta<=160000 else 'over-16ms')
                label+=' child-close '+lag
            self.clock_summary.append(f'{label} {shape} rows {len(events)} child {len(times)} '
                                      f'bound {bool(valid)} early {early} late {late} reasons {faults}')
            print('Clock control',label,shape,'bracket',bool(valid),
                  'early',early,'late',late)
            if not valid or len(times)!=4 or shape!='exact' or early!=0 or late!=0:
                ok=False
        return ok

    def pending_controls(self):
        # Only the known control tuples. A positive match tests sensitivity,
        # never the identity or intent of a real model connection.
        gaps=visible=timed=0
        for phase in (0,1):
            _,_,start,end=row(self.mem,8+phase)
            last=start
            for j in (0,1):
                offset=CANCEL_BASE+(2*phase+j)*CANCEL.size
                before,after,mask=CANCEL.unpack_from(self.mem,offset)
                tick=self.cancel_ticks.get((phase,j),0)
                timed+=int(0<last<=before<=tick<=after<=end and before<after)
                last=after
                if j==0:
                    gaps+=int(mask==0)
                else:
                    visible+=int(mask==2)
        self.pending_summary=f'between {gaps}/2 during {visible}/2 timed {timed}/4'
        return gaps==visible==2 and timed==4

    def short_results(self):
        """Check whether cancellation has an identifiable local endpoint order."""
        orders=set()
        orientation=self.orientation()
        ok=bool(orientation)
        for phase,group in enumerate(self.short):
            claimed=set()
            summary=[]
            for j,ops in enumerate(group):
                local,remote=struct.unpack_from('<HH',self.mem,SHORT_BASE+16*phase+4*j)
                key=tuple(sorted((local,remote)))
                if not local or local==remote or not remote or key in claimed:
                    ok=False
                claimed.add(key)
                counts=Counter()
                for (op,source,n),count in ops.items():
                    counts[op]+=count
                summary.append(dict(counts))
                if j<2:
                    if counts!=Counter({13:1}):
                        ok=False
                    else:
                        orders.add(next(iter(ops))[1])
                else:
                    if (set(counts)-{10,11,12,13,15} or counts[12]!=1 or counts[15]!=1
                            or counts[10]!=j-2 or counts[11]!=j-2
                            or counts[13]>2):
                        ok=False
                    if any(n!=1 for op,_,n in ops if op in (10,11)):
                        ok=False
                    # Orient control events independently of the lone close.
                    # Reverse the single-byte sender in the second phase.
                    for op,source,n in ops:
                        if op in (12,15,10,11) and orientation:
                            client_side=op==12 or (op==10 and not phase) or (op==11 and phase)
                            if source!=(orientation[False,op] ^ int(not client_side)):
                                ok=False
            print('Short controls',('before','after')[phase],'cancel 5ms/60ms, accepted 0/1 byte',summary)
        return orders.pop() if ok and len(orders)==1 else None

    def flow_rows(self):
        """One bounded observation per process and loopback port pair, no raw addresses."""
        rows=[]
        for key,sides in self.links.items():
            six,lo,hi=key
            for i,(tx,rx) in sides.items():
                if len(rows)>=4096:
                    return None
                side=(key,i)
                ops=self.operations.get(side,Counter())
                start=self.opened_at.get(side,0)
                stop=self.closed_at.get(side,0)
                first,last=self.data_bounds.get(side,(0,0))
                role=3
                if ops=={13:1}:
                    role=0
                elif (ops[12]+ops[15]==1 and ops[13]<=1 and
                      bool(ops[13])==bool(stop) and not set(ops)-{10,11,12,13,15,16,18}):
                    role=1 if ops[12] else 2
                rows.append([6 if six else 4,lo,hi,role,start,first,last,stop,tx,rx])
        return rows

    def census_check(self,expected_pairs,loss):
        # The signal includes consumer faults, not a count of packets dropped.
        # Evaluate separately from the original direction and ownership checks.
        rows=self.flow_rows()
        result=flow_census(rows,int(bool(loss)))
        if result is None:
            print('Flow cross-check invalid. Incomplete metadata.')
            return False
        empty=sum(1 for r in rows if r[3] in (1,2) and not (r[8] or r[9]))
        print('Flow cross-check pairs/close-only/other-orphans/ambiguous/bytes/time/loss-flag',
              '/'.join(map(str,result)),'empty connected sides',empty)
        return (result==(expected_pairs,0,0,0,0,0,0) and expected_pairs==len(self.links)
                and bool(expected_pairs) and not empty)

    def listener_samples(self,roots,valid):
        """Corroborate only controls and listener rows from the same job and lifetime."""
        if len(roots)!=3:
            return None
        slots={}
        for i in range(20,20+self.mem[9]):
            pid,group,_,_=row(self.mem,i)
            if not pid or pid in slots:
                return None
            slots[pid]=(i,group)
        found={}
        for job,(service_port,service) in enumerate(roots.items()):
            base=LISTEN_BASE+job*LISTEN_STRIDE
            first,last=LISTEN_CONTROL.unpack_from(self.mem,base)
            _,born,exited,_,_=LIFE.unpack_from(self.mem,SIZE+service*LIFE.size)
            if not (0<born<=first<=last<=exited):
                return None
            for pos in range(LISTEN_MAX):
                offset=base+LISTEN_CONTROL.size+pos*LISTEN_SAMPLE.size
                receipt=LISTEN_SAMPLE.unpack_from(self.mem,offset)
                if not any(receipt):
                    continue
                pid,port,prior,end,first,last=receipt
                helper,group=slots.get(pid,(None,None))
                if group!=service_port or not port or port in roots or port in found:
                    return None
                _,born,exited,_,_=LIFE.unpack_from(self.mem,SIZE+helper*LIFE.size)
                if not (0<born<=first<=last<=exited):
                    return None
                if (prior or end) and not born<=prior<=end<=first:
                    return None
                if not any(not key[0] and helper in self.links[key] and service in self.links[key]
                           and self.sent_to.get((key,service))=={port} for key in valid):
                    return None
                found[port]=(helper,prior,end,first,last)
        return found

    def close_timeline(self,number,at,helper,task_opens,refusal,listener):
        """Compare existing event times only. A later responder cannot identify a prior close."""
        _,born,_,_,_=LIFE.unpack_from(self.mem,SIZE+helper*LIFE.size)
        relation='before' if at<born else 'after' if at>born else 'tied with'
        # Broker connect events establish connection order, not when a model
        # read the request. Keep ties explicit and never log raw times or IDs.
        order=(sum(t<at for t in task_opens),sum(t==at for t in task_opens),
               sum(t>at for t in task_opens))
        print('Close timing service',number,relation,'later helper creation',
              'broker task opens before/tied/after',order,'refusal counts match',refusal,
              'listener state unknown')
        if listener is None or listener[0]!=helper:
            label='no matching sample'
        else:
            _,prior,end,first,last=listener
            if last<at:
                label='seen before close'
            elif first<=at:
                label='close overlaps first positive poll'
            elif at<prior:
                label='absent in a poll after close, seen later'
            elif prior and at<=end:
                label='close overlaps preceding negative poll'
            elif prior:
                label='close between negative and positive polls'
            else:
                label='first seen after close, no earlier poll'
        print('Helper LISTEN service',number,label,'(snapshots only)')

    def teardown_report(self,roots,helpers,local_index):
        # Additional facts about already paired local traffic only. Keep all
        # events in the strict lifetime and unmatched ledgers independently.
        groups={slot:n for n,slot in enumerate(roots.values(),1)}
        self.teardown_summary.clear()
        if local_index is None:
            self.teardown_summary.append('withheld without calibrated close direction')
            return
        records=[]
        incomplete=Counter()
        delayed=Counter()
        for key in helpers:
            sides=self.links[key]
            owners=groups.keys() & sides.keys()
            if key[0] or len(owners)!=1:
                incomplete['uncalibrated-pair']+=1
                continue
            service=next(iter(owners))
            helper=next(slot for slot in sides if slot!=service)
            targets=self.sent_to.get((key,service),set())
            if len(targets)!=1:
                incomplete['ambiguous-target']+=1
                continue
            target=next(iter(targets))
            for role,slot,peer in ((1,service,helper),(2,helper,service)):
                pid,born,died,_,_=LIFE.unpack_from(self.mem,SIZE+slot*LIFE.size)
                if pid!=row(self.mem,slot)[0] or not 0<born<died:
                    incomplete['invalid-owner']+=1
                    continue
                side=(key,slot)
                opened=self.opened_at.get(side,0)
                first,last=self.data_bounds.get(side,(0,0))
                closed=self.closed_at.get(side,0)
                other=self.closed_at.get((key,peer),0)
                if not closed:
                    incomplete['no-close-record']+=1
                for endpoint in (slot,peer):
                    order=self.close_order.get((key,endpoint),set())
                    if self.closed_at.get((key,endpoint)) and (
                            len(order)!=1 or next(iter(order))[local_index if endpoint==helper else 1-local_index]!=target):
                        incomplete['unbound-close-side']+=1
                        break
                else:
                    records.append([role,born,died,opened,first,last,closed,other,*sides[slot]])
                    if closed>died:
                        label=('service' if role==1 else 'helper')+' job '+str(groups[service])
                        state=('open-outside' if not born<=opened<=died else
                               'data-outside' if not opened<=first<=last<=died else 'open-and-data-inside')
                        delayed[label+' '+state]+=1
        result=audit_teardown(records)
        if result is None:
            self.teardown_summary.append('invalid paired metadata')
            return
        names=('open-missing','open-outside','empty','before-open','after-exit-data','bad-close',
               'other','peer-missing','peer-by-exit','peer-earlier','peer-tied','peer-later')
        for role,counts in zip(('service','helper'),result):
            exceptions={name:n for i,(name,n) in enumerate(zip(names,counts)) if i!=6 and n}
            if exceptions:
                self.teardown_summary.append(f'{role} {exceptions}')
        self.teardown_summary.append(f'paired sides checked {len(records)} of {2*len(helpers)} '
                                     f'late {dict(delayed)} gaps {dict(incomplete)}')

    def startup_report(self,roots,valid,bad,listeners,local_index,attempts):
        """Join by observed remote port only. Never count a later listener as proof of a cause."""
        jobs={slot:j for j,slot in enumerate(roots.values(),1)}
        by_group={port:jobs[slot] for port,slot in roots.items()}
        closes=[]
        for key in bad:
            service=next(iter(self.links[key]))
            order=self.close_order.get((key,service),set())
            if len(order)!=1 or any(self.links[key][service]):
                return
            remote=next(iter(order))[1-local_index]
            tick=self.closed_at.get((key,service))
            seen=attempts.get(key)
            if tick is None or (seen and (seen[0]!=service or seen[1]!=remote or seen[3]>tick)):
                return
            closes.append([jobs[service],remote,tick])
        exchanges=[]
        for key in valid:
            if key[0]:
                continue  # cancellation controls cover only IPv4
            services=jobs.keys() & self.links[key].keys()
            if len(services)!=1:
                return
            service=next(iter(services))
            helper=next(i for i in self.links[key] if i!=service)
            targets=self.sent_to.get((key,service),set())
            if len(targets)!=1:
                return
            exchanges.append([jobs[service],next(iter(targets)),helper,
                              self.opened_at.get((key,service),0)])
        samples=[]
        for target,(helper,prior,end,first,last) in listeners.items():
            _,born,died,_,_=LIFE.unpack_from(self.mem,SIZE+helper*LIFE.size)
            samples.append([by_group.get(row(self.mem,helper)[1]),target,helper,
                            born,prior,end,first,last,died])
        counts=compare_startup(closes,exchanges,samples)
        if counts is None or sum(counts)!=len(bad):
            return
        names=('duplicate-close','shared-target','no-exchange','multiple-helpers','no-listener-sample',
               'ambiguous-sample','lifetime-conflict','after-or-tied-open','before-helper-birth',
               'after-or-tied-positive-poll','before-negative-poll','poll-gap-or-no-prior')
        bins={name:n for name,n in zip(names,counts) if n}
        self.startup_summary=f'{bins} (snapshots only, cause unknown)'

    def startup_coverage(self,roots,bad,task_keys):
        """Join only independently checked job slots to the matched first chat."""
        if len(roots)!=3:
            return None
        windows=[]
        jobs={slot:j for j,slot in enumerate(roots.values(),1)}
        for slot,job in jobs.items():
            opens=[self.opened_at.get((k,1),0) for k in task_keys if slot in self.links[k]]
            if len(opens)!=(0,3,1)[job-1] or not all(opens):
                return None
            owner,born,died,_,_=LIFE.unpack_from(self.mem,SIZE+slot*LIFE.size)
            pid,_,start,stop=row(self.mem,slot)
            if pid!=owner or not pid:
                return None
            prev=0
            for j in range(FOCUS_POLLS):
                a,b=POLL.unpack_from(self.mem,focus_offset(job,j))
                if not opens:
                    if a or b:
                        return None
                    continue
                if not (max(start,born,min(opens))<=a<=b<=min(stop,died) and prev<a):
                    return None
                prev=b
                windows.append([job,a,b])
        events=[]
        for key in bad:
            slot=next(iter(self.links[key]))
            tick=self.closed_at.get((key,slot))
            if not tick or any(self.links[key][slot]):
                return None
            events.append([jobs[slot],tick])
        counts=poll_coverage(windows,events)
        if counts is None or sum(counts)!=len(events) or counts[0]:
            return None
        names=('missing','before','after','during-query','gap<=1ms','gap<=5ms','gap>5ms')
        spans=Counter()
        sweep=[Counter() for _ in range(4)]
        def bucket(n):
            return '<=1ms' if n<=10000 else '1-5ms' if n<=50000 else '>5ms'
        for job,tick in events:
            lane=[[a,b] for j,a,b in windows if j==job]
            interval=span_bounds(lane,tick)
            codes=visibility_sweep(lane,tick)
            if codes is None:
                return None
            for counts_by_code,code in zip(sweep,codes):
                counts_by_code[code]+=1
            if interval is None:
                return None
            if interval:
                lo,hi=interval
                spans[bucket(lo)+' to '+bucket(hi)]+=1
            else:
                spans['bracket not guaranteed']+=1
        self.sweep_summary=tuple(tuple(c[i] for i in range(4)) for c in sweep)
        self.span_summary=dict(sorted(spans.items()))
        return {name:n for name,n in zip(names,counts) if n}

    def pair_inventory(self,roots,valid,bad,local_index):
        """Keep both endpoint records on the same observed key. Never re-pair."""
        if local_index is None or not valid:
            return None
        rows=[]
        missing=[]
        late=Counter()
        for key in valid:
            owners=set(roots.values()) & self.links[key].keys()
            if key[0] or len(owners)!=1 or len(self.links[key])!=2:
                return None
            service=next(iter(owners))
            helper=next(i for i in self.links[key] if i!=service)
            destinations=self.sent_to.get((key,service),set())
            if len(destinations)!=1:
                return None
            target=next(iter(destinations))
            pair=[]
            for slot in (service,helper):
                side=key,slot
                pid,born,end,_,_=LIFE.unpack_from(self.mem,SIZE+slot*LIFE.size)
                opened=self.opened_at.get(side,0)
                first,last=self.data_bounds.get(side,(0,0))
                closed=self.closed_at.get(side,0)
                if pid!=row(self.mem,slot)[0] or not born<=opened<=first<=last<=end:
                    return None
                order=self.close_order.get(side,set())
                if closed:
                    if (len(order)!=1 or self.operations[side][13]!=1 or
                            next(iter(order))[local_index if slot==helper else 1-local_index]!=target):
                        return None
                    if closed>end and slot==helper:
                        late[pid,closed]+=1
                elif order or self.operations[side][13]:
                    return None
                else:
                    missing.append((service,slot,target,last))
                pair.extend((born,end,opened,last,closed))
            rows.append(pair)
        counts=close_pairs(rows)
        if counts is None or sum(counts)!=len(valid):
            return None
        labels=('absent','in-life','late<=16ms','late>16ms')
        self.missing_sides=len(missing)
        self.pair_summary={labels[i//4]+'/'+labels[i%4]:n for i,n in enumerate(counts) if n}
        # Only compare the already-separated sides. A shared destination
        # never justifies filling in a missing local port or process.
        relations=Counter()
        for key in bad:
            slot=next(iter(self.links[key]))
            order=self.close_order.get((key,slot),set())
            tick=self.closed_at.get((key,slot))
            if not tick or len(order)!=1:
                return None
            target=next(iter(order))[1-local_index]
            for service,owner,port,last in missing:
                relation=('different-job' if service!=slot else
                          'different-owner' if slot!=owner else
                          'different-target' if port!=target else
                          'before-last-data' if tick<last else
                          'different-tuple-after-or-tied')
                relations[relation]+=1
        self.missing_summary=dict(sorted(relations.items()))
        return late

    def only_paired_late(self,late):
        """Recheck every registered identity and every event without changing the verdict."""
        n=self.mem[9]
        if not late or self.timing_overflow:
            return False
        _,faults=worker_audit(self.mem,n,lifetimes=True)
        if faults:
            return False
        lives={}
        for slot in (*range(2,8),*range(20,20+n)):
            pid,born,end,_,_=LIFE.unpack_from(self.mem,SIZE+slot*LIFE.size)
            lives[pid]=(born,end)
        actual=Counter()
        for role,events in self.timing.items():
            for pid,op,tick in events:
                if pid not in lives or tick<lives[pid][0]:
                    return False
                if tick>lives[pid][1]:
                    if role!='helper' or op!=TIME_INDEX[13]:
                        return False
                    actual[pid,tick]+=1
        return actual==late

    def inspect_closes(self,roots,valid,bad,*,intact,task_keys,replay=False):
        # Diagnostic correlation never makes an unmatched connection pass.
        self.startup_summary=None
        self.missing_sides=0
        self.pair_summary=None
        self.missing_summary=None
        self.provisional=None
        self.sweep_summary=None
        self.coverage_summary=None
        self.span_summary=None
        self.pending_summary=None
        self.poll_counts.clear()
        pid,pair,start,end=row(self.mem,10)
        ok=(pid==row(self.mem,1)[0] and row(self.mem,0)[3]<=start<end<=row(self.mem,8)[2]
            and (pair>>16)>0 and (pair&65535)>0 and (pair>>16)!=(pair&65535)
            and self.mem[11]==1 and not self.mem[12]
            and self.refused[13]==1 and set(self.refused)<={13,16})
        print('Bound refusal operations',dict(self.refused),'sampler faults',self.mem[12])
        if (intact or replay) and ok:
            listeners=self.listener_samples(roots,valid)
            if listeners is None:
                print('Listener controls or helper attribution incomplete')
                ok=False
            else:
                print('Service listener controls 3 of 3, matched helper listeners',len(listeners))
        local_index=self.short_results()
        if self.focus and not self.pending_controls():
            self.poll_counts['pending-control']+=1
            ok=False
        if not self.clock_report(local_index):
            ok=False
        if local_index is None:
            print('Short cancellation signature inconclusive')
            ok=False
        self.teardown_report(roots,valid,local_index)
        attempts={}
        for j in range(11,19):
            target,ports,begin,last=row(self.mem,j)
            poll_start,poll_end=POLL.unpack_from(self.mem,poll_offset(j))
            if not any((target,ports,begin,last,poll_start,poll_end)):
                continue
            if not 0<begin<=poll_start<=poll_end==last:
                self.poll_counts['invalid-lookup-window']+=1
                ok=False
                continue
            src,dest=ports>>16,ports&65535
            key=(False,*sorted((src,dest)))
            found=[i for i in roots.values() if row(self.mem,i)[0]==target]
            if (len(found)!=1 or not src or not dest or src==dest or key in attempts
                    or not row(self.mem,found[0])[2]<=begin<=last<=row(self.mem,found[0])[3]):
                self.poll_counts["identity-or-duplicate"]+=1
                ok=False
                continue
            service=found[0]
            attempts[key]=(service,dest,begin,last)
            _,born,exited,_,_=LIFE.unpack_from(self.mem,SIZE+service*LIFE.size)
            if not born<=begin<=last<=exited or service not in self.links.get(key,{}):
                self.poll_counts['outside-life' if not born<=begin<=last<=exited else 'missing-side']+=1
                ok=False
                continue
            # A SYN_SENT sample cannot be covered by the server side of an HTTP
            # exchange or by an earlier completed use of the same port pair.
            # The socket poll may lag the event, so a conflict is inconclusive.
            if key in valid:
                opened=self.opened_at.get((key,service),0)
                if self.operations[key,service][12]!=1 or self.sent_to.get((key,service))!={dest}:
                    self.poll_counts['wrong-direction']+=1
                    ok=False
                elif last>opened:
                    self.poll_counts['lookup-overlaps-open' if poll_start<=opened else 'lookup-after-open']+=1
                    ok=False
                else:
                    self.poll_counts['by-open']+=1
            elif key not in bad or self.sent_to.get((key,service),{dest})!={dest}:
                self.poll_counts['wrong-peer']+=1
                ok=False
            else:
                self.poll_counts['unmatched-side']+=1
        print('Sampled service attempts',len(attempts),'absent from events',len(attempts.keys()-self.links.keys()))
        # Exclude mixed cases such as an extra unmatched helper exchange.
        # Only a sole service-side, data-free IPv4 close is comparable here.
        for key in bad:
            sides=self.links[key]
            if (key[0] or len(sides)!=1 or next(iter(sides)) not in roots.values()
                    or self.operations[key,next(iter(sides))]!=Counter({13:1})):
                intact=replay=False
                break
        if self.focus and (intact or replay) and ok:
            late=self.pair_inventory(roots,valid,bad,local_index)
            if late is None:
                self.poll_counts['invalid-pair-inventory']+=1
                ok=False
            elif replay and bad and self.only_paired_late(late):
                # Report wall-clock placement only, under separate names.
                # Do not run startup_report, assign a helper or change a verdict.
                placement=self.startup_coverage(roots,bad,task_keys)
                if placement is not None:
                    self.provisional=(placement,self.span_summary,self.sweep_summary)
                self.span_summary=self.sweep_summary=None
        if self.focus and intact and ok:
            self.coverage_summary=self.startup_coverage(roots,bad,task_keys)
            if self.coverage_summary is None:
                ok=False
                self.poll_counts['invalid-startup-coverage']+=1
        if not intact or not ok:
            print('Close comparison withheld. Controls, attribution or traffic coverage incomplete.')
        elif bad:
            self.startup_report(roots,valid,bad,listeners,local_index,attempts)
        for key in sorted(bad)[:12]:
            sides=self.links[key]
            if len(sides)!=1 or next(iter(sides)) not in roots.values():
                continue
            i=next(iter(sides))
            at=self.first[key]
            _,_,begin,end=row(self.mem,i)
            sig=self.operations[key,i]
            seen=attempts.get(key)
            pending=bool(seen and seen[0]==i and seen[2]<=at and seen[3]<=at)
            linked=[k for k in valid if i in self.links[k] and key[0]==k[0] and
                    self.sent_to.get((k,i),set()) & set(key[1:])]
            subsequent=[k for k in linked if self.first[k]>at]
            exact=bool(pending and any(self.sent_to[k,i]=={seen[1]} for k in subsequent))
            order=self.close_order.get((key,i),set())
            # Short cancellation controls calibrate IPv4 only. Do not present
            # correlations as usable evidence when independent checks failed.
            if intact and ok and local_index is not None and len(order)==1:
                remote=next(iter(order))[1-local_index]
                matching=[k for k in linked if self.sent_to[k,i]=={remote}]
                other_owner=any(j!=i and k[0]==key[0] and remote in self.sent_to.get((k,j),set())
                                for k in valid for j in roots.values())
                before=bool(matching and at<min(self.first[k] for k in matching))
                responders={j for k in matching for j in self.links[k] if j!=i}
                compatible=bool(before and not other_owner and len(responders)==1
                                and (not seen or (pending and seen[1]==remote)))
                number=list(roots.values()).index(i)+1
                print('Service',number,'cancel-like',compatible,
                      'same target exchanges',len(matching),'before first',before,
                      'other service sharing target',other_owner,'matching helpers',len(responders),
                      'cause unconfirmed')
                if compatible:
                    openings=[self.opened_at[k,1] for k in task_keys if i in self.links[k]]
                    self.close_timeline(number,at,next(iter(responders)),openings,sig==self.refused,
                                        listeners.get(remote))
            print('Single side service',list(roots.values()).index(i)+1,
                  'ms from launch/to exit', (at-begin)//10000,(end-at)//10000,
                  'refusal pattern',bool(self.refused and sig==self.refused),
                  'sampled connecting',pending,'later helper matches',len(subsequent),
                  'sampled destination confirmed later',exact)
        return ok

    def verdict(self,loss,*,full=True):
        mem=self.mem
        problems=list(self.faults)
        if loss:
            problems.append('trace loss')
        pid,_,start,end=row(mem,1)
        if not pid or not 0<start<end:
            problems.append('broker interval')
        for i in (0,19):
            target,_,first,last=row(mem,i)
            if (target!=pid or not 0<first<last or (last>start if i==0 else first<end)
                    or not all(self.counts[i][p+s]==3 for p in ('tcp4','tcp6','udp4','udp6')
                               for s in ('','-rx'))):
                problems.append(LABELS[i])
        if full:
            orientation=self.orientation()
            print('Endpoint calibration', 'verified' if orientation else 'incomplete')
            if not orientation:
                problems.append('endpoint calibration')
            elif self.inspect:
                for (key,i,op),pairs in self.endpoints.items():
                    if op==10:
                        self.sent_to[key,i]={p[1-orientation[key[0],op]] for p in pairs}
            want=Counter((op,n) for op in (10,11) for n in (713,97))
            calibrated=0
            for i,flows in self.calibrations.items():
                target,_,first,last=row(mem,i)
                lower,upper=(row(mem,0)[3],start) if i==8 else (end,row(mem,19)[2])
                if target!=pid or not lower<=first<last<=upper:
                    problems.append('calibration interval')
                calibrated+=sum(sizes==want for _,_,sizes in flows.values())
            print('Separate TCP counter controls',calibrated,'of 4')
            if calibrated!=4:
                problems.append('TCP counter controls')
        n=mem[9]
        if not 2<=n<=ENGINE_END-20:
            return problems+['process count']
        workers={}
        roots={}
        detail=Counter()
        checked,identity=worker_audit(mem,n,lifetimes=self.inspect,observed=self.observed,detail=detail)
        timing_ok=not self.inspect or self.timing_report(n)
        if identity or not timing_ok:
            problems.append('worker identity or timing')
        for i in (*range(2,8),*range(20,20+n)):
            target,value,first,last=row(mem,i)
            if i>=20:
                port=value%ROOT_FLAG
                if not port or port==11434 or value>=ROOT_FLAG*2:
                    problems.append('invalid service port')
                workers[i]=port
                if value>=ROOT_FLAG:
                    if port in roots:
                        problems.append('reused service port')
                    roots[port]=i
        if self.parser_events:
            problems.append('parser traffic')
        expected={}
        sizes={}
        kinds={}
        ports={}
        waiting=set()
        ready=set()
        tasks=Counter()
        if mem[10]>ENGINE_CAPACITY:
            return problems+['excessive HTTP records']
        for j in range(mem[10]):
            peer,port,size,reply,mode=ENGINE_PEER.unpack_from(mem,ENGINE_BASE+j*ENGINE_PEER.size)
            key=(False,*sorted((peer,port)))
            if (not size or not peer or peer==port or key in expected
                    or mode not in (NORMAL,EXPIRED,READY,CHAT) or (not reply)!=(mode==EXPIRED)):
                problems.append('invalid HTTP record')
            if mode==EXPIRED:
                if port in ready:
                    problems.append('timeout after ready')
                waiting.add(port)
            elif mode==READY:
                waiting.discard(port)
                ready.add(port)
            elif full and port not in ready:
                problems.append('request before service ready')
            if mode==CHAT:
                tasks[port]+=1
            expected[key]=roots.get(port)
            ports[key]=(peer,port)
            sizes[key]=[size,reply]
            kinds[key]={NORMAL:'other HTTP',EXPIRED:'timeout',READY:'status',CHAT:'task'}.get(mode,'invalid')
        if waiting:
            problems.append('unresolved readiness probe')
        if (not expected or len(expected)!=mem[10] or set(expected.values())!=set(roots.values())
                or set(workers.values())!=set(roots)):
            problems.append('service inventory')
        matched=set()
        paired=set()
        internal=unknown=0
        reasons=Counter()
        bad=set()
        helpers=set()
        for key,sides in self.links.items():
            bad.add(key)
            if len(sides)!=2:
                role=('broker' if 1 in sides else 'service' if set(sides)&set(roots.values()) else 'helper')
                reasons[(role,'one side' if len(sides)==1 else 'multiple sides',
                         'has data' if any(sum(x) for x in sides.values()) else 'no data')]+=1
                unknown+=1
                continue
            (left,x),(right,y)=sides.items()
            if x!=y[::-1]:
                reasons['byte mismatch']+=1
                unknown+=1
            elif 1 in sides and expected.get(key) in sides:
                if sides[1]!=sizes[key]:
                    reasons['length differs from broker']+=1
                    unknown+=1
                elif full and not self.directional(key,1,expected[key],ports[key],orientation):
                    reasons['HTTP opening or direction']+=1
                    unknown+=1
                else:
                    matched.add(key)
                    bad.remove(key)
            elif (min(x)>0 and key not in expected and left in workers and right in workers
                  and workers[left]==workers[right] and roots.get(workers[left]) in sides):
                service=roots[workers[left]]
                helper=right if service==left else left
                if full and not any(self.directional(key,service,helper,order,orientation)
                                    for order in (key[1:],key[1:][::-1])):
                    reasons['helper opening or direction']+=1
                    unknown+=1
                    continue
                internal+=1
                paired.add(workers[left])
                helpers.add(key)
                bad.remove(key)
            else:
                reasons['wrong peer']+=1
                unknown+=1
        print('Engine processes',n,'parser events',self.parser_events,'event faults',dict(self.faults))
        print('Matched HTTP connections',len(matched),'of',len(expected),
              'service/helper pairs',internal,'unmatched',unknown)
        print('HTTP matched/expected', {kind:f'{sum(k in matched and kinds[k]==kind for k in expected)}/{total}'
              for kind,total in Counter(kinds.values()).items()})
        if full:
            # The first service handles inspection only. The next handles allow,
            # late and cut. The last gets one newly approved task.
            pattern=[tasks[p] for p in roots]
            print('Task requests by service',pattern,'active services with helper pairs',len(paired & tasks.keys()))
            if pattern!=[0,3,1] or ready!=set(roots):
                problems.append('task inventory or readiness')
            if tasks.keys()-paired:
                problems.append('missing helper traffic for active service')
        if self.inspect:
            intact=bool(full and not problems and matched==expected.keys() and internal)
            chat={k for k in matched if kinds[k]=='task'}
            replay=False
            if (self.focus and full and not loss and not self.faults and not timing_ok
                    and problems==['worker identity or timing'] and internal and bad
                    and set(identity)=={'helper event outside OS lifetime'} and matched==expected.keys()):
                http=(len(matched),0,0,0,0,0)
                replay=(self.attempts.report(mem,roots,workers,orientation)==
                        (http,http,(internal,0,0,0,0,0),len(bad),0,0)
                        and flow_census(self.flow_rows(),0)==(len(matched)+internal,len(bad),0,0,0,0,0))
            if not self.inspect_closes(roots,helpers,bad,intact=intact,task_keys=chat,replay=replay):
                problems.append('inspection timing or socket coverage')
            if self.focus and self.missing_sides:
                problems.append('missing paired close records')
        if unknown or not internal or matched!=expected.keys():
            print('Flow diagnostics',dict(reasons),'missing HTTP',len(expected)-len(matched))
            # Only lab roles and counts. Never print addresses, ports or PIDs.
            jobs={port:j for j,port in enumerate(roots,1)}
            def role(i):
                if i==1:
                    return 'broker'
                who='service' if i in roots.values() else 'helper'
                return who+str(jobs.get(workers.get(i),'?'))
            samples=Counter()
            for key in bad | (expected.keys()-matched):
                ops=tuple((role(i),tx,rx,tuple(sorted(self.operations.get((key,i),{}).items())))
                          for i,(tx,rx) in sorted(self.links.get(key,{}).items()))
                samples[(kinds.get(key,'unlisted'),tuple(sizes.get(key,())),ops)]+=1
            print('Unmatched groups',len(samples),'(count, type, expected, role/tx/rx/operations)')
            for (kind,size,ops),count in samples.most_common(12):
                print(count,kind,size,*ops)
            problems.append('unpaired or missing traffic')
        if (full and not self.census_check(len(matched)+internal,loss)
                and 'unpaired or missing traffic' not in problems):
            problems.append('flow cross-check')
        if full and not self.attempts.check(mem,roots,workers,orientation,internal) and not problems:
            problems.append('attempt comparison')
        print('Worker identity issues',dict(identity),'OS lifetime checks',dict(checked))
        if detail:
            print('Worker timing detail (rows and disputed pairs by role)',dict(detail))
        if self.inspect:
            print('Timing check summary (100 ns ticks, no tolerance)')
            for line in self.clock_summary or ['direction unavailable']:
                print('Control',line)
            print('Socket lookups',dict(self.poll_counts))
            print('Startup comparison',self.startup_summary or 'withheld')
            if self.focus:
                print('Startup close placement (query timing only)',
                      'withheld' if self.coverage_summary is None else self.coverage_summary)
                print('Modelled spacing (one snapshot per query assumed)',
                      'withheld' if self.span_summary is None else self.span_summary)
                print('Pending controls (before+after)',self.pending_summary or 'withheld')
                print('Paired closes service/helper',self.pair_summary or 'withheld')
                if self.missing_summary:
                    print('Comparisons to missing sides (no reassignment)',self.missing_summary)
                sweep=self.sweep_summary
                if self.provisional is not None:
                    placement,spacing,sweep=self.provisional
                    print('Provisional timestamps only, helper timing FAILED',placement,spacing)
                if sweep and unknown:
                    print('If pending until close, one sample/query: miss/possible/forced/outside')
                    print(' '.join(f'{ms}ms='+('/'.join(map(str,bins)))
                                   for ms,bins in zip(('0.5',2,5,16),sweep)))
            for line in self.teardown_summary:
                print('Paired timing (diagnostic only)',line)
            for line in self.time_summary or ['no observed lifetime exceptions']:
                print('Worker',line)
            print('Trace loss or consumer error',bool(loss),'matched HTTP',len(matched),'of',len(expected),
                  'helper pairs',internal,'unresolved',unknown)
            if identity or not timing_ok or loss or self.faults or 'inspection timing or socket coverage' in problems:
                print('Provisional counts only. Attribution incomplete.')
        return problems


def destination(first,second,stamp):
    # A delayed callback belongs to the arm that was running at event time.
    if second is not None:
        switch=row(second.mem,0)[2]
        if switch and stamp>=switch:
            return second
    return first


def ordered(first,second):
    return (first[:8]==second[:8]==b'MERIT-E1' and first[8]==second[8]==3
            and first[11]==0 and second[11]==1
            and 0<row(first,19)[3]<row(second,0)[2])


def observe(mem,engine=False,second=None,*,inspect=False,assignments=False):
    layout()
    require(mem[:8]==b'MERIT-E1' and mem[8]==1, 'Start non-admin lab first')
    require(second is None or (engine and not any(second)), 'Invalid comparison start')
    require(c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin(), 'Separate observer requires admin')
    dll = c.WinDLL('advapi32.dll', winmode=0x800)
    def api(name, result, *args):
        f = getattr(dll,name)
        f.argtypes, f.restype = args, result
        return f
    start = api('StartTraceW', U, P,W,P)
    enable = api('EnableTraceEx2', U, Q,P,U,c.c_ubyte,Q,Q,U,P)
    stop = api('ControlTraceW', U, Q,W,P,U)
    open_log = api('OpenTraceW', Q,P)
    process = api('ProcessTrace', U,P,U,P,P)
    close = api('CloseTrace', U,Q)
    counts = AssignmentCounts(mem) if assignments else EngineCounts(mem,inspect=inspect) if engine else Counts(mem)
    other = EngineCounts(second) if second is not None else None

    @CALLBACK
    def event(ptr):
        try:
            r = Record.from_address(ptr)
            if bytes(r.header[24:40]) != NET:
                return
            eid, version = struct.unpack_from('<HB',r.header,40)
            timestamp = struct.unpack_from('<Q',r.header,16)[0]
            target=destination(counts,other,timestamp)
            target.consume(eid, version, timestamp, network_fields(r),r.length,r.header[45])
        except BaseException:
            counts.faults['callback'] += 1
            if other is not None:
                other.faults['callback'] += 1

    name = 'MERIT-E1-' + uuid.uuid4().hex
    props = Properties(size=c.sizeof(Properties), clock=2, flags=0x20000, buffer=64,
                       mode=0x100, flush=1, nameoffset=Properties.name.offset)
    log = Log(logger=name,mode=0x10000100,event_cb=event)
    session = Q()
    handle = None
    worker = None
    statuses = []
    err = start(ref(session),name,ref(props))
    require(not err, f'StartTrace error {err}')
    try:
        handle = Q(open_log(ref(log)))
        require(handle.value != 2**64-1, 'Cannot open realtime consumer')
        worker = threading.Thread(target=lambda: statuses.append(process(ref(handle),1,None,None)),
                                  daemon=True)
        worker.start()
        err = enable(session,NET,1,5,0x30,0,5000,None)
        require(not err, f'Enable error {err}')
        print('Observer ready. Press Enter in the normal lab now.', flush=True)
        deadline = time.monotonic()+(720 if assignments else 420 if engine else 210)
        while ((mem[8] in (1,2) or (second is not None and mem[8]==3 and second[8] in (0,1,2)))
               and worker.is_alive() and time.monotonic()<deadline):
            time.sleep(.1)
        require(mem[8]==3 and worker.is_alive() and (second is None or ordered(mem,second)),
                'Lab failed, observer ended, intervals invalid or timed out')
        time.sleep(1.5)
    finally:
        err = stop(session,None,ref(props),1)
        if worker and worker.is_alive():
            worker.join(5)
        if handle and handle.value!=2**64-1:
            close(handle)
        if err:
            print('Check temporary session',name,'stop error',err)
        else:
            print('Temporary event trace stopped.')
    loss = (props.lost, props.loglost, props.realtimelost, log.lost)
    print('Lost events/buffers',loss,'consumer',statuses)
    print('Control formats (id, version, operation, length, IPv6 loopback)',dict(counts.formats))
    lost=any(loss) or err or statuses!=[0]
    if other is not None:
        failed=[]
        for label,arm in [('A / standard',counts),('B / patient',other)]:
            print(label)
            issues=arm.verdict(lost)
            print(label,'INCOMPLETE '+str(issues) if issues else 'PASS')
            if issues:
                failed.append(label)
        if failed:
            raise SystemExit('Network evidence incomplete for '+str(failed))
        print('Both Qwen arms passed all flow and control checks.')
        return
    issues = counts.verdict(lost)
    if issues:
        raise SystemExit('Network evidence incomplete: '+str(issues))
    if assignments:
        print('PASS: 10 client/relay pairs and 10 quiet probes. Worker network events only.')
    elif engine:
        print('PASS: observed Qwen TCP flows matched. IPv4 and IPv6 controls verified.')
    else:
        print('PASS: 8 handoffs, 14 parser windows, 46 broker/service exchanges. IPv4 and IPv6 loopback verified.')


if __name__=='__main__':
    if sys.argv[1:]==['--assignments']:
        with mmap.mmap(-1,SIZE,tagname=ASSIGN_NAME,access=mmap.ACCESS_READ) as mem:
            observe(mem,assignments=True)
        raise SystemExit(0)
    if sys.argv[1:]==['--compare']:
        with mmap.mmap(-1,2*SIZE,tagname=COMPARE_NAME,access=mmap.ACCESS_READ) as block, \
                memoryview(block) as pages, pages[:SIZE] as a, pages[SIZE:] as b:
            observe(a,True,second=b)
        raise SystemExit(0)
    if sys.argv[1:] not in (['--observe'],['--engine'],['--inspect'],['--startup']):
        raise SystemExit('Use --observe, --compare, --inspect, --startup or --engine only during the corresponding lab')
    focus=sys.argv[1]=='--startup'
    inspect=focus or sys.argv[1]=='--inspect'
    engine=sys.argv[1]=='--engine' or inspect
    name=FOCUS_NAME if focus else INSPECT_NAME if inspect else ENGINE_NAME if engine else NAME
    with mmap.mmap(-1,FOCUS_SIZE if focus else INSPECT_SIZE if inspect else SIZE,tagname=name,access=mmap.ACCESS_READ) as mem:
        observe(mem,engine,inspect=inspect)
