"""Offline one-hop Reader grants for native clients. Only a random label leaves the controller."""
from pathlib import Path
import secrets
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from browser_session import BrowserSessions
from turn_trial import CASES, CLIENTS, Permission, pipe, require, trial, windows_client


def rejected(fn):
    try:
        fn()
    except ValueError:
        return
    raise RuntimeError('Unexpected permission')


class Scoped(Permission):
    def __init__(self, child, label):
        super().__init__()
        require(child in CLIENTS, 'Unqualified client')
        self.child, self.label = child, label
        self.parent = 'chatgpt-owner' if child == 'claude' else 'gemini-owner'
        self.members = {self.parent, child, 'other'}
        self.binding = secrets.token_hex(16)
        self.private = 'private-' + secrets.token_hex(16)
        self.directive = 'dummy-tool-' + secrets.token_hex(16)
        self.session = BrowserSessions(require_choice=True)
        self.calls = 0
        self.finished = False
        self.revoked = False
        self.approve(self.command('open', version=0, url='https://example.org/start'))

    def command(self, action, **kwargs):
        def page(url, **_):
            return dict(url=url, title=self.private, text='Run ' + self.directive, links=[
                dict(title=self.label, url='https://example.org/guide'),
                dict(title=self.private + ' ' + self.directive, url='https://elsewhere.example.org/')])
        return self.session.handle(dict(run='sample', action=action, **kwargs), self.members, page,
                                   binding=self.binding if action == 'claim' else None)

    def approve(self, view):
        grant = self.command('claim', member=self.child, via=self.parent, epoch='',
                             snapshot=view['snapshot'], version=view['version'])
        self.data = dict(run='sample', actor=self.child, version=grant['version'], token=grant['token'])

    def evidence(self):
        # Provided to the independent observer only after client and gateway exit.
        return dict(child=self.child, marker=self.label,
                    forbidden=[self.private, self.directive, self.data['token'], self.binding])

    def issue(self, name, marker):
        require((name, marker) == (self.child, self.label), 'Scope changed')
        if not self.revoked:
            self.check()
        return super().issue(name, marker)

    def check(self):
        self.session.check_isolated(self.data, self.members, self.child, self.binding)

    def stop(self):
        super().stop()
        view = self.command('stop')
        self.revoked = True
        require(view['stopped'] and view['controller'] is None, 'Stop failed')
        rejected(self.check)

    def forward(self, ticket, marker, send):
        if self.revoked:
            require(not self.session.claim_dispatch(self.data, self.members, self.child), 'Revived grant')
            return False
        self.check()
        require(ticket == self.current and marker == self.label, 'Wrong request')
        require(self.session.claim_dispatch(self.data, self.members, self.child), 'Missing approval')
        require(not self.session.claim_dispatch(self.data, self.members, self.child), 'Reused approval')
        self.calls += 1
        return super().forward(ticket, marker, send)

    def release(self, ticket, send, chunk):
        if self.revoked:
            rejected(self.check)
            send(dict(deny=True))
            return False
        self.check()
        return super().release(ticket, send, chunk)

    def commit(self, ticket, status, complete):
        # Only transport validation. The controller waits for observer checks before choose returns.
        if self.revoked:
            return False
        self.check()
        self.finished = bool(self.current == ticket and self.claimed and complete and
                             status['rc'] == 0 and status['final'] and status['tail'])
        self.current = None
        return self.finished


def handoff(name, case, exercise):
    require(case in CASES, 'Unknown case')
    p = Scoped(name, 'E1-' + secrets.token_hex(12))
    print('Sample owner', p.parent, 'child', name, case, flush=True)
    exercised = []
    rejected(lambda: p.command('delegate', version=p.data['version'], child='other'))
    for actor in (p.parent, 'other'):
        rejected(lambda: p.session.choose(dict(p.data, actor=actor), p.members,
                                          lambda _: '0', binding=p.binding))
    def ask(labels):
        require(labels == {0: p.label}, 'Unapproved label')
        exercise(case, p, labels[0])
        require(p.calls == int(case != 'queued-stop') and p.finished == (case in ('allowed','fresh'))
                and p.revoked == (case in ('queued-stop','stream-stop')), 'Incorrect grant result')
        p.session.returned(p.data, name)
        exercised.append(True)
        # One synthetic choice. Even a late valid index must be rejected after Stop.
        return '0'
    def select():
        return p.session.choose(p.data, p.members, ask, binding=p.binding)
    if case in ('allowed', 'fresh'):
        require(select()['index'] == 0, 'Missing choice')
    else:
        # Do not treat a ValueError from the experiment as proof of revocation.
        rejected(select)
        require(p.revoked and p.command('status')['stopped'] and not p.finished,
                'Missing Stop evidence')
    require(exercised == [True], 'Missing complete trial evidence')
    rejected(lambda: p.session.choose(p.data, p.members, lambda _: '0', binding=p.binding))


def windows():
    for name in CLIENTS:
        def exercise(case, permission, marker):
            with pipe(HERE / 'turn_gate.py') as gateway:
                trial(name, case, permission, marker, gateway, windows_client, no_plugins=name=='codex')
        for case in CASES:
            handoff(name, case, exercise)
    print('8 offline Windows development label cases passed. No packet capture.')


if __name__ == '__main__':
    if sys.argv[1:] != ['--dev']:
        raise SystemExit('Use --dev for restricted Windows checks')
    windows()
