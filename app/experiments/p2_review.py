"""Read-only P2 experiment. No provider calls, re-asks, edits or decision authority."""
from contextlib import closing
import json
import re

import council
import merit


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def packet(questions, excerpts):
    """The caller chooses material already cleared for every seat in this room."""
    for group, prefix in ((questions, 'q'), (excerpts, 'e')):
        require(type(group) is dict and 1 <= len(group) <= 4, 'bad group')
        for key, value in group.items():
            require(type(key) is str and re.fullmatch(prefix + r'-[1-9][0-9]?', key)
                    and type(value) is str and value.strip(), 'bad entry')
    body = json.dumps(dict(questions=questions, excerpts=excerpts), ensure_ascii=False,
                      sort_keys=True, separators=(',', ':'))
    return merit.clean('P2/1. Return one JSON object keyed by every question ID exactly once. '
                       'Each value has exactly verdict (support, oppose or unresolved), reason '
                       '(specific evidence and risk), evidence (one supplied excerpt ID). '
                       'A citation alone is insufficient. No actions.\n' + body, 1600)


def unique(items):
    result = dict(items)
    require(len(items) == len(result), 'duplicate field')
    return result


def validate(text, questions, excerpts):
    require(type(text) is str and 0 < len(text) <= 900, 'reply size')
    try:
        answers = json.loads(text, object_pairs_hook=unique)
    except (json.JSONDecodeError, RecursionError):
        raise ValueError('invalid JSON') from None
    require(type(answers) is dict, 'expected answer object')
    missing = sorted(questions.keys() - answers.keys())
    require(not missing, 'missing ' + ', '.join(missing))
    require(answers.keys() == questions.keys(), 'unexpected question')
    for q, item in answers.items():
        require(type(item) is dict and item.keys() == {'verdict', 'reason', 'evidence'},
                q + ' invalid fields')
        require(item['verdict'] in ('support', 'oppose', 'unresolved'), q + ' invalid verdict')
        reason = item['reason']
        require(type(reason) is str and any(c.isalnum() for c in reason)
                and all(c.isprintable() for c in reason), q + ' invalid reason')
        require(type(item['evidence']) is str and item['evidence'] in excerpts,
                q + ' unknown excerpt')
    return answers


def report(path, initial, providers, questions, excerpts):
    """Project the original approved stage from a single SQLite read snapshot.

    The caller supplies the original trusted preview. Local receipts cannot
    certify external delivery, tool activity, model identity or comprehension.
    """
    proposal = packet(questions, excerpts)
    run, epoch = initial['run'], initial['epoch']
    jobs = initial['jobs']
    require(len(jobs) == 3 and initial['question'] == proposal, 'preview mismatch')
    seats = []
    with closing(merit.connect(path)) as db:
        db.execute('BEGIN')
        rv = db.execute('SELECT * FROM councils WHERE run=?', (run,)).fetchone()
        require(rv and rv['id'] == initial['id'] and rv['question'] == proposal
                and rv['template'] == 1, 'review changed')
        people = council.roster(db, run, providers)
        require(people == json.loads(rv['roster']), 'roster changed')
        stopped = rv['stop_seq'] is not None
        for seat, (person, job) in enumerate(zip(people, jobs, strict=True), 1):
            key = f"council-{rv['id']}-0-{seat}"
            prompt = council.packet_v1(proposal, [], 0, seat)
            require(job == dict(run=run, request_id=key, provider=person['provider'],
                                text=prompt, epoch=epoch, seat=seat, preview=council.checksum(prompt)),
                    'seat preview changed')
            slot = council.inspect_slot(db, rv, person, key, prompt, False, epoch)
            row = dict(seat=seat, provider=person['provider'], requested_model=person['model'],
                       prompt_hash=job['preview'], request_id=key, state=slot['state'])
            seats.append(row)
            if slot['state'] != 'valid':
                continue
            receipt = db.execute("""SELECT m.actual FROM model_receipts m
                JOIN council_reservations r ON r.run=? AND r.request_id=? AND r.epoch=?
                WHERE m.seq=? AND m.provider=? AND m.effort='default'""",
                (run, key, epoch, slot['seq'], person['tag'])).fetchone()
            if not receipt or receipt['actual'] != person['model'] or receipt['actual'] in (
                    None, '', 'unknown', 'default', 'unreported'):
                row['state'] = 'unconfirmed route'
                continue
            row.update(local_receipt=slot['seq'], reported_model=receipt['actual'],
                       reply_hash=council.checksum(slot['text']))
            try:
                row['answers'] = validate(slot['text'], questions, excerpts)
                row['state'] = 'structured'
            except ValueError as exc:
                row.update(state='invalid', issue=str(exc))
    complete = not stopped and all(s['state'] == 'structured' for s in seats)
    findings = {}
    dissent = []
    for q in questions:
        positions = {s['answers'][q]['verdict'] for s in seats if s['state'] == 'structured'}
        if {'support', 'oppose'} <= positions:
            dissent.append(q)
        findings[q] = ('unresolved' if not complete or 'unresolved' in positions
                       else 'disputed' if len(positions) > 1 else 'agreement pending review')
    return dict(run=run, review=initial['id'], stopped=stopped, seats=seats,
                findings=findings, dissent=sorted(dissent), questions=dict(questions),
                excerpts={k:dict(text=v, sha256=council.checksum(v))
                                             for k,v in excerpts.items()},
                decision=None, independent_witness=None)
