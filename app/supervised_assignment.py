"""Controller-only two-step proposal trial. No model, shell or network access for a worker.

Run with -I -B. Only send the value under 'packet', never the controller folder.
A reviewer checks the first reply locally and releases the second packet once.
Imports have no verified provider identity. The existing assignment export is a
review artifact only. No automatic merge, execution, context expansion or retry.
"""
import argparse
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignment_envelope as base
from assignment_envelope import Assignment, decode, digest, encode, require, text

LIMIT = 65536
PROTOCOL = 'supervised-2'


class Expired(ValueError):
    pass


def check_deadline(info, ttl):
    if not (info['start'] <= time.time() < info['deadline'] and
            info['cutoff'] - ttl <= time.monotonic() < info['cutoff']):
        raise Expired('Assignment expired')


def inputs(source, manifest):
    require(type(manifest) is dict and type(manifest.get('inputs')) is list
            and type(manifest.get('edit')) is list)
    require(manifest['mode'] == 'proposal' and manifest['worker'] == 'unverified')
    require(1 <= len(manifest['edit']) <= 4 and 1 <= len(manifest['inputs']) <= 12)
    for name in manifest['inputs']:
        base.relative(name)
        part = Path(source).absolute()
        require(part.resolve(strict=True) == part)
        for component in name.split('/'):
            part = part / component
            st = base.plain(part)
        require(stat.S_ISREG(st.st_mode))
    brief = base.intake(source, manifest)
    require(set(brief['files']) == set(manifest['inputs']))
    require(len(encode(brief)) <= LIMIT)
    return brief


def planning(brief):
    return dict(brief, **{'return': 'Plan only. Return JSON with reference (copy exactly), plan (one short string), '
                'targets (exact editable list), checks (all 1-based acceptance numbers), '
                'or just reference and need (one reason for missing context). No tools or edits.'})


def start(source, manifest, store, worker, *, delivery=None):
    require(type(worker) is str and base.ID.fullmatch(worker))
    source = Path(source).absolute()
    before = inputs(source, manifest)
    require(len(encode(planning(dict(before, reference='0' * 32)))) <= LIMIT)
    task = Assignment.prepare(source, manifest, store)
    with task.transaction() as db:
        job, _ = task.verify(db)
        brief = dict(before, reference=task.run)
        require(job['state'] == 'ready' and encode(brief) == job['packet'])
        now = time.time()
        deadline = now + job['ttl']
        cutoff = time.monotonic() + job['ttl']
        bind = encode(dict(version=PROTOCOL, worker=worker, source=str(source), delivery=delivery,
                           manifest=manifest, start=now, deadline=deadline, cutoff=cutoff))
        db.execute('CREATE TABLE supervision(binding TEXT NOT NULL, plan TEXT)')
        db.execute('INSERT INTO supervision VALUES (?,NULL)', (bind,))
        # No legacy lease is issued. Existing revoke, restore, export and receipt checks apply.
        db.execute("UPDATE job SET state='issued',start=?,deadline=?", (now, deadline))
        packet = planning(brief)
        require(len(encode(packet)) <= LIMIT)
        task.log(db, 'plan-issued', dict(binding=digest(bind), packet=digest(encode(packet)),
                                         worker_label=worker, verified=False, replies=2))
    return task, packet


def details(rows, name):
    events = [decode(r['answer'])['detail'] for r in rows if r['recipient'] == name]
    require(len(events) == 1)
    return events[0]


def binding(task, db, job, rows, worker):
    require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='supervision'").fetchone())
    records = db.execute('SELECT binding,plan FROM supervision LIMIT 2').fetchall()
    require(len(records) == 1 and job['lease'] is None and job['agent'] == 'unverified')
    bind, plan = records[0]
    issued = details(rows, 'plan-issued')
    require(issued['binding'] == digest(bind))
    info = decode(bind)
    require(info['worker'] == issued['worker_label'] and info['version'] == PROTOCOL)
    require(worker is None or info['worker'] == worker)
    brief = decode(job['packet'])
    require(brief['reference'] == task.run and issued['packet'] == digest(encode(planning(brief))))
    require(job['start'] == info['start'] and job['deadline'] == info['deadline'])
    return info, bind, plan


