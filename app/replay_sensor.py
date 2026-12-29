"""Exercise the locally built C++ outbox against a disposable Python receiver."""
from pathlib import Path
import json
import subprocess
import tempfile
import threading
from contextlib import closing
from sentinel import receiver


def verify():
    binary=Path(__file__).resolve().parent/"merit_sensor_replay.exe"
    boot=2**63-1
    key="fixture/reading"
    with tempfile.TemporaryDirectory() as tmp:
        db=Path(tmp)/"sensor.db"
        with subprocess.Popen([str(binary)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              encoding="ascii",text=True) as p:
            timeout=threading.Timer(12,p.kill)
            timeout.start()
            try:
                for i in range(4):
                    delivery=json.loads(p.stdout.readline())
                    if delivery["boot"]!=boot or delivery["sequence"]!=(2 if i<3 else 3):
                        raise ValueError("Outbox head advanced without a matching durable acknowledgement.")
                    # Close and reopen the receiver for every delivery.
                    ack=receiver.replay(db,[delivery],key)[0]
                    if ack["sensor"]!=key:
                        raise ValueError("Wrong channel.")
                    answer=["lost","1 2",f"{ack['boot']} {ack['sequence']}"][min(i,2)]
                    p.stdin.write(answer+"\n")
                    p.stdin.flush()
                if p.wait(timeout=5):
                    raise RuntimeError("C++ queue did not drain cleanly.")
            finally:
                timeout.cancel()
                if p.poll() is None:
                    p.kill()
        with closing(receiver.connect(db)) as connection:
            actual=connection.execute("SELECT * FROM readings ORDER BY sequence").fetchall()
            if actual!=[(key,boot,2,50400,-111),(key,boot,3,50700,6101)]:
                raise ValueError("Unexpected persistence result.")
    print("C++ to SQLite replay passed. Four transmissions, two distinct rows, lost ACK and stale boot rejected.")


if __name__=="__main__":
    verify()
