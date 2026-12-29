"""Read one known Pi's loopback exporter through SSH. Store only validated polls locally."""
from contextlib import contextmanager
import io
import ipaddress
import os
from pathlib import Path
import re
import subprocess
import threading
import time

import sentinel_capture
from sentinel_watch import encode,require,t


def command(target,count,interactive=False):
    # A single numeric LAN address avoids accidental DNS or .ssh/config routing.
    user,sep,host=target.partition('@')
    require(sep and re.fullmatch('[a-z_][a-z0-9_-]{0,31}',user),'Expected user and LAN IPv4 address')
    ip=ipaddress.IPv4Address(host)
    require(any(ip in ipaddress.ip_network(net) for net in
                ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')),'Expected private LAN address')
    require(type(count) is int and 1<=count<=64,'Use 1 through 64 polls')
    binary=r'C:\Windows\System32\OpenSSH\ssh.exe' if os.name=='nt' else '/usr/bin/ssh'
    return [binary,'-F','none','-T','-a','-x','-o','StrictHostKeyChecking=yes',
            '-o','UpdateHostKeys=no','-o','ClearAllForwardings=yes','-o','ConnectTimeout=8',
            '-o','ServerAliveInterval=10','-o','ServerAliveCountMax=2',
            '-o','NumberOfPasswordPrompts=1','-o','BatchMode='+('no' if interactive else 'yes'),
            target,'python3','-I','-B','-S','-u','-','--pi-local','--count',str(count)]


def source():
    # Ship just the standard-library reader. No local paths, configuration or journal.
    body=sentinel_capture.__loader__.get_source('sentinel_capture')
    require(body and len(body)<16384,'Missing collector source')
    return body.encode('utf-8')


@contextmanager
def remote(target,count,interactive):
    args=command(target,count,interactive)
    reader=source()
    # Never read a password or echo an unvalidated remote banner.
    with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        def expire():
            if proc.poll() is None:
                proc.kill()
        timer=threading.Timer(60+(count-1)*t.SCRAPE_S,expire)
        timer.daemon=True
        timer.start()
        try:
            proc.stdin.write(reader)
            proc.stdin.close()
            yield proc.stdout
            try:
                require(proc.wait(timeout=8)==0,'SSH session did not exit cleanly')
            except subprocess.TimeoutExpired:
                raise ValueError('SSH session did not finish') from None
        finally:
            timer.cancel()
            expire()
            proc.wait()


def validated(stream,count,clock):
    for _ in range(count):
        line=stream.readline(t.MAX_BYTES+1)
        require(line.endswith(b'\n') and len(line)<=t.MAX_BYTES,'Missing or oversized poll')
        row,=t.read_records(io.BytesIO(line))
        now=int(clock())
        t._validate(row,now+5)
        require(abs(now-row['scrape_s'])<=5,'Clock difference or buffered poll exceeds five seconds')
        yield row
    require(not stream.read(1),'Unexpected extra output')


def collect(folder,target,count,interactive=False):
    command(target,count,interactive)
    folder.mkdir(mode=0o700)
    with (folder/'readings.jsonl').open('x',encoding='utf-8') as out,remote(target,count,interactive) as stream:
        for i,row in enumerate(validated(stream,count,time.time),1):
            out.write(encode(row)+'\n')
            out.flush()
            os.fsync(out.fileno())
            print('Poll',i,'of',count,'collector',row['collector'],'USB',row['usb'],
                  'source age (s)',row['scrape_s']-row['sample_s'] if row['sample_s'] is not None else 'unknown',
                  flush=True)
