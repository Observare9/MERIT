"""Trusted controller for single-use, data-only assignments. Never executes worker code."""
from contextlib import closing, contextmanager
from pathlib import Path
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import stat
import subprocess
import tempfile
import time

import dispatch_recovery
import merit

MAX_FILE = 65536
MAX_TOTAL = 262144
MAX_FILES = 32
SAFE_SUFFIX = {'.md','.txt','.py','.js','.ts','.css','.cpp','.hpp','.rs','.go','.java'}
DENIED = {'node_modules','private','credentials','secrets','out','dist','build','vendor',
          'hooks','logs','backups','config','target','scripts','tools','bin','venv','data',
          'test','tests','fixtures','setup.py','conftest.py','sitecustomize.py',
          'usercustomize.py','agents.md','claude.md','gemini.md','makefile','dockerfile'}
KEY_BEGIN = re.compile('-----BEGIN ', re.I)
KEY_END = re.compile('PRIVATE KEY', re.I)
SENSITIVE = re.compile(r'(?i)((?:gh[pousr]_|github_pat_|sk-|AIza)[\w-]{12,}'
                       r'|(?:password|secret|access.token|api.key|authorization)\s*[:=]\s*\S+)')
ID = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}')
GIT = (Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Git/cmd/git.exe'
       if os.name=='nt' else Path('/usr/bin/git'))


def require(ok, reason='Assignment refused'):
    if not ok:
        raise ValueError(reason)


def encode(data):
    return json.dumps(data,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False)


def digest(data):
    return hashlib.sha256(data if isinstance(data,bytes) else data.encode('utf8')).hexdigest()


def decode(raw):
    def unique(pairs):
        require(len(dict(pairs))==len(pairs),'Duplicate field')
        return dict(pairs)
    require(type(raw) is str and len(raw.encode())<=MAX_TOTAL*3)
    return json.loads(raw,object_pairs_hook=unique)


def text(value,limit):
    require(type(value) is str and len(value)<=limit and len(value.encode('utf8'))<=limit)
    require('\r' not in value.replace('\r\n',''))
    require(not SENSITIVE.search(value),'Sensitive or invalid input')
    # Search each line once for the first header, then once for its key label.
    for line in value.split('\n'):
        start=KEY_BEGIN.search(line)
        if start and KEY_END.search(line,start.end()):
            raise ValueError('Sensitive or invalid input')
    require(not re.search(r'[\u202a-\u202e\u2066-\u2069]',value))
    return merit.clean(value,limit)


def relative(path,*,file=True):
    require(type(path) is str and len(path)<=150,'Invalid path')
    parts=path.split('/')
    require(len(parts)<=12)
    for name in parts:
        lower=name.lower()
        require(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,75}',name)
                and not name.endswith('.') and lower not in DENIED
                and not re.fullmatch(r'(con|prn|aux|nul|com\d|lpt\d)(\..*)?',lower)
                and not re.search(r'(^|[._-])(secret|password|token|credential|auth|deploy|build|config|test|spec)s?([._-]|$)',lower),
                'Forbidden path or project control file')
    if file:
        require(Path(path).suffix.lower() in SAFE_SUFFIX,'Unsupported file type')
    return path


def plain(path):
    st=path.lstat()
    require(not stat.S_ISLNK(st.st_mode) and not getattr(st,'st_file_attributes',0)&0x400,
            'Links and reparse points are excluded')
    return st


