"""Exercise Reader over desktop HTTP and the installed keyless Codex client.

Only run in the existing Windows development container. The page and provider
are local test doubles. No settings, journal or connection is reused.
"""
from contextlib import contextmanager
from pathlib import Path
import sys
import threading

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import test_protected_text as t


def restart(case):
    """Reopen the same scratch journal. An old choice must not open a page."""
    old=case.srv
    old.shutdown()
    old.server_close()
    case.srv=srv=case.enterContext(t.app.server(case.path,0,dict(old.providers)))
    srv.desktop=True
    srv.dispatch_owner=case.enterContext(t.dispatch_recovery.instance(case.path))
    threading.Thread(target=srv.serve_forever,args=(.01,),daemon=True).start()
    case.addCleanup(srv.shutdown)
    case.assertFalse(srv.text_checks)
    state=case.req('browse',dict(action='status',run=case.run))
    case.assertIsNone(state['page'])
    case.assertIsNone(state['controller'])


def trial(case,mode,delegated=False,family='chatgpt'):
    import native_windows as win
    exchange=t.protected.exchange
    start=win.start
    launched=[]
    calls=[]

    def interrupt():
        if mode.endswith('stop'):
            state=case.req('browse',dict(run=case.run,action='stop'))
            case.assertTrue(state['stopped'])
            case.assertEqual(bool(state.get('delivery_uncertain')),mode=='after-stop')
        elif mode.endswith('change'):
            case.change_link('url')

    @contextmanager
    def instrument(args,*rest,**kwargs):
        with start(args,*rest,**kwargs) as proc:
            if Path(args[0]).name.lower()=='codex.exe':
                launched.append(proc.pid)
                if mode.startswith('startup-'):
                    interrupt()
            yield proc

    def fake_provider(key,spec,text,effort):
        calls.append((key,spec,effort))
        case.assertEqual((key,spec,effort),(case.provider,case.spec,'default'))
        case.assertIn('Next chapter',text)
        for private in ('example.org','Private body','Private title','External',data['token'],case.run,
                        'private-owner-context','private-room-marker','private-third-context'):
            case.assertNotIn(private,text)
        if mode.startswith('after-'):
            interrupt()
        return 'Test','local','1' if mode=='unapproved' else '2',{}

    def restricted(*args,**kwargs):
        case.assertFalse(set(kwargs)-{'development'})
        if 'Choose one link' in args[2]:
            case.assertIn('Next chapter',args[2])
            for marker in ('private-owner-context','private-room-marker','private-third-context',
                           'Private body','External',case.run,data['token']):
                case.assertNotIn(marker,args[2])
        return exchange(*args,development=True)

    with t.patch.object(t.protected,'exchange',side_effect=restricted):
        owner=None
        if delegated:
            owner,third=case.delegated_room(family)
            case.srv.text_checks=frozenset()
            if family=='chatgpt':
                case.req('isolation',dict(action='check',client='codex',model=case.srv.providers[owner][1]))
        case.req('isolation',dict(action='check',client='codex',model=case.spec[1]))
        data=case.reader_grant(owner)
        if delegated:
            case.req('browser-choice',dict(data,actor=owner),400)
            case.req('browser-choice',dict(data,child=third),400)
            case.req('browser-choice',dict(data,labels=['private-owner-context']),400)
            case.req('browse',dict(action='delegate',run=case.run,version=data['version'],child=third),400)
            case.ask.assert_not_called()
        case.ask.side_effect=fake_provider
        approved=mode in ('allowed','open-change','fresh','restart')
        with t.patch.object(win,'start',side_effect=instrument):
            answer=case.req('browser-choice',data,200 if approved else 400)
            if approved:
                case.assertEqual((answer['index'],answer['isolated_client']),(2,'codex'))
                case.assertEqual(answer.get('via'),owner)
            case.req('browser-choice',data,400)
            case.fetch.assert_called_once()
            if mode=='open-change':
                interrupt()
            if mode=='restart':
                restart(case)
                case.req('browser-choice',data,400)
                # Recreate the same page, member and revision under a new service.
                # Even supplying the current epoch must not revive the old token.
                case.srv.text_checks=frozenset(('codex',spec[1]) for spec in case.srv.providers.values())
                previous_fetch=case.fetch
                new=case.reader_grant(owner)
                case.assertEqual(data['version'],new['version'])
                case.assertNotEqual(data['token'],new['token'])
                case.req('browser-choice',dict(data,epoch=new['epoch']),400)
                previous_fetch.assert_called_once()
            follow=case.reader_follow(data)
            opens=mode in ('allowed','fresh')
            case.req('browse',follow,200 if opens else 400)
            case.req('browse',follow,400)
            case.assertEqual(len(launched),1)
            case.assertEqual(case.fetch.call_count,1+int(opens))
            case.assertEqual(len(calls),int(not mode.startswith('startup-')))
            case.assertEqual(case.ask.call_count,len(calls))
            print(family,mode,'client launches',len(launched),'provider calls',len(calls),
                  'link opens',case.fetch.call_count-1,flush=True)


if __name__=='__main__':
    if sys.platform!='win32' or sys.argv[1:] not in (['--dev'],['--dev','--delegated'],['--dev','--cross']):
        raise SystemExit('Use --dev in a restricted Windows development session.')
    import native_windows
    if not native_windows.current():
        raise SystemExit('Restricted session required.')
    cases=('allowed','startup-stop','startup-change','after-stop','after-change',
           'open-change','unapproved','restart','fresh')
    schedule=([(f,n) for f in ('agy','claude','ollama') for n in
               ('allowed','startup-stop','after-stop','fresh')] if '--cross' in sys.argv
              else [('chatgpt',n) for n in cases])
    for family,name in schedule:
        test=t.IsolatedDesktop('test_reader_exact_approval_and_open_once')
        try:
            test.setUp()
            trial(test,name,len(sys.argv)>2,family)
        finally:
            test.doCleanups()
