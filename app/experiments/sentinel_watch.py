"""One offline Sentinel stream per database. No network, journal, or device writes."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import secrets
import sqlite3
import sys

HERE=Path(__file__).resolve()
if HERE.is_file():  # A portable archive must not import from its enclosing folder.
    sys.path.insert(0,str(HERE.parents[1]))
from sentinel import telemetry as t


def require(ok,message):
    if not ok:
        raise ValueError(message)


def encode(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


@contextmanager
def connection(path):
    with closing(sqlite3.connect(path,timeout=4)) as db:
        db.execute('PRAGMA synchronous=FULL')
        db.row_factory=sqlite3.Row
        yield db


@contextmanager
def transaction(db):
    require(not db.in_transaction,'Dedicated connection required')
    with db:
        db.execute('BEGIN IMMEDIATE')
        yield


def watch(path,*,temperature_f=None,humidity_pct=None):
    limits=t.assess([],now=0,temperature_f=temperature_f,humidity_pct=humidity_pct)['limits']
    with connection(path) as db:
        with transaction(db):
            db.execute('CREATE TABLE IF NOT EXISTS stream(id INTEGER PRIMARY KEY CHECK(id=1),state TEXT NOT NULL)')
            db.execute('''CREATE TABLE IF NOT EXISTS notices(
                n INTEGER PRIMARY KEY, uid TEXT UNIQUE NOT NULL, body TEXT NOT NULL,
                state TEXT NOT NULL CHECK(state IN ('pending','uncertain','confirmed')))''')
            db.execute('''CREATE TABLE IF NOT EXISTS preview(
                n INTEGER PRIMARY KEY, episode TEXT NOT NULL, at_s INTEGER NOT NULL,
                kind TEXT NOT NULL, reasons TEXT NOT NULL)''')
            state=dict(limits=limits,row=None,time=-1,high=-1,barrier=-1,latest=[None,None],
                       status='unknown',issues=[],active=[],incident=None,conflict=False,
                       prior_active=[])
            db.execute('INSERT OR IGNORE INTO stream VALUES(1,?)',(encode(state),))
            require(load(db)['limits']==limits,'Start a new snapshot for changed limits')


def load(db):
    return json.loads(db.execute('SELECT state FROM stream WHERE id=1').fetchone()[0])


def preview(db,s,at):
    """Offline phone preview. The full notices and their receipt states remain independent."""
    episode=s.get('episode')
    reasons=set(s['active'])
    if s['status']=='healthy':
        if not episode:
            return
        stamp=s['row'][1]
        episode.pop('waiting_for_link',None)
        if stamp<=episode.get('cached_at',-1):
            return
        if episode['first_good'] is None:
            episode['first_good']=stamp
            return
        if stamp<=episode['first_good']:
            return
        kind='recovery'
        s['episode']=None
    else:
        if not episode:
            episode=dict(id=secrets.token_hex(16),seen=[],first_good=None)
            s['episode']=episode
            kind='alert'
        else:
            episode['first_good']=None
            reasons.difference_update(episode['seen'])
            kind='escalation'
        # Limit the claim to reported times. A valid but delayed reading can
        # update the raw view without proving acquisition after reconnection.
        poll,stamp,collector,usb=s['row'][:4]
        if collector is False or usb is False:
            episode['waiting_for_link']=True
            episode.pop('cached_at',None)
        elif collector is True and usb is True and poll==at and episode.pop('waiting_for_link',False):
            if stamp is None or stamp<=s['barrier']:
                episode['cached_at']=poll
        if kind=='escalation' and not reasons:
            return
        episode['seen'].extend(sorted(reasons))
    db.execute('INSERT INTO preview(episode,at_s,kind,reasons) VALUES(?,?,?,?)',
               (episode['id'],at,kind,encode(sorted(reasons) or s['issues'])))


def preview_counts(db):
    counts=dict(db.execute('SELECT kind,count(*) FROM preview GROUP BY kind'))
    return dict(alerts=counts.get('alert',0),escalations=counts.get('escalation',0),
                recoveries=counts.get('recovery',0),open=bool(load(db).get('episode')))


def observe(db,s,at):
    row=s['row']
    status,issues=t._state(row,at,s['limits'],s['conflict'],s['high'],s['barrier'])
    prior=s['status']
    active=s['active']
    if status in ('healthy','excursion'):
        active=issues.copy()
    elif issues!=['awaiting_new_sample']:
        s['barrier']=max(s['barrier'],at)
    # Preserve a change in the failing connection or missing channel without
    # opening a second incident just because a timer also elapsed.
    def failures(items):
        return {x for x in items if x.endswith(('_offline','_disconnected','_unknown'))}
    changed=(status,active)!=(prior,s['active']) or failures(issues)!=failures(s['issues'])
    s.update(status=status,issues=issues,active=active)
    preview(db,s,at)
    if not changed or (status=='healthy' and not s['incident']):
        return
    uid=secrets.token_hex(16)
    if not s['incident']:
        s['incident']=uid
        kind='incident'
    else:
        kind='recovery' if status=='healthy' else 'update'
    body=dict(id=uid,incident=s['incident'],kind=kind,status=status,issues=issues,at_s=at,
              active=active,held=bool(active and status!='excursion'))
    db.execute("INSERT INTO notices(uid,body,state) VALUES(?,?,'pending')",(uid,encode(body)))
    if status=='healthy':
        s['incident']=None


def advance(db,s,until):
    if s['row'] is None or until<=s['time']:
        return
    scrape,sample=s['row'][:2]
    deadlines={scrape+2*t.SCRAPE_S+1}
    if sample is not None:
        deadlines.add(sample+2*t.SAMPLE_S+1)
    for at in sorted(deadlines):
        if s['time']<at<=until:
            observe(db,s,at)


def update(db,now,data=None):
    """One whole scrape or a clock tick. A late scrape cannot rewrite the current view."""
    require(t._timestamp(now),'Invalid evaluation time')
    with transaction(db):
        s=load(db)
        require(now>=s['time'],'Evaluation clock moved backward')
        if data is not None:
            row=list(t._validate(data,now))
            scrape,sample=row[:2]
            old=s['row']
            if old!=row:
                require(scrape>=s['time'],'Late scrape refused')
                advance(db,s,scrape-1)
                collision=bool(old and old[0]==scrape)
                if sample is not None and sample>=s['high']:
                    if sample>s['high']:
                        if not collision:
                            s['prior_active']=s['active'].copy()
                        s.update(high=sample,latest=[None,None],conflict=False)
                    for i,v in enumerate(row[4:]):
                        if v is not None:
                            seen=s['latest'][i]
                            collision|=seen is not None and seen!=v
                            if seen is None:
                                s['latest'][i]=v
                if collision:
                    # A contradictory second report invalidates a tentative clear.
                    s['active']=list(dict.fromkeys(s['prior_active']+s['active']))
                s.update(row=row,time=scrape,conflict=collision or s['conflict'])
                observe(db,s,scrape)
        if s['row'] is not None:
            advance(db,s,now)
            if now>s['time']:
                # A timer tick can age a reading. It cannot certify a new acquisition.
                status,issues=t._state(s['row'],now,s['limits'],s['conflict'],s['high'],s['barrier'])
                if status!=s['status']:
                    observe(db,s,now)
                else:
                    s['issues']=issues
        s['time']=now
        db.execute('UPDATE stream SET state=? WHERE id=1',(encode(s),))
        return summary(s)


def summary(s):
    return dict(status=s['status'],issues=s['issues'],active=s['active'],
                held=bool(s['active'] and s['status']!='excursion'))


def report(db):
    counts={r[0]:r[1] for r in db.execute('SELECT state,count(*) FROM notices GROUP BY state')}
    return summary(load(db))|dict(notices=counts)


def claim(db):
    """Only the oldest unresolved alert can progress. Uncertain blocks later notices."""
    with transaction(db):
        row=db.execute("SELECT * FROM notices WHERE state!='confirmed' ORDER BY n LIMIT 1").fetchone()
        if not row or row['state']!='pending':
            return None
        db.execute("UPDATE notices SET state='uncertain' WHERE n=?",(row['n'],))
        return json.loads(row['body'])


def confirm(db,notice,receipt):
    require(type(receipt) is dict and encode(receipt)==encode(notice),'Missing or mismatched receipt')
    with transaction(db):
        changed=db.execute("""UPDATE notices SET state='confirmed'
            WHERE uid=? AND body=? AND state='uncertain'""",(notice['id'],encode(notice))).rowcount
        require(changed==1,'No matching uncertain event')


def witness(path,operation,notice):
    """Separate disposable local sink. A read-only lookup cannot create a notice."""
    require(operation in ('store','lookup'),'Invalid operation')
    key=notice['id']
    with connection(path) as db:
        with transaction(db):
            db.execute('CREATE TABLE IF NOT EXISTS received(uid TEXT PRIMARY KEY, body TEXT NOT NULL)')
            if operation=='store':
                db.execute('INSERT OR IGNORE INTO received VALUES(?,?)',(key,encode(notice)))
            row=db.execute('SELECT body FROM received WHERE uid=?',(key,)).fetchone()
            if row is None:
                return None
            require(row[0]==encode(notice),'Conflicting notice')
            return json.loads(row[0])