def intake(source,plan):
    require(type(plan) is dict and set(plan)=={'worker','task','accept','exclude','inputs','edit','seconds','mode'})
    require(type(plan['worker']) is str and ID.fullmatch(plan['worker']))
    require(type(plan['seconds']) is int and 1<=plan['seconds']<=3600)
    require(plan['mode'] in ('review','proposal'))
    text(plan['task'],2400)
    for field in ('accept','exclude'):
        require(type(plan[field]) is list and 1<=len(plan[field])<=10)
        for entry in plan[field]:
            text(entry,320)
    for field in ('inputs','edit'):
        require(type(plan[field]) is list and len(plan[field])<=MAX_FILES)
        for item in plan[field]:
            relative(item,file=field=='edit')
        require(len(set(plan[field]))==len(plan[field]))
    require(bool(plan['edit'])==(plan['mode']=='proposal'))
    root=Path(source).absolute()
    require(root.resolve(strict=True)==root and stat.S_ISDIR(plain(root).st_mode))
    files={}
    names=set()
    total=0

    def visit(rel):
        nonlocal total
        relative(rel,file=False)
        p=root
        for component in rel.split('/'):
            p=p/component
            st=plain(p)
        require(p.resolve(strict=True)==p and rel.casefold() not in names and len(names)<128)
        names.add(rel.casefold())
        if stat.S_ISDIR(st.st_mode):
            for child in p.iterdir():
                visit(rel+'/'+child.name)
            return
        relative(rel)
        require(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_size<=MAX_FILE
                and len(files)<MAX_FILES,'Unsafe or oversized source')
        with p.open('rb') as fd:
            require(os.path.samestat(st,os.fstat(fd.fileno())))
            data=fd.read(MAX_FILE+1)
        total+=len(data)
        require(len(data)==st.st_size and total<=MAX_TOTAL and os.path.samestat(st,plain(p)))
        files[rel]=text(data.decode('utf8'),MAX_FILE)
    for requested in plan['inputs']:
        visit(requested)
    require(set(plan['edit'])<=files.keys(),'Only existing declared files may change')
    brief={'assignment':plan['task'],'acceptance':plan['accept'],
           'do_not':plan['exclude']+['Do not run commands, access accounts, or contact services.',
                                     'Return a proposal only. Do not apply any changes.'],
           'editable':plan['edit'],'files':files,
           'return':('JSON object with only changes mapping each editable path to complete replacement text.'
                     if plan['edit'] else 'Review text only.')}
    return brief


