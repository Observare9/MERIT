"""Real-time synthetic overlapping chat and receipt soak. No provider or user files."""
import argparse
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
import time, tempfile, json, threading, gzip
from unittest.mock import patch

if __name__ == "__main__":
    import sys
    def offline_only(event, args):
        if event.startswith(("socket.", "subprocess.", "os.system","os.spawn","os.exec")):
            raise RuntimeError("External I/O forbidden in the synthetic test")
    sys.addaudithook(offline_only)

import merit
import rooms
import workspace_app as app

PROVIDERS={
    "chatgpt:main:fixture": ("A","main","fixture"),
    "claude:one": ("B","fake","one"),
    "claude:two": ("C","fake","two"),
    "agy:first": ("D","first"),
    "agy:other": ("E","other"),
}

# Measure sustained throughput above desktop defaults in this synthetic process only.
@patch.dict("os.environ", MERIT_ROOM_CALLS_PER_MINUTE="9999999", MERIT_CALLS_PER_MINUTE="9999999",
            MERIT_CALLS_PER_DAY="9999999")
def exercise(seconds=8, speed=100):
    launched=time.monotonic()
    checks=complete=failed=0
    elapsed=[]
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)/"fixture.db"
        app.setup(path)
        gate=app.CallCapacity()
        with closing(merit.connect(path,True)) as db:
            runs=[rooms.create(db,{"mode":"selected","members":list(PROVIDERS)},PROVIDERS)["run"] for _ in range(2)]
        # In-process only. No HTTP listener, subprocesses, credentials or model clients.
        cached={rid:{} for rid in runs}
        volume=[0,0,0]
        def call(route,payload=None,expected=200):
            if route.startswith("run?id="):
                rid=route.split("=")[1]
                saved=cached[rid]
                cursor=max(saved,default=0)
                with closing(merit.connect(path,False)) as db:
                    reply=app.run_snapshot(db,rid,PROVIDERS,cursor)
                wire=gzip.compress(json.dumps(reply).encode(),compresslevel=1)
                volume[0]+=len(wire)
                if checks%37==13:
                    try:
                        gzip.decompress(wire[:-9])
                        raise AssertionError("Truncated snapshot accepted")
                    except EOFError:
                        volume[2]+=1
                        with closing(merit.connect(path,False)) as db:
                            reply=app.run_snapshot(db,rid,PROVIDERS,cursor)
                        wire=gzip.compress(json.dumps(reply).encode(),compresslevel=1)
                reply=json.loads(gzip.decompress(wire))
                for link in reply.get("links",[]):
                    saved[link["seq"]].update(link)
                for event in reply["events"]:
                    assert event["seq"]>cursor
                    saved[event["seq"]]=event
                reply["events"]=list(saved.values())
                volume[1]+=len(json.dumps(reply))
                return reply
            with closing(merit.connect(path,True)) as db:
                if route=="receipt":
                    return app.receipt_status(db,payload,PROVIDERS)
                assert route=="consult"
                with gate.slot(payload["provider"], timeout=330):
                    try:
                        result=app.send(db,payload,PROVIDERS)
                    except app.UnconfirmedSend:
                        assert expected==400
                        return None
                    assert expected==200
                    return result
        observed={}
        lock=threading.Lock()
        def simulated(provider,spec,prompt,**kw):
            key, delay, outcome=prompt.split()
            with lock:
                assert key not in observed,"Unexpected model replay"
                observed[key]=provider
            time.sleep(float(delay)/speed)
            if outcome=="fail":
                raise TimeoutError()
            # Stress split replies and receipt joins with a changing length.
            return "Fixture","fixture",key+" "+("x"*(3900 if key.endswith("2") else 850)),{"model":spec[0]}
        with patch.object(app.consult,"ask",side_effect=simulated),ThreadPoolExecutor(max_workers=6) as pool:
            roundno=0
            while time.monotonic()-launched<seconds:
                roundno+=1
                durations=((95.29,21.33,24.05,31.27,14.73,103.34),
                           (171.74,1.94,1.90,6.05,3.91,12.41),
                           (9,48,13,75,9,139))[roundno%3]
                jobs=[]
                for i,provider in enumerate([*PROVIDERS,'chatgpt:main:fixture']):
                    key=f"turn-{roundno}-{i}"
                    bad=i==(roundno%5) and roundno%3==1
                    prompt=f"{key} {durations[i]} "+("fail" if bad else "ok")
                    request=dict(run=runs[int(i==5)],request_id=key,text=prompt,return_reply=True,
                                 provider=provider,native_consent=provider.startswith("agy"))
                    jobs.append((pool.submit(call,"consult",request,400 if bad else 200),request,bad))
                while True:
                    done,active=wait([j[0] for j in jobs],timeout=max(.04,5/speed))
                    for rid in runs:
                        start=time.monotonic()
                        snap=call("run?id="+rid)
                        elapsed.append(time.monotonic()-start)
                        rows=snap["events"]
                        ids={e["seq"] for e in rows}
                        assert len(ids)==len(rows)
                        assert snap["run"]["id"]==rid
                        assert all((not e["reply_to"] or e["reply_to"] in ids)
                                   for e in rows)
                        assert all(e.get("providerId") for e in rows if e["reply_to"])
                        checks+=1
                    if not active:
                        break
                for fut,payload,bad in jobs:
                    result=fut.result()
                    status=call("receipt",payload)
                    assert status["state"]==("uncertain" if bad else "saved")
                    if bad:
                        failed+=1
                    else:
                        complete+=1
                        assert status["seq"]==result["seq"]
                        assert result["answer"].startswith(payload['request_id']+" ")
                        assert result==call("consult",payload)
                        assert result['answer']==status['answer']
                    assert call("receipt",dict(payload,run=runs[1] if payload['run']==runs[0] else runs[0]))['state']=="unknown"
                assert len(observed)==roundno*6
                with closing(merit.connect(path,False)) as db:
                    assert db.execute("PRAGMA quick_check").fetchone()[0]=="ok"
                    assert db.execute("SELECT count(*) FROM model_receipts").fetchone()[0]==complete
                for rid in runs:
                    with closing(merit.connect(path,False)) as db:
                        expected=app.run_snapshot(db,rid,PROVIDERS)["events"]
                    for a,b in zip(cached[rid].values(),expected,strict=True):
                        assert a==b,[(k,a.get(k),b.get(k)) for k in a.keys()|b.keys() if k not in a or k not in b or a[k]!=b[k]]
                print(json.dumps(dict(seconds=round(time.monotonic()-launched,1),rounds=roundno,
                    saved=complete,simulated_failures=failed,snapshots=checks,
                    delta_bytes=volume[0],full_bytes=volume[1],interrupted_reads=volume[2],
                    p95_read_ms=round(sorted(elapsed)[int(len(elapsed)*.95)]*1000,2))),flush=True)
    return complete,failed,checks


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--seconds",type=int,default=8)
    parser.add_argument("--speed",type=float,default=100)
    args=parser.parse_args()
    print("Starting isolated SQLite test. Network and child processes disabled.", flush=True)
    exercise(args.seconds,args.speed)
