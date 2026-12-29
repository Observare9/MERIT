"""Offline authority only. No API client, personal keys or billable fallback."""
from contextlib import contextmanager
import secrets
import time

from assignment_envelope import require, digest, decode, encode

MODEL='claude-sonnet-4-6'
LIMIT=100_000  # USD millionths. Simulation only.
RESERVE=10_000
TTL=3600


def record(task,action,**details):
    with task.transaction() as db:
        task.verify(db)
        task.log(db,action,details)


class Fixture:
    """Simulate a dedicated workspace. It knows only ten frozen requests."""
    def __init__(self,packets):
        require(len(packets)==10 and len(set(packets))==10)
        self.packets=tuple(map(digest,packets))
        self.scope=digest(encode(self.packets))
        self.used=0
        self.spent=0
        self.identity=secrets.token_hex(16)
        self.key_hash=None
        self.closed=False

    def issue(self):
        require(not self.closed and self.key_hash is None)
        key=secrets.token_bytes(32)
        self.key_hash=digest(key)
        self.expires=int(time.time())+TTL
        self.deadline=time.monotonic()+TTL
        return key

    def check(self,key):
        require(not self.closed and self.key_hash and self.key_hash==digest(key)
                and time.time()<self.expires and time.monotonic()<self.deadline,
                'Test credential inactive')

    def reply(self,key,packet,sample,model):
        self.check(key)
        require(model==MODEL and self.spent+RESERVE<=LIMIT and self.used<len(self.packets)
                and self.packets[self.used]==digest(packet),'Outside fixed test scope')
        self.used+=1
        self.spent+=RESERVE
        return sample

    def revoke(self):
        self.closed=True
        self.key_hash=None


@contextmanager
def session(tasks,packets):
    """First assignment holds the shared credential ledger. No secret is recorded."""
    require(len(tasks)==10 and len(set(t.run for t in tasks))==10)
    for t,packet in zip(tasks,packets,strict=True):
        require(decode(packet)['reference']==t.run and
                (t.root/'brief.json').read_bytes()==packet.encode() and len(packet.encode())<=1600)
    provider=Fixture(packets)
    ledger=tasks[0]
    key=provider.issue()
    next_index=0
    pending=False
    try:
        record(ledger,'credential-issued',simulation=True,credential=provider.identity,
               scope=provider.scope,model=MODEL,endpoint='mock-only',max_calls=10,
               cap_usd_micros=LIMIT,expires_at=provider.expires,runs=[t.run for t in tasks])
        def call(index,packet,sample):
            nonlocal next_index,pending
            provider.check(key)
            require(not pending and type(index) is int and index==next_index<10
                    and packet==packets[index] and (index+1)*RESERVE<=LIMIT)
            pending=True
            record(tasks[index],'reserve',simulation=True,credential=provider.identity,
                   ledger=ledger.run,request_hash=digest(packet),usd_micros=RESERVE,slot=index+1)
            next_index+=1
            answer=provider.reply(key,packet,sample,MODEL)
            provider.check(key)
            record(tasks[index],'mock-response',simulation=True,credential=provider.identity,
                   response_hash=digest(answer))
            pending=False
            return ('offline-fixture','',answer,{'simulation':True})
        yield call
    finally:
        provider.revoke()
        require(provider.closed and provider.key_hash is None)
        record(ledger,'credential-revoked',simulation=True,credential=provider.identity,
               reserved=next_index,served=provider.used,uncertain=pending,confirmed=True)