def git(folder,*args):
    # All callers use fresh controller-created repos. No hooks, user config,
    # author profile, inherited Git options, credential helpers or remotes.
    require(GIT.is_absolute() and GIT.is_file(),'Trusted Git executable unavailable')
    env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR') if k in os.environ}
    env.update(PATH=str(GIT.parent),GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,
               GIT_ATTR_NOSYSTEM='1',GIT_ALLOW_PROTOCOL='',GIT_TERMINAL_PROMPT='0',
               GIT_AUTHOR_NAME='MERIT Broker',GIT_COMMITTER_NAME='MERIT Broker',
               GIT_AUTHOR_EMAIL='broker@localhost',GIT_COMMITTER_EMAIL='broker@localhost',
               GIT_AUTHOR_DATE='2001-01-01T00:00:00Z',GIT_COMMITTER_DATE='2001-01-01T00:00:00Z')
    cmd=[str(GIT),'-c','core.hooksPath='+str(folder/'.git/no-hooks'),
         '-c','core.longpaths=true','-c','core.autocrlf=false','-c','core.fsmonitor=false','-c','commit.gpgSign=false',*args]
    result=subprocess.run(cmd,cwd=folder,env=env,timeout=10,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    require(result.returncode==0,'Git operation failed: '+args[0])
    return result.stdout


def commit(folder,run,agent,title):
    git(folder,'add','-f','--','.')
    git(folder,'commit','--allow-empty','-q','-m',title,'-m',
        f'MERIT-Run-ID: {run}\nMERIT-Agent: {agent}')
    return git(folder,'rev-parse','HEAD').decode('ascii').strip()


def materialize(root,run,files):
    # Restore is additive. Never run Git or follow paths in a returned tree.
    checkout=Path(tempfile.mkdtemp(prefix='copy-',dir=root))
    for name,value in files.items():
        path=checkout/relative(name)
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('xb') as out:
            out.write(value.encode())
    git(checkout,'init','-q','--template=','--initial-branch=review')
    require(not git(checkout,'remote'))
    base=commit(checkout,run,'controller','Assignment baseline')
    require(set(git(checkout,'ls-files','-z').decode().split('\0')[:-1])==set(files))
    return checkout,base


def render(root,run,agent,brief,base,changes):
    require(type(changes) is dict and changes and changes.keys()==set(brief['editable']),
            'Proposal scope changed')
    require(sum(len(text(v,MAX_FILE).encode()) for v in changes.values())<=MAX_TOTAL)
    require(all(brief['files'][p]!=value for p,value in changes.items()),'Empty change')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        checkout,original=materialize(Path(tmp),run,brief['files'])
        require(original==base,'Snapshot changed')
        for name,value in changes.items():
            (checkout/relative(name)).write_bytes(value.encode())
        head=commit(checkout,run,agent,'Proposed contribution for review')
        require(set(git(checkout,'diff','--name-only','-z',base,head).decode().split('\0')[:-1])==set(changes))
        patch=git(checkout,'format-patch','--stdout','--no-signature','-1',head)
        require(patch and len(patch)<=2_000_000)
        return head,patch


class Assignment:
    """Trusted-side state. Workers receive just the brief as data, never this object."""
    def __init__(self,folder):
        self.root=Path(folder).absolute()
        require(self.root.resolve(strict=True)==self.root and re.fullmatch('[0-9a-f]{32}',self.root.name))
        self.run=self.root.name
        self.path=self.root/'controller.db'
        require(stat.S_ISREG(plain(self.path).st_mode) and self.path.stat().st_nlink==1)

    @classmethod
    def prepare(cls,source,plan,store):
        brief=intake(source,plan)
        store=Path(store).absolute()
        require(store.resolve()==store and not store.is_relative_to(Path(source).resolve()),
                'Keep controller storage outside the input tree')
        store.mkdir(parents=True,exist_ok=True,mode=0o700)
        root=store/secrets.token_hex(16)
        root.mkdir(mode=0o700)
        brief['reference']=root.name
        checkout,base=materialize(root,root.name,brief['files'])
        packet=encode(brief)
        (root/'controller.db').touch(mode=0o600,exist_ok=False)
        task=cls(root)
        with task.transaction() as db:
            db.execute('''CREATE TABLE job(agent,packet,baseline,ttl,state,lease,start,deadline,
                       output BLOB,revision)''')
            db.execute('''CREATE TABLE receipts(seq INTEGER PRIMARY KEY,request_id UNIQUE,
                       action,result,checksum)''')
            db.execute('INSERT INTO job VALUES(?,?,?,?,?,NULL,NULL,NULL,NULL,NULL)',
                       (plan['worker'],packet,base,plan['seconds'],'ready'))
            task.log(db,'baseline',dict(commit=base,copy=checkout.name,prompt_hash=digest(packet),
                     ttl=plan['seconds'],files={k:digest(v) for k,v in brief['files'].items()}))
        (root/'brief.json').write_bytes(packet.encode())
        return task

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path,timeout=5)) as db:
            db.row_factory=sqlite3.Row
            db.execute('PRAGMA synchronous=FULL')
            db.execute('BEGIN IMMEDIATE')
            with db:
                yield db

    def log(self,db,action,detail):
        row=db.execute('SELECT seq,checksum FROM receipts ORDER BY seq DESC LIMIT 1').fetchone()
        n,prev=(row['seq']+1,row['checksum']) if row else (1,'')
        job=db.execute('SELECT agent,packet,state FROM job').fetchone()
        request=f'assignment-{self.run}-{n}'
        entry=encode(dict(at_ns=time.time_ns(),previous=prev,state=job['state'],detail=detail))
        checksum=dispatch_recovery.checksum(self.run,request,job['agent'],digest(job['packet']),action,n,entry)
        db.execute('INSERT INTO receipts VALUES(?,?,?,?,?)',(n,request,action,entry,checksum))

    def verify(self,db):
        job=db.execute('SELECT * FROM job').fetchone()
        require(job and ID.fullmatch(job['agent']))
        prev=''
        rows=[]
        for n,r in enumerate(db.execute('SELECT * FROM receipts ORDER BY seq'),1):
            result=decode(r['result'])
            require(r['seq']==n and r['request_id']==f'assignment-{self.run}-{n}'
                    and result['previous']==prev and r['checksum']==dispatch_recovery.checksum(
                    self.run,r['request_id'],job['agent'],digest(job['packet']),r['action'],n,r['result']),
                    'Invalid receipt chain')
            prev=r['checksum']
            rows.append(dict(run=self.run,provider=job['agent'],digest=digest(job['packet']),
                             recipient=r['action'],answer=r['result'],request_id=r['request_id'],seq=n,checksum=prev))
        require(rows and result['state']==job['state'],'Missing or incomplete receipts')
        origin=decode(rows[0]['answer'])['detail']
        require(origin['commit']==job['baseline'] and origin['ttl']==job['ttl'])
        if job['state']=='review':
            final=next(r for r in rows if r['recipient']=='review')
            details=decode(final['answer'])['detail']
            require(details['output']==digest(job['output']) and details['revision']==job['revision'])
        return job,rows

    def issue(self,*,unattended=False):
        with self.transaction() as db:
            job,_=self.verify(db)
            if job['state']!='ready':
                self.log(db,'deny',dict(reason='already issued'))
                return None
            require(type(unattended) is bool)
            if unattended and decode(job['packet'])['editable']:
                self.log(db,'deny',{'reason':'unattended write'})
                return None
            ticket=secrets.token_urlsafe(32)
            now=time.time()
            end=now+job['ttl']
            db.execute("UPDATE job SET state='issued',lease=?,start=?,deadline=?",
                       (digest(ticket),now,end))
            self.log(db,'issue',dict(expires=end,steps=2,spend=0,network=[],shell=[],
                                     unattended=unattended))
        return Lease(self,ticket,time.monotonic()+job['ttl'])

    def revoke(self):
        with self.transaction() as db:
            job,_=self.verify(db)
            if job['state'] in ('ready','issued','working','rendering'):
                db.execute("UPDATE job SET state='revoked',lease=NULL")
                self.log(db,'revoke',{})
                return True
            return False

    def restore(self):
        self.revoke()
        with self.transaction() as db:
            job,_=self.verify(db)
            brief=decode(job['packet'])
            folder,base=materialize(self.root,self.run,brief['files'])
            require(base==job['baseline'],'Restore mismatch')
            require(all((folder/name).read_bytes()==value.encode() for name,value in brief['files'].items()))
            self.log(db,'restore',dict(copy=folder.name,commit=base))
            return folder

    def receipts(self):
        with self.transaction() as db:
            return self.verify(db)[1]

    def export(self):
        with self.transaction() as db:
            job,_=self.verify(db)
            require(job['state']=='review','No reviewed-format contribution')
            suffix='.patch' if job['revision'] else '.txt'
            location=self.root/('review-'+secrets.token_hex(6)+suffix)
            with location.open('xb') as out:
                out.write(job['output'])
            self.log(db,'export',dict(output=digest(job['output'])))
            return location


