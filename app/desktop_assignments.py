"""Desktop assignments with manual import or explicitly reviewed native delivery."""
from pathlib import Path
import re
import shutil
import stat
import tempfile
import threading
import time

import assignment_delivery as delivery
import assignment_envelope as env
import supervised_assignment as supervised

ID = re.compile('[a-f0-9]{32}')


def require(condition):
    if not condition:
        raise ValueError('Invalid assignment. Check the selected files and current step.')


def directory(path):
    require(path.resolve() == path)
    path.mkdir(mode=0o700, exist_ok=True)
    require(stat.S_ISDIR(env.plain(path).st_mode))
    return path


class Desk:
    def __init__(self, dbpath, server=None, unchanged=lambda: False):
        self.deliver = lambda *args: delivery.native(server, unchanged, *args)
        self.sending = threading.Lock()
        self.calls = []
        self.running = set()
        self.mutex = threading.Lock()
        self.base = Path(dbpath).resolve().parent / 'supervised'
        self.create_lock = threading.Lock()
        self.render_slots = threading.BoundedSemaphore(2)
        self.started = []

    def create(self, data):
        auto = 'delivery' in data
        require(set(data) == {'op','worker','task','accept','exclude','files','nonce'} | ({'delivery'} if auto else set()))
        if auto:
            require(data['delivery'] == delivery.MODEL and data['worker'] == 'Claude')
        require(type(data['nonce']) is str and ID.fullmatch(data['nonce']))
        files = data['files']
        require(type(files) is list and 1 <= len(files) <= 12)
        require(type(data['worker']) is str and env.ID.fullmatch(data['worker']))
        texts, targets, seen = {}, [], set()
        for f in files:
            require(type(f) is dict and set(f) == {'name','text','edit'} and type(f['edit']) is bool)
            name = env.relative(f['name'])
            require(name.casefold() not in seen)
            seen.add(name.casefold())
            texts[name] = env.text(f['text'], env.MAX_FILE)
            if f['edit']:
                targets.append(name)
        require(1 <= len(targets) <= 4)
        manifest = dict(worker='unverified', mode='proposal', task=data['task'],
                        accept=data['accept'], exclude=data['exclude'], inputs=list(texts),
                        edit=targets, seconds=1800)
        require(len(env.encode([texts,manifest])) <= 61000)
        if auto and len(env.encode([texts,manifest])) > 8000:
            raise ValueError('Shorten this brief. Automatic delivery is limited to 8,000 encoded characters.')
        if not self.create_lock.acquire(False):
            raise ValueError('Another assignment is starting. Wait for it to finish.')
        try:
            now = time.monotonic()
            self.started = [t for t in self.started if now-t < 60]
            require(len(self.started) < 8)
            self.started.append(now)
            parent = directory(self.base)
            store = directory(parent / 'runs')
            inputs = directory(parent / 'inputs')
            # Reserve the operation once, even across a restart or a lost response.
            source = inputs / data['nonce']
            require(not source.exists())
            source.mkdir(mode=0o700)
            try:
                for name, body in texts.items():
                    path = source / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    require(path.resolve() == path and path.is_relative_to(source))
                    with path.open('xb') as stream:
                        stream.write(body.encode())
                task, packet = supervised.start(source, manifest, store, data['worker'], delivery=data.get('delivery'))
            except Exception:
                # Only a newly created, controller-owned intake can be cleaned here.
                if source.resolve() == source and source.parent == inputs:
                    shutil.rmtree(source, ignore_errors=True)
                raise
            return self.view(task, packet=packet)
        finally:
            self.create_lock.release()

    def view(self, task, *, packet=None, reason=None):
        view = supervised.status(task)
        with task.transaction() as db:
            job, rows = task.verify(db)
            view['events'] = [r['recipient'] for r in rows]
            view['deadline'] = job['deadline']
            if view.get('delivery'):
                view['evidence'] = delivery.summary(task, db, job, rows)
                require(job['state'] == {'plan-issued':'issued', 'proposal-issued':'working',
                        'review-plan':'working'}.get(view['status'], view['status']))
            if view['status'] == 'review':
                require(job['state'] == 'review' and job['revision'])
                view['patch'] = job['output'].decode('utf8')
                view['checksum'] = env.digest(job['output'])
            if packet is not None and view['status'] in ('plan-issued','proposal-issued'):
                name = view['status']
                require(job['state'] == ('issued' if name == 'plan-issued' else 'working'))
                require(supervised.details(rows, name)['packet'] == env.digest(env.encode(packet)))
                view['packet'] = env.encode(packet)
                if view.get('delivery'):
                    view['preview_hash'] = env.digest(view['packet'])
            if view.get('delivery') and view['status'] in ('plan-issued','proposal-issued','rendering'):
                with self.mutex:
                    view['in_flight'] = task.run in self.running
                stage = 'plan' if view['status'] == 'plan-issued' else 'proposal'
                view['claimed'] = 'claim-' + stage in view['events']
            if reason and view['status'] == 'needs-context':
                view['reason'] = reason
        return view

    def automatic(self, task, stage, proof):
        require(type(proof) is str and re.fullmatch('[a-f0-9]{64}', proof))
        if not self.sending.acquire(False):
            raise ValueError('Another assignment is being delivered. Wait for it to finish.')
        try:
            now = time.monotonic()
            self.calls = [t for t in self.calls if now - t < 60]
            if len(self.calls) >= 4:
                raise ValueError('Four delivery attempts in one minute. Wait before sending.')
            packet = delivery.claim(task, stage, proof)
            self.calls.append(now)
            with self.mutex:
                self.running.add(task.run)

            def guard():
                with task.transaction() as db:
                    job, rows = task.verify(db)
                    info, _, _ = supervised.binding(task, db, job, rows, 'Claude')
                    supervised.check_deadline(info, job['ttl'])
                    require(job['state'] == ('issued' if stage == 'plan' else 'working'))

            try:
                guard()
                raw = self.deliver(task, stage, packet, guard)
                guard()
                if stage == 'plan':
                    result = supervised.record(task, 'plan', 'Claude', raw, delivery=delivery.MODEL)
                else:
                    result = supervised.submit(task, 'Claude', raw, proof, delivery=delivery.MODEL)
                return self.view(task, reason=result.get('reason'))
            except Exception as exc:
                task.revoke()
                with task.transaction() as db:
                    task.verify(db)
                    task.log(db, 'closed-' + stage, dict(retry=False))
                if type(exc) is ValueError and str(exc).startswith(('Enable Claude Code', 'Sign in to Claude Code')):
                    raise
                raise ValueError('Delivery ended without a confirmed result. No automatic retry.') from None
            finally:
                with self.mutex:
                    self.running.discard(task.run)
        finally:
            self.sending.release()

    def handle(self, data):
        op = data.get('op')
        if op == 'prepare':
            return self.create(data)
        store = self.base / 'runs'
        require(self.base.resolve() == self.base and store.resolve() == store)
        if op == 'list':
            require(set(data) == {'op'})
            if not store.is_dir():
                return dict(runs=[])
            rows = []
            for item in store.iterdir():
                if ID.fullmatch(item.name) and item.resolve() == item and item.is_dir():
                    rows.append((item.stat().st_mtime_ns, item.name))
            return dict(runs=[name for _,name in sorted(rows, reverse=True)[:30]])
        fields = {'send-plan':{'preview_hash'}, 'send-proposal':{'approval'}, 'status':set(), 'stop':set(), 'plan':{'worker','reply'},
                  'approve':{'worker','approval'}, 'submit':{'worker','reply'}}
        require(op in fields and set(data) == {'op','reference'} | fields[op])
        ref = data['reference']
        require(type(ref) is str and ID.fullmatch(ref))
        task = env.Assignment(store / ref)
        if op == 'send-plan':
            return self.automatic(task, 'plan', data['preview_hash'])
        if op == 'send-proposal':
            return self.automatic(task, 'proposal', data['approval'])
        if op == 'stop':
            task.revoke()
        if op in ('stop','status'):
            return self.view(task)
        worker = data['worker']
        require(type(worker) is str and env.ID.fullmatch(worker))
        if op == 'approve':
            require(type(data['approval']) is str and re.fullmatch('[a-f0-9]{64}', data['approval']))
            result = supervised.record(task, 'approve', worker, approval=data['approval'])
            return self.view(task, packet=result['packet'])
        raw = data['reply']
        require(type(raw) is str)
        if op == 'plan':
            result = supervised.record(task, 'plan', worker, raw)
            return self.view(task, reason=result.get('reason'))
        if not self.render_slots.acquire(False):
            raise ValueError('Two proposals are being checked. Wait before submitting.')
        try:
            supervised.submit_approved(task, worker, raw)
            return self.view(task)
        finally:
            self.render_slots.release()