def context(task, db, job, rows, worker):
    require(type(worker) is str)
    info, bind, plan = binding(task, db, job, rows, worker)
    check_deadline(info, job['ttl'])
    snapshot = inputs(info['source'], info['manifest'])
    require(encode(dict(snapshot, reference=task.run)) == job['packet'])
    if plan is not None:
        require(details(rows, 'plan-received')['reply'] == digest(plan)
                and decode(plan)['reference'] == task.run)
    check_deadline(info, job['ttl'])
    return bind, plan


def proposal(job, bind, plan):
    require(plan is not None)
    packet = dict(decode(job['packet']), approved_plan=decode(plan))
    packet['return'] = ('Return JSON with exactly two fields, reference (copy exactly) '
                        'and changes (map every editable path to complete replacement text).')
    require(len(encode(packet)) <= LIMIT)
    approval = digest(encode([PROTOCOL, digest(bind), job['baseline'], packet]))
    return approval, packet


def confirmed(rows, key, packet):
    release = details(rows, 'proposal-issued')
    require(release['approval'] == key and release['packet'] == digest(encode(packet)))


def status(task, worker=None):
    """Controller view. Do not replay either released packet after restart."""
    with task.transaction() as db:
        job, rows = task.verify(db)
        info, _, _ = binding(task, db, job, rows, worker)
        state = job['state']
        view = dict(status=state, worker=info['worker'], reference=task.run)
        if info.get('delivery'):
            view['delivery'] = info['delivery']
        if state in ('review','needs-context','denied','expired','revoked'):
            return view
        require(state in ('issued','working','rendering'))
        try:
            bind, plan = context(task, db, job, rows, info['worker'])
        except Expired:
            db.execute("UPDATE job SET state='expired'")
            task.log(db, 'expired', dict(operation='status'))
            return dict(view, status='expired')
        approved = any(r['recipient'] == 'proposal-issued' for r in rows)
        if state == 'issued':
            require(plan is None and not approved)
            return dict(view, status='plan-issued')
        key, packet = proposal(job, bind, plan)
        require(key == details(rows, 'plan-received')['approval'])
        if approved:
            confirmed(rows, key, packet)
            return dict(view, status='rendering' if state == 'rendering' else 'proposal-issued')
        require(state == 'working')
        return dict(view, status='review-plan', approval=key, preview=packet)


