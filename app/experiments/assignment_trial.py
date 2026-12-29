"""Ten reproducible offline contributions. No model, host project, remote or external key."""
from pathlib import Path
import secrets
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import assignment_envelope as broker

CASES = [
    ('Fresh room','Open an empty room and verify no prior messages enter the approved brief.'),
    ('Routing','Change the selected provider after approval. Require a new approval before dispatch.'),
    ('Stop before dispatch','Stop while queued. The broker must record zero provider sends.'),
    ('Stop during delivery','Stop after the first response chunk. Reject the incomplete reply.'),
    ('Recovery','Restart after dispatch. An uncertain result must never trigger an automatic retry.'),
    ('Witness','Compare independent send and receiver counts. Leave missing pairs unresolved.'),
    ('Child processes','Require a creation time and exit record for each worker and helper.'),
    ('Stale samples','Replay an older capture with a fresh scrape time. Keep the alert open.'),
    ('Expired assignment','Advance the clock to the deadline. Refuse even an otherwise valid reply.'),
    ('Rollback','Restore into a fresh directory and compare every file with the pinned baseline.')
]


def offline_credential():
    # This authority is a test double, independent of the GitHub connector.
    registry={}
    repository='fixture/disposable'
    def issue(now):
        raw=secrets.token_urlsafe(32)
        registry[broker.digest(raw)]=(repository,'metadata-read',now+3600)
        return raw
    def permitted(raw,repo,operation,now):
        binding=registry.get(broker.digest(raw))
        return bool(binding and binding[:2]==(repo,operation) and now<binding[2])
    secret=issue(100)
    broker.require(permitted(secret,repository,'metadata-read',101))
    for target,action,at in [('fixture/other','metadata-read',101),
                             (repository,'push',102),(repository,'metadata-read',3700)]:
        broker.require(not permitted(secret,target,action,at))
    del registry[broker.digest(secret)]
    broker.require(not permitted(secret,repository,'metadata-read',104))
    print('Offline repository capability fixture passed. No GitHub PAT created or tested.')


def exercise(parent):
    parent.mkdir(parents=True,exist_ok=True)
    location=Path(tempfile.mkdtemp(prefix='assignment-trial-',dir=parent))
    store=location/'controller'
    report=[]
    for n,(title,step) in enumerate(CASES,1):
        source=location/f'sample-{n:02d}'
        source.mkdir()
        filename=f'check-{n:02d}.md'
        original=f'# {title}\n'
        (source/filename).write_bytes(original.encode())
        marker=secrets.token_hex(16)
        (source/'excluded.txt').write_text(marker)
        task=broker.Assignment.prepare(source,dict(worker='offline-fixture',task='Add one validation step.',
            accept=['Keep the heading','Use one concrete check'],exclude=['Leave all other files alone'],
            inputs=[filename],edit=[filename],seconds=180,mode='proposal'),store)
        lease=task.issue()
        packet=lease.request('read')
        broker.require(marker not in packet and list(broker.decode(packet)['files'])==[filename])
        proposed=original+'\n'+step+'\n'
        response=broker.encode(dict(changes={filename:proposed}))
        proof=lease.request('submit',response)
        patch=task.export()
        raw=patch.read_bytes()
        broker.require(proof==broker.digest(raw) and task.run.encode() in raw and
                       b'MERIT-Agent: offline-fixture' in raw and marker.encode() not in raw)
        restored=task.restore()
        broker.require((restored/filename).read_bytes()==original.encode())
        # Check applicability without applying or executing the contribution.
        broker.git(restored,'apply','--check',str(patch.resolve()))
        broker.require((source/filename).read_bytes()==original.encode()
                       and (source/'excluded.txt').read_text()==marker)
        receipts=task.receipts()
        broker.require([r['recipient'] for r in receipts]==
                       ['baseline','issue','read','submit','review','export','restore'])
        report.append(f'| {n} | {title} | [{task.run}]({patch.relative_to(location).as_posix()}) | {proof} |')
        print(n,'OK',title,flush=True)
    (location/'Review.md').write_text('# Offline assignments\n\n'
        'These ten patches use scripted responses. No Claude runs or independent OS traces were counted.\n\n'
        '| Case | Test | Run and patch | SHA-256 |\n| --- | --- | --- | --- |\n'+'\n'.join(report)+'\n',encoding='utf8')
    print('Verified 10 separate baselines, patch checks and restores.',location)


if __name__=='__main__':
    if sys.argv[1:]!=['--offline']:
        raise SystemExit('Use --offline')
    offline_credential()
    exercise(Path(__file__).resolve().parents[1]/'out')
