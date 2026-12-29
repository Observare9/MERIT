"""Windows rehearsal. Real Claude Code executable, local scripted provider only."""
from contextlib import ExitStack, contextmanager, nullcontext
import ctypes as c
import mmap
from pathlib import Path
import struct
import sys
import tempfile
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(HERE),str(ROOT)]
import assignment_envelope as broker
import assignment_budget as budget
import native_windows as win
import os_launch
import protected_text
import win_trace as trace
import win_trace_lab as lab
from assignment_envelope import require,digest,encode,decode

# Only these literal single messages, never the parent file, reach a worker.
MESSAGES=(
 ('app','Could not prepare context. No model was contacted. Your draft is still here.',
  'Your draft is safe. No model was contacted because context preparation failed.'),
 ('app','No receipt. Check your chat before trying again.',
  'No receipt arrived. Check the chat before you try again.'),
 ('artifacts','Choose a complete answer of up to 65,536 characters.',
  'Select a complete answer with 65,536 characters or fewer.'),
 ('browse','Browser changed. Action cancelled.',
  'The browser changed, so the action was cancelled.'),
 ('browse','Page changed. Review the links again.',
  'The page changed. Check the links again.'),
 ('fleet','This model is unavailable in the current chat.',
  'This model is unavailable in this chat.'),
 ('picker','Participants changed. Reopen effort settings.',
  'The participants changed. Open effort settings again.'),
 ('portable','Invalid journal bundle. Nothing was saved.',
  'Nothing was saved. The journal bundle is invalid.'),
 ('screen_view','Screen preview ended after 5 minutes.',
  'The 5 minute screen preview has ended.'),
 ('team','Already sent requests may still complete.',
  'Requests already sent may still finish.'),
)

PROBE=r"""
import ctypes as c,sys
from pathlib import Path
k=c.WinDLL('kernel32',use_last_error=True)
k.CreateFileW.restype=c.c_void_p
def access(path,mode):
    h=k.CreateFileW(path,c.c_ulong(mode),1,None,3,128,None)
    if h==c.c_void_p(-1).value: return c.get_last_error()
    k.CloseHandle(c.c_void_p(h))
    return 0
private,visible=sys.argv[1:]
if Path(visible).read_bytes()!=b'public': raise RuntimeError()
print(access(private,0x80000000),access(private,0x40000000),access(visible,0x40000000))
"""


def validate(original,response):
    import re
    result=decode(response)
    require(type(result) is dict and set(result)=={'changes'})
    changes=result['changes']
    require(type(changes) is dict and set(changes)=={'message.txt'})
    value=changes['message.txt']
    require(type(value) is str and value!=original and value==value.strip() and
            re.fullmatch(r'[A-Z][A-Za-z0-9 ,.?%{}_-]{6,98}[.!?]',value),'Invalid wording')
    def tokens(s):
        return re.findall(r'\{[A-Za-z_]\w*\}|%[sd]|\d[\d,]*|[{}%]',s)
    require(tokens(value)==tokens(original),'Numbers or placeholders changed')
    return value


def prepare(folder):
    tasks=[]
    for i,(module,original,_) in enumerate(MESSAGES):
        require(original in (ROOT/'web'/(module+'.js')).read_text('utf8'),'Message changed')
        src=folder/f'input-{i+1}'
        src.mkdir()
        (src/'message.txt').write_bytes(original.encode())
        plan=dict(worker='offline-claude-client',task='Rewrite this desktop message in plain English.',
                  accept=['Preserve the meaning, all numbers and placeholders.',
                          'One line, 100 characters maximum, plain text. Return raw JSON only.'],
                  exclude=['Do not add links or markup.'],inputs=['message.txt'],
                  edit=['message.txt'],mode='proposal',seconds=150)
        tasks.append(broker.Assignment.prepare(src,plan,folder/'controller'))
    return tasks


def check_probe(probe):
    require(probe.wait(10000)==0 and probe.stdout.read(64).strip()==b'5 5 5'
            and not probe.stderr.read(1),'Missing file access denial')


