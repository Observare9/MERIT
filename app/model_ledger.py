"""Experiment 1. Trusted single-controller recovery for one-shot text grants."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time

def tag(key, ticket, digest):
    data = json.dumps(['merit-e1-text-v1', *ticket, 'STOP', digest], separators=(',', ':')).encode()
    return hmac.digest(key, data, 'sha256').hex()


def fingerprint(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def scope(room, turn, actor, model, route, text):
    """Only the trusted controller constructs these fields from an approved action."""
    fields = (room, turn, actor, model, route)
    if not all(isinstance(x, str) and 0 < len(x) <= 160 for x in fields):
        raise ValueError('Missing approval scope')
    return (*fields, fingerprint(text))


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(',', ':'), allow_nan=False)


class Ledger:
    """A fresh owner fences any stale instance. Never expose this database or key to clients."""
    def __init__(self, path, key, *, create=False, clock=time.time):
        if len(key) != 32:
            raise ValueError('Expected a separate controller key')
        self.key = key
        self.clock = clock
        self.owner = secrets.token_hex(16)
        if create:
            with path.open('xb'):
                pass
        self.db = sqlite3.connect(path.resolve().as_uri() + '?mode=rw', uri=True, isolation_level=None)
        try:
            db = self.db
            db.execute('PRAGMA synchronous=FULL')
            if db.execute('PRAGMA journal_mode').fetchone()[0] != 'delete':
                raise RuntimeError('Expected a rollback journal')
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise RuntimeError('Ledger integrity check failed')
            verifier = hmac.digest(key, b'merit-lab-owner-v1', 'sha256')
            with self.transaction(first=True):
                if create:
                    db.execute('CREATE TABLE control(id INTEGER PRIMARY KEY CHECK(id=1), '
                               'owner TEXT NOT NULL, verifier BLOB NOT NULL, highwater INTEGER NOT NULL)')
                    db.execute('INSERT INTO control VALUES (1,?,?,?)', (self.owner, verifier, int(clock())))
                    db.execute("""CREATE TABLE turns(
                        room TEXT NOT NULL, turn TEXT NOT NULL, scope TEXT NOT NULL,
                        grant_id TEXT NOT NULL UNIQUE, expires INTEGER NOT NULL,
                        state TEXT NOT NULL CHECK(state IN
                          ('approved','pending','uncertain','revoked','expired','completed')),
                        digest TEXT, receipt TEXT, PRIMARY KEY(room,turn),
                        CHECK((state='completed' AND digest IS NOT NULL AND receipt IS NOT NULL)
                           OR (state!='completed' AND digest IS NULL AND receipt IS NULL)))""")
                row = db.execute('SELECT verifier FROM control WHERE id=1').fetchone()
                if not row or not hmac.compare_digest(row[0], verifier):
                    raise RuntimeError('Incorrect controller key')
                db.execute('UPDATE control SET owner=? WHERE id=1', (self.owner,))
                db.execute("UPDATE turns SET state='uncertain' WHERE state='pending'")
                self.expire()
                for spec, grant, digest, receipt in db.execute(
                        "SELECT scope,grant_id,digest,receipt FROM turns WHERE state='completed'"):
                    ticket = self.ticket(json.loads(spec), grant)
                    if not hmac.compare_digest(tag(key, ticket, digest), receipt):
                        raise RuntimeError('Invalid stored completion')
        except BaseException:
            self.close()
            raise

    def close(self):
        self.db.close()

    @contextmanager
    def transaction(self, first=False):
        self.db.execute('BEGIN IMMEDIATE')
        try:
            if not first:
                row = self.db.execute('SELECT owner FROM control WHERE id=1').fetchone()
                if not row or row[0] != self.owner:
                    raise RuntimeError('Stale controller')
                self.expire()
            yield
            self.db.execute('COMMIT')
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise

    def expire(self):
        now = int(self.clock())
        previous = self.db.execute('SELECT highwater FROM control WHERE id=1').fetchone()[0]
        if now < previous:
            self.db.execute("UPDATE turns SET state='expired' WHERE state='approved'")
            self.db.execute("UPDATE turns SET state='uncertain' WHERE state='pending'")
        else:
            self.db.execute('UPDATE control SET highwater=? WHERE id=1', (now,))
            self.db.execute("UPDATE turns SET state='expired' WHERE state='approved' AND expires<=?", (now,))
            self.db.execute("UPDATE turns SET state='uncertain' WHERE state='pending' AND expires<=?", (now,))

    def ticket(self, request, grant):
        return request[2], request[-1], fingerprint(encode([request, grant]))

    def approve(self, request, seconds=60):
        if type(seconds) is not int or not 1 <= seconds <= 3600:
            raise ValueError('Invalid lifetime')
        grant = secrets.token_hex(24)
        with self.transaction():
            now = int(self.clock())
            if self.db.execute('SELECT highwater FROM control WHERE id=1').fetchone()[0] > now:
                return None
            row = self.db.execute("INSERT INTO turns VALUES(?,?,?,?,?,'approved',NULL,NULL) "
                                  'ON CONFLICT(room,turn) DO NOTHING',
                                  (*request[:2], encode(request), grant, now + seconds))
        return self.ticket(request, grant) if row.rowcount else None

    def read(self, room, turn):
        with self.transaction():
            return self.db.execute('SELECT state,digest,receipt FROM turns WHERE room=? AND turn=?',
                                   (room, turn)).fetchone()

    def _transition(self, request, ticket, source, target, digest=None, receipt=None):
        with self.transaction():
            row = self.db.execute('SELECT grant_id,state FROM turns WHERE room=? AND turn=? AND scope=?',
                                  (*request[:2], encode(request))).fetchone()
            if not row or row[1] not in source or ticket != self.ticket(request, row[0]):
                return False
            self.db.execute('UPDATE turns SET state=?,digest=?,receipt=? WHERE grant_id=?',
                            (target, digest, receipt, row[0]))
        return True

    def claim(self, request, ticket):
        # The caller may hand off to the provider only after this transaction commits.
        return self._transition(request, ticket, ('approved',), 'pending')

    def revoke(self, request, ticket):
        return self._transition(request, ticket, ('approved', 'pending'), 'revoked')

    def complete(self, request, ticket, receipt, status):
        rc, digest = status
        if (rc != 0 or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest)
                or not isinstance(receipt, str) or not re.fullmatch('[0-9a-f]{64}', receipt)
                or not hmac.compare_digest(tag(self.key, ticket, digest), receipt)):
            return False
        return self._transition(request, ticket, ('pending',), 'completed', digest, receipt)
