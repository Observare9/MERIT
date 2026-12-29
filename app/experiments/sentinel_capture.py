"""Standalone Pi-side reader for the existing loopback exporter. Outputs sanitized JSONL only."""
import argparse
import http.client
import json
import math
import re
import time

TEMP='sentinel_temperature_celsius'
RH='sentinel_humidity_percent'
STAMP='sentinel_last_reading_timestamp_seconds'
USB='sentinel_serial_connected'
EXPECTED=(TEMP,RH,STAMP,USB)
MAX=256*1024


def snapshot(raw,now):
    if type(now) is not int or not 0<now<2**32 or len(raw)>MAX:
        raise ValueError('Invalid snapshot bounds')
    values={}
    node_labels=set()
    for line in raw.decode('utf8').splitlines():
        text=line.strip()
        if not text or text.startswith('#'):
            continue
        key=re.split(r'[\s{]',text,maxsplit=1)[0]
        if key not in EXPECTED:
            continue
        # Single-collector format only. Never combine series across nodes.
        m=re.fullmatch(r'([a-z_]+)(?:\{(?:node="sentinel-01")?\})?\s+(\S+)(?:\s+-?\d+)?',text)
        node_labels.add('node=' in text)
        if not m or key in values or len(node_labels)>1:
            raise ValueError('Ambiguous or unsupported series')
        x=float(m.group(2))
        values[key]=x if math.isfinite(x) else None
    if not values:
        raise ValueError('Collector series missing')
    temp,rh,stamp,usb=(values.get(k) for k in EXPECTED)
    if usb not in (0,1,None) or (rh is not None and not 0<=rh<=100):
        raise ValueError('Invalid measurement')
    if temp is not None and not -273.15<=temp<=537.77:
        raise ValueError('Temperature out of range')
    if stamp is not None and not 0<=stamp<now+1:
        raise ValueError('Invalid source time')
    return dict(scrape_s=now,sample_s=int(stamp) if stamp and stamp>=1 else None,
                collector=True,usb=None if usb is None else bool(usb),
                temperature_f=None if temp is None else round(temp*1.8+32,6),humidity_pct=rh)


def read():
    # The address is fixed. No redirect, proxy, credentials, or remote write.
    conn=http.client.HTTPConnection('127.0.0.1',9105,timeout=4)
    try:
        conn.request('GET','/metrics',headers={'Accept':'text/plain','Connection':'close'})
        response=conn.getresponse()
        if response.status!=200:
            raise OSError('Collector failed')
        raw=response.read(MAX+1)
        if response.length not in (None,0):
            raise OSError('Short response')
        return snapshot(raw,int(time.time()))
    except (OSError,http.client.HTTPException):
        return dict(scrape_s=int(time.time()),sample_s=None,collector=False,usb=None,
                    temperature_f=None,humidity_pct=None)
    except (ValueError,OverflowError):
        return dict(scrape_s=int(time.time()),sample_s=None,collector=None,usb=None,
                    temperature_f=None,humidity_pct=None)
    finally:
        conn.close()


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--count',type=int,default=1)
    cli.add_argument('--pi-local',action='store_true',required=True)
    args=cli.parse_args()
    if not 1<=args.count<=2880:
        cli.error('Use 1 to 2880 scrapes')
    for i in range(args.count):
        start=time.monotonic()
        print(json.dumps(read(),allow_nan=False,separators=(',',':')),flush=True)
        if i+1<args.count:
            time.sleep(max(0,30-(time.monotonic()-start)))