class Lease:
    """In-memory capability held by the controller. Never serialize to model input."""
    def __init__(self,task,ticket,deadline):
        self.task=task
        self._ticket=ticket
        self._until=deadline

    def _valid(self,job):
        return (job['lease'] and hmac.compare_digest(job['lease'],digest(self._ticket))
                and job['start']<=time.time()<job['deadline'] and time.monotonic()<self._until)

    def check_active(self):
        with self.task.transaction() as db:
            job,_=self.task.verify(db)
            require(job['state']=='working' and self._valid(job),'Assignment expired or stopped')

    def request(self,operation,payload=None):
        task=self.task
        refused=False
        with task.transaction() as db:
            job,_=task.verify(db)
            if not self._valid(job):
                if job['lease']==digest(self._ticket):
                    db.execute("UPDATE job SET state='expired',lease=NULL")
                task.log(db,'deny',dict(reason='invalid or expired lease'))
                refused=True
            elif operation=='read' and payload is None and job['state']=='issued':
                db.execute("UPDATE job SET state='working'")
                task.log(db,'read',dict(prompt_hash=digest(job['packet'])))
                return job['packet']
            elif operation=='submit' and job['state']=='working' and type(payload) is str and len(payload)<=MAX_TOTAL*3:
                db.execute("UPDATE job SET state='rendering'")
                task.log(db,'submit',dict(response_hash=digest(payload)))
            else:
                db.execute("UPDATE job SET state='denied',lease=NULL")
                task.log(db,'deny',dict(reason='out of scope',action_hash=digest(str(operation))))
                refused=True
        require(not refused,'Outside assignment or no valid lease')
        try:
            brief=decode(job['packet'])
            if brief['editable']:
                data=decode(payload)
                require(type(data) is dict and set(data)=={'changes'})
                revision,output=render(task.root,task.run,job['agent'],brief,job['baseline'],data['changes'])
            else:
                revision,output=None,text(payload,8192).encode()
        except Exception:
            with task.transaction() as db:
                db.execute("UPDATE job SET state='denied',lease=NULL WHERE state='rendering'")
                task.log(db,'deny',dict(reason='invalid contribution or renderer failure'))
            raise ValueError('Rejected contribution') from None
        with task.transaction() as db:
            current,_=task.verify(db)
            if current['state']!='rendering' or not self._valid(current):
                db.execute("UPDATE job SET state='expired',lease=NULL WHERE state='rendering'")
                task.log(db,'deny',dict(reason='late result'))
                refused=True
            else:
                db.execute("UPDATE job SET state='review',lease=NULL,output=?,revision=?",(output,revision))
                task.log(db,'review',dict(output=digest(output),revision=revision))
        require(not refused,'Stopped or expired before publication')
        return digest(output)


