"""Sample only PID-matched socket counts. Do not log host addresses or ports."""
from contextlib import contextmanager
import ctypes as c
import struct
import threading

api = c.WinDLL('iphlpapi')
TABLES = (
    (api.GetExtendedTcpTable, 2, 5, 24),
    (api.GetExtendedTcpTable, 23, 5, 56),
    (api.GetExtendedUdpTable, 2, 1, 12),
    (api.GetExtendedUdpTable, 23, 1, 28),
)


def endpoint(row, ports):
    """Only label the current fixture's destination and TCP state. Never print a socket tuple."""
    if len(row) in (12,28):
        return 'udp4-bound' if len(row)==12 else 'udp6-bound'
    if len(row)==24:
        state, = struct.unpack_from('=I', row)
        loopback, port = row[12:16]==b'\x7f\0\0\1', int.from_bytes(row[16:18],'big')
        family='4'
    elif len(row)==56:
        state, = struct.unpack_from('=I', row,48)
        loopback, port = row[24:40]==b'\0'*15+b'\1', int.from_bytes(row[44:46],'big')
        family='6'
    else:
        raise ValueError('Unexpected Windows row length')
    # LISTEN has no peer. Its *local* bind address determines the requested scope.
    if family=='4' and ports.get('relay') and row[4:8]==b'\x7f\0\0\1' and (
            int.from_bytes(row[8:10],'big')==ports['relay']):
        if state==2:
            return 'relay-listen'
        if loopback and 1<=state<=12:
            return 'relay-established' if state==5 else 'relay-transition'
    if state==2:
        local = row[4:8] if family=='4' else row[:16]
        if not any(local):
            scope='wildcard'
        elif (local[0]==127 if family=='4' else local==b'\0'*15+b'\1'):
            scope='loopback'
        else:
            scope='interface'
        return 'listen'+family+'-'+scope
    target = 'other'+family
    if loopback:
        target = next((k for k,v in ports.items() if k in ('tcp'+family,'proxy'+family) and v==port),
                      'other-local'+family)
    phase = {1:'closed',2:'listening',3:'syn-sent',4:'syn-received',5:'established',
             6:'fin-wait-1',7:'fin-wait-2',8:'close-wait',9:'closing',10:'last-ack',
             11:'time-wait',12:'delete'}.get(state,'unknown')
    return target+'-'+phase


def count_rows(pid, method, family, kind, stride, *, ports=None, states=None):
    n = c.c_ulong(16384)
    for _ in range(5):
        if n.value > 32000000:
            break
        buffer = c.create_string_buffer(n.value)
        code = method(buffer, c.byref(n), 0, family, kind, 0)
        if code == 122:
            continue
        if code:
            raise c.WinError(code)
        rows, = struct.unpack_from('=I', buffer)
        if rows * stride + 4 > len(buffer):
            raise RuntimeError('Unexpected socket table length')
        # Match the PID before inspecting any address. Discard other rows.
        total=0
        for i in range(rows):
            offset=4+i*stride
            if struct.unpack_from('=I', buffer, offset+stride-4)[0] != pid:
                continue
            total+=1
            if states is not None:
                states.add(endpoint(buffer[offset:offset+stride],ports))
        return total
    raise RuntimeError('Socket table could not be sampled')


@contextmanager
def watch(pid, *, expect_attempt=False, ports=None, states=None):
    done = threading.Event()
    errors = []
    peak = [0] * 4
    samples = 0

    def record():
        nonlocal samples
        for i, table in enumerate(TABLES):
            peak[i] = max(peak[i], count_rows(pid, *table,ports=ports,states=states))
        samples += 1

    def monitor():
        while not done.wait(.015):
            try:
                record()
            except BaseException as err:
                errors.append(err)
                return

    record()
    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        yield peak
    finally:
        done.set()
        thread.join(3)
        print('PID samples', samples, 'peak TCP4/TCP6/UDP4/UDP6', peak, flush=True)
        if errors or thread.is_alive():
            raise RuntimeError('Incomplete PID monitoring')
        if any(peak) and not expect_attempt:
            raise RuntimeError('Endpoint seen in restricted process. Review required.')