@contextmanager
def observed(mem,n,pins,identities,evidence):
    original_container,original_watch=win.container,win.watch
    relay=trace.AssignmentCounts.relays[n]
    slots=iter((22+n,relay,relay+1))
    win.k.OpenProcess.restype=win.HANDLE

    @contextmanager
    def watch(pid,**opts):
        i=next(slots)
        handle=win.HANDLE(win.k.OpenProcess(0x1000,False,pid))
        win.check(handle)
        pins.callback(win.k.CloseHandle,handle)
        require(win.token(handle)==(True,identity[1],0),'Unexpected suspended identity')
        port=opts.get('ports',{}).get('tcp4',0)
        require(bool(port)==(i==relay+1))
        if port:
            struct.pack_into('<I',mem,32+relay*trace.ROW.size+4,port)
        lab.mark(mem,i,pid,port)
        try:
            with original_watch(pid,**opts) as peak:
                yield peak
        finally:
            lab.finish(mem,i)

    @contextmanager
    def scope(development):
        nonlocal identity
        require(not development)
        with original_container(False) as item:
            identity,code,work,private,python,env=item
            sid=digest(identity[1])
            require(sid not in identities)
            identities.add(sid)
            visible=code/'visible.txt'
            for path in (private,visible):
                with path.open('r+b') as f:
                    require(bool(f.read()))
            with win.start([python,'-I','-B','-S','-c',PROBE,private,visible],work,env,identity,
                           lambda pid: watch(pid)) as probe:
                probe.stdin.close()
                check_probe(probe)
            evidence.update(profile_hash=sid,capabilities=0,job_process_limit=1,
                            private_read=5,private_write=5,code_write=5)
            yield item
        require(next(slots,None) is None)
        evidence.update(profile_closed=True)
    identity=None
    with patch.object(win,'container',scope),patch.object(win,'watch',watch):
        yield


def run(mem,dev):
    require(win.current()==dev and not c.WinDLL('shell32.dll',winmode=0x800).IsUserAnAdmin(),
            'Use the normal desktop session, never administrator')
    require(os_launch.app.desktop_fingerprint(ROOT)==os_launch.BUILD,'Build changed')
    if not dev:
        trace.layout()
        require(not any(mem[:]),'Existing lab')
        mem[:8]=b'MERIT-E1'
        mem[8]=1
        input('Lab waiting. Start the separate observer. Press Enter HERE only after Observer ready. ')
        mem[8]=2
        lab.burst(mem,0)
    parent=ROOT/'out'
    parent.mkdir(exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='wording-',dir=parent)).resolve()
    print('Local review folder',folder,flush=True)
    tasks=prepare(folder)
    packets=[(t.root/'brief.json').read_text('utf8') for t in tasks]
    identities=set()
    report=['# Desktop wording rehearsal','','Scripted replies only. No live Claude model calls.',
            'Development session only.' if dev else 'Check the independent observer separately.','']
    with ExitStack() as pins,budget.session(tasks,packets) as call:
        for i,t in enumerate(tasks):
            evidence={}
            _,original,sample=MESSAGES[i]
            lease=t.issue()
            try:
                packet=lease.request('read')
                require(packet==packets[i])
                answer=encode({'changes':{'message.txt':sample}})
                scope=nullcontext() if dev else observed(mem,i,pins,identities,evidence)
                with scope:
                    result=protected_text.exchange('claude',budget.MODEL,packet,
                            lambda:call(i,packet,answer),lease.check_active,development=dev)
                require(result[2]==answer and validate(original,result[2])==sample)
                if not dev:
                    require(evidence.get('profile_closed') and result[3]['network_observation']['paired'])
                budget.record(t,'worker-check',mode='developer' if dev else 'fresh-profile',
                              client_sha256=win.CLIENTS['claude'][1],build=os_launch.BUILD,
                              external_trace='separate',**evidence,**result[3])
                proof=lease.request('submit',result[2])
                artifact=t.export()
                restored=t.restore()
                require(proof==digest(artifact.read_bytes()) and
                        (restored/'message.txt').read_bytes()==original.encode())
                broker.git(restored,'apply','--check',str(artifact))
                report.extend([f'## {i+1}. {original}',sample,'',
                               f'[{t.run}]({artifact.relative_to(folder).as_posix()})',proof,''])
                print('Checked',i+1,'of 10. Scripted response, patch and restore OK.',flush=True)
            except BaseException:
                t.revoke()
                raise
    receipts=tasks[0].receipts()
    require(receipts[-1]['recipient']=='credential-revoked')
    for t in tasks:
        names=[r['recipient'] for r in t.receipts()]
        require(all(names.count(k)==1 for k in ('reserve','mock-response','worker-check','review','restore')))
    (folder/'Review.md').write_text('\n'.join(report),encoding='utf8')
    if not dev:
        require(len(identities)==10)
        lab.burst(mem,19)
        mem[8]=3
    print('10 client rehearsals. Mock credential revoked. Zero paid calls.')
    print('Development only. No fresh profile evidence.' if dev else
          '10 fresh profiles closed. Compare the separate network verdict.')


if __name__=='__main__':
    if sys.argv[1:]==['--dev']:
        run(None,True)
    elif sys.argv[1:]==['--lab']:
        with mmap.mmap(-1,trace.SIZE,tagname=trace.ASSIGN_NAME) as mem:
            require(not any(mem[:]),'Existing lab')
            try:
                run(mem,False)
            except BaseException:
                mem[8]=4
                raise
    else:
        raise SystemExit('Use --dev or --lab. Offline only.')