def text_receipt(run,key,provider,client,prompt,answer,meta,*,specialist):
    """File-free variant. Existing desktop ownership, Stop and budget checks still apply."""
    require(client and meta.get('verified_text') is True
            and meta.get('isolated_client')==client,'Missing protected transport receipt')
    text(prompt,48000)
    text(answer,1600 if specialist else 32768)
    require(len(answer.strip())<= (400 if specialist else 8192),'Assignment response too long')
    if 'output' in meta and meta['output'] is not None:
        require(type(meta['output']) is int and 0<=meta['output']<=1200,'Output limit exceeded')
    return dict(protocol='assignment-v1',run=run,request_id=key,provider=provider,
                client=client,prompt_hash=digest(prompt),output_hash=digest(answer),
                mode='review',files=0,dispatches=1,tools_allowed=0)


def templates():
    """Controller-owned templates. Never let the worker supply a command."""
    return {'claude-settings':{
                'permissions':{'defaultMode':'dontAsk','deny':['Bash','Read','Write','Edit','WebFetch',
                                                             'WebSearch','Agent','NotebookEdit','mcp__*']},
                'hooks':{'PreToolUse':[{'matcher':'.*','hooks':[
                    {'type':'command','command':'exit 2','timeout':5,'onFailure':'block'}]}]}},
            't3-project-defaults':{'defaultRuntimeMode':'approval-required'},
            't3-new-thread':{'runtimeMode':'approval-required','interactionMode':'plan',
                             'workspace':{'type':'root'}}}


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    subs=parser.add_subparsers(dest='op',required=True)
    prepare=subs.add_parser('prepare')
    prepare.add_argument('source',type=Path)
    prepare.add_argument('manifest',type=Path)
    prepare.add_argument('store',type=Path)
    for op in ('receipts','restore','revoke','export'):
        subs.add_parser(op).add_argument('folder',type=Path)
    proposal=subs.add_parser('import-proposal')
    proposal.add_argument('folder',type=Path)
    proposal.add_argument('response',type=Path)
    subs.add_parser('templates')
    args=parser.parse_args()
    if args.op=='templates':
        print(json.dumps(templates(),indent=2))
    elif args.op=='prepare':
        require(args.manifest.stat().st_size<32768)
        plan=decode(args.manifest.read_text('utf8'))
        # Offline imports have no authenticated worker identity.
        require(plan.get('worker')=='unverified','Use worker unverified for offline imports')
        print(Assignment.prepare(args.source,plan,args.store).root)
    else:
        task=Assignment(args.folder)
        if args.op=='import-proposal':
            with task.transaction() as db:
                job,_=task.verify(db)
                require(job['agent']=='unverified','Offline imports cannot claim model identity')
            info=plain(args.response)
            require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=MAX_TOTAL*3)
            lease=task.issue()
            require(lease is not None)
            lease.request('read')
            try:
                with args.response.open('rb') as f:
                    lease.request('submit',f.read(MAX_TOTAL*3+1).decode('utf8'))
            except BaseException:
                task.revoke()
                raise
            print(task.export())
        elif args.op=='receipts':
            for row in task.receipts():
                print(encode(row))
        elif args.op=='export':
            print(task.export())
        elif args.op=='restore':
            print(task.restore())
        else:
            print('Revoked' if task.revoke() else 'Already closed')


if __name__=='__main__':
    main()