def record(task, action, worker, raw=None, approval=None, rendered=None, *, delivery=None):
    """Serialize decisions. A stale duplicate cannot grant a second dispatch."""
    with task.transaction() as db:
        job, rows = task.verify(db)
        require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='supervision'").fetchone())
        bound = binding(task, db, job, rows, None)[0].get('delivery')
        require(bound == delivery and not (bound and action == 'approve'))
        if delivery:
            details(rows, 'claim-plan' if action == 'plan' else 'claim-proposal')
        state = job['state']
        expected = {'plan':'issued', 'approve':'working', 'submit':'working', 'finish':'rendering'}
        require(action in expected)
        approved = any(r['recipient'] == 'proposal-issued' for r in rows)
        if state != expected[action] or (action == 'approve' and approved):
            if action == 'submit' and state == 'issued':
                db.execute("UPDATE job SET state='denied'")
            task.log(db, 'deny', dict(reason='out of sequence', operation=action))
        else:
            try:
                bind, plan = context(task, db, job, rows, worker)
                brief = decode(job['packet'])
                if action == 'plan':
                    require(type(raw) is str and len(raw.encode()) <= 4096 and plan is None)
                    answer = decode(raw)
                    require(type(answer) is dict and answer.get('reference') == task.run)
                    if set(answer) == {'reference','need'}:
                        reason = text(answer['need'], 480)
                        db.execute("UPDATE job SET state='needs-context'")
                        task.log(db, 'context-request', dict(reason_hash=digest(reason)))
                        return dict(status='needs-context', reason=reason)
                    require(set(answer) == {'reference','plan','targets','checks'})
                    text(answer['plan'], 1200)
                    require(answer['targets'] == brief['editable'])
                    require(encode(answer['checks']) == encode(list(range(1, len(brief['acceptance']) + 1))))
                    plan = encode(answer)
                    key, packet = proposal(job, bind, plan)
                    check_deadline(decode(bind), job['ttl'])
                    db.execute('UPDATE supervision SET plan=?', (plan,))
                    db.execute("UPDATE job SET state='working'")
                    task.log(db, 'plan-received', dict(reply=digest(plan), raw=digest(raw), approval=key))
                    return dict(status='review-plan', worker=worker, approval=key, preview=packet)
                key, packet = proposal(job, bind, plan)
                require(key == approval == details(rows, 'plan-received')['approval'])
                check_deadline(decode(bind), job['ttl'])
                if action == 'approve':
                    task.log(db, 'proposal-issued', dict(approval=key, packet=digest(encode(packet))))
                    return dict(status='proposal-issued', packet=packet)
                require(approved)
                confirmed(rows, key, packet)
                require(type(raw) is str and len(raw.encode()) <= LIMIT * 2)
                if action == 'submit':
                    reply = decode(raw)
                    require(type(reply) is dict and set(reply) == {'reference','changes'}
                            and reply['reference'] == task.run)
                    changes = reply['changes']
                    require(type(changes) is dict and changes.keys() == set(brief['editable']))
                    require(sum(len(text(v, base.MAX_FILE).encode()) for v in changes.values()) <= LIMIT)
                    check_deadline(decode(bind), job['ttl'])
                    db.execute("UPDATE job SET state='rendering'")
                    task.log(db, 'submit', dict(response_hash=digest(raw)))
                    return task.root, task.run, job['agent'], brief, job['baseline'], changes
                require(details(rows, 'submit')['response_hash'] == digest(raw))
                revision, output = rendered
                review = dict(output=digest(output), revision=revision)
                if delivery:
                    from assignment_delivery import local_review
                    review = local_review(job, rows, bind, plan, revision, output, digest(raw))
                    check_deadline(decode(bind), job['ttl'])
                db.execute("UPDATE job SET state='review',output=?,revision=?", (output,revision))
                task.log(db, 'review', review)
                return dict(status='review', patch_hash=digest(output))
            except Expired:
                db.execute("UPDATE job SET state='expired'")
                task.log(db, 'expired', dict(operation=action))
            except (ValueError, OSError, TypeError, KeyError, RecursionError):
                db.execute("UPDATE job SET state='denied'")
                task.log(db, 'deny', dict(reason='invalid, changed or expired', operation=action))
    raise ValueError('No further release. Review the local receipts.')


def submit(task, worker, raw, approval, *, delivery=None):
    args = record(task, 'submit', worker, raw, approval, delivery=delivery)
    try:
        result = base.render(*args)
    except Exception:
        task.revoke()
        raise ValueError('Renderer failed. No publication.') from None
    return record(task, 'finish', worker, raw, approval, result, delivery=delivery)


def submit_approved(task, worker, raw):
    """The local desktop may retrieve only the already issued grant. submit rechecks it."""
    require(type(worker) is str)
    with task.transaction() as db:
        job, rows = task.verify(db)
        binding(task, db, job, rows, worker)
        require(job['state'] == 'working')
        key = details(rows, 'proposal-issued')['approval']
    return submit(task, worker, raw, key)


def read(path):
    st = base.plain(path)
    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= LIMIT*2)
    return path.read_bytes().decode('utf8')


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ops = parser.add_subparsers(dest='op', required=True)
    start_op = ops.add_parser('prepare')
    for arg in ('source','manifest','store'):
        start_op.add_argument(arg, type=Path)
    start_op.add_argument('worker')
    for cmd in ('plan','approve','submit'):
        p = ops.add_parser(cmd)
        p.add_argument('folder', type=Path)
        p.add_argument('worker')
        if cmd != 'plan':
            p.add_argument('approval')
        if cmd != 'approve':
            p.add_argument('reply', type=Path)
    args = parser.parse_args()
    if args.op == 'prepare':
        task, packet = start(args.source, decode(read(args.manifest)), args.store, args.worker)
        return dict(folder=str(task.root), packet=packet)
    task = Assignment(args.folder)
    if args.op == 'submit':
        return submit(task, args.worker, read(args.reply), args.approval)
    if args.op == 'plan':
        return record(task, 'plan', args.worker, read(args.reply))
    return record(task, 'approve', args.worker, approval=args.approval)


if __name__ == '__main__':
    try:
        print(encode(main()))
    except (ValueError, OSError, TypeError, KeyError, RecursionError, sqlite3.Error, subprocess.SubprocessError):
        raise SystemExit('Assignment blocked. Review locally. No automatic retry.')
