"""Owner-operated, offline import. Never invoked by a browser or agent tool."""
from pathlib import Path
from contextlib import closing
from collections import Counter
import argparse
import re
import history
import history_sources
import merit

import sqlite3
def fields(buf):
 pos=0
 def var():
  nonlocal pos
  n=0
  for i in range(10):
   v=buf[pos];pos+=1
   n|=(v&127)<<(i*7)
   if v<128:return n
  raise ValueError()
 while pos<len(buf):
  n=var(); k,w=n>>3,n&7
  if not k:raise ValueError()
  if w==0:v=var()
  elif w in (1,5,2):
   length=var() if w==2 else (8 if w==1 else 4)
   v=buf[pos:pos+length];pos+=length
   if len(v)!=length:raise ValueError()
  else:raise ValueError()
  yield k,v

def visible_step(kind, raw):
    # Version-dependent Antigravity step payload. Require the explicit user
    # text field, or two agreeing display and answer fields. Never search
    # arbitrary strings, tool events, metadata or reasoning for a fallback.
    if kind not in (14,15) or not isinstance(raw,bytes) or len(raw)>16*1024**2:
        return None
    step=dict(fields(raw))
    if step.get(1)!=kind:
        return None
    parts=dict(fields(step[19 if kind==14 else 20]))
    body=parts.get(2 if kind==14 else 1)
    if not isinstance(body,bytes) or not body:
        return None
    if kind==15 and (parts.get(8)!=body or 7 in parts):
        return None
    role='user' if kind==14 else 'assistant'
    text=history_sources._visible(role,body.decode('utf-8'))
    return (role,text) if text else None


def antigravity_file(path,counters):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED,0)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,16777216)
        turns=[]
        for kind,raw in db.execute('SELECT step_type,step_payload FROM steps WHERE step_type IN (14,15) ORDER BY idx'):
            try:
                turn=visible_step(kind,raw)
                if turn:
                    turns.append(turn)
                else:
                    counters['not_display_text']+=1
            except (KeyError,TypeError,ValueError,IndexError,UnicodeError):
                counters['unsupported_steps']+=1
        if turns:
            title=next((t.splitlines()[0][:140] for r,t in turns if r=='user'),'Conversation')
            yield 'Antigravity',title,turns


def native_files(source):
    for kind,base,pattern in [('antigravity','.gemini/antigravity/conversations','*.db'),
            ('antigravity','.gemini/antigravity-cli/conversations','*.db'),
            ('claude-code','.claude/projects','*/*.jsonl'),
            ('codex','.codex/sessions','**/*.jsonl*'),
            ('codex','.codex/archived_sessions','**/*.jsonl*')]:
        if source!=kind:
            continue
        root=Path.home()/base
        if not root.is_dir() or root.resolve()!=root:
            continue
        for f in sorted(root.glob(pattern), key=lambda x:x.stat().st_mtime):
            if f.is_file() and f.resolve()==f and f.suffix in ('.zst','.jsonl','.db'):
                yield f


def filtered(records, stats, only_flagged=False):
    for label,title,turns in records:
        safe=[(r,t) for r,t in turns if not history._sensitive(t)]
        changed=len(safe)!=len(turns) or history._sensitive(title)
        if only_flagged and not changed:
            continue
        if changed:
            stats['omitted_messages']+=len(turns)-len(safe)
            title=next((t.splitlines()[0][:140] for r,t in safe if r=='user' and t.strip()),label)
        yield label,title,safe


def scan(db,source,*,only_flagged=False):
    stats=Counter()
    for f in native_files(source):
        stats['files']+=1
        try:
            records=(antigravity_file(f,stats) if source=='antigravity' else
                     history_sources.path_records(source,f,stats))
            result=history._store(db,filtered(records,stats,only_flagged))
            stats.update({k:v for k,v in result.items() if type(v)==int})
        except (OSError,ValueError,sqlite3.Error):
            stats['failed_files']+=1
    return dict(stats)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    arg=parser.add_mutually_exclusive_group(required=True)
    arg.add_argument('--native',choices=('antigravity','claude-code','codex'))
    arg.add_argument('--export',type=Path)
    args=parser.parse_args()
    with closing(merit.connect(Path(__file__).resolve().parent/'data'/'MERIT.db',True)) as db:
        history.setup(db)
        if args.native:
            print(scan(db,args.native))
        else:
            stats=history.ingest_path(db,'auto',args.export)
            print({k:v for k,v in stats.items() if type(v)==int})


if __name__=='__main__':
    main()
