// Run with node test_portable.js. Optional --python checks both sides of the bundle format.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const crypto = require('node:crypto').webcrypto;
const assert = require('node:assert/strict');
const source = fs.readFileSync(path.join(__dirname,'web','portable.js'),'utf8');
const seed = {skills:[],example:[['GitHub','sample','Check source.']]};

function newStore() {
  const records = new Map();
  return {
    getItem: key => records.get(key) ?? null,
    setItem(key,value) {
      if (this.full) throw Error('Quota');
      records.set(key,value);
    },
    removeItem: key => records.delete(key)
  };
}
function open(storage) {
  const window = {MERIT_SEED:seed,crypto,localStorage:storage};
  vm.runInNewContext(source,{window,TextEncoder,URLSearchParams});
  return window.portableApi;
}
function roundTrip(bundle) {
  const {spawnSync} = require('node:child_process');
  const code = String.raw`
import json, sys, sqlite3, merit, knowledge
bundle=json.loads(sys.stdin.buffer.read().decode('utf-8'))
db=sqlite3.connect(':memory:')
db.row_factory=sqlite3.Row
db.executescript(merit.SCHEMA)
db.execute("INSERT INTO project VALUES(1,'Desktop')")
knowledge.setup(db)
result=knowledge.import_bundle(db,bundle)
assert result['untrusted_checkpoints']==1
assert result['documents']==1
assert db.execute("SELECT COUNT(*) FROM events WHERE kind='checkpoint'").fetchone()[0]==0
run=merit.create(db,"Desktop test")
seq=merit.record(db,run,"Test","notice","A Python observation")
merit.record(db,run,"operator","approved","Verified by test",source=seq)
knowledge.add(db,"Python source","A new passage for transfer")
print(json.dumps(knowledge.export_bundle(db)))
`;
  const proc = spawnSync(process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3'),
    ['-E','-s','-B','-c',code],{cwd:__dirname,encoding:'utf8',input:JSON.stringify(bundle)});
  assert.equal(proc.status,0,proc.stderr || String(proc.error));
  return JSON.parse(proc.stdout);
}

(async () => {
  const store = newStore();
  const api = open(store);
  assert.equal((await api('state')).volatile,false);
  const {run} = await api('create',{title:'Research'});
  await api('rename',{run,title:'Sentinel'});
  const note = {run,client:'Reviewer',request_id:'q1',thread:'sensor',text:'Unverified quartz find'};
  const ids = await Promise.all(Array.from({length:4},() => api('note',note)));
  assert.ok(ids.every(x => x.seq === 1));
  await assert.rejects(api('note',{...note,text:'Conflict'}));
  await assert.rejects(api('note',{...note,client:'operator'}));
  await assert.rejects(api('checkpoint',{run,source:2,request_id:'c',text:'No source'}));
  await api('checkpoint',{run,source:1,request_id:'c',text:'Sensor 3 is in room 4.'});
  const doc = {title:'Sensor manual',body:'Humidity sensor range is 40–60%. 🌱'};
  const first = await api('document',doc);
  assert.equal(first.duplicate,false);
  assert.equal((await api('document',doc)).duplicate,true);
  assert.equal((await api('document?id='+first.id)).body,doc.body);
  assert.equal((await api('library')).documents.length,1);
  assert.equal((await api('search?q=sensor')).matches.length,1);
  assert.equal((await api('find?q=quartz')).matches.length,0);
  assert.equal((await api('search?q=quartz&raw=1')).matches.length,1);
  const q = {run,question:'What is the humidity range?',request_id:'q2'};
  const reply = await api('answer',q);
  assert.equal((await api('answer',q)).seq,reply.seq);
  await assert.rejects(api('answer',{...q,question:'Different?'}));
  const fresh = open(store);
  const history = await fresh('run?id='+run);
  assert.equal(history.run.title,'Sentinel');
  assert.equal(history.events.length,4);
  assert.equal(history.events.at(-2).client,'You');
  assert.equal(history.events.at(-1).client,'Library');
  assert.ok(history.events.at(-1).body.includes(doc.body));
  assert.ok(history.events.at(-1).body.includes(first.id.slice(0,16)));
  const bundle = await fresh('backup');
  store.full = true;
  await assert.rejects(fresh('create',{title:'Quota failure'}),/Storage/);
  assert.equal((await fresh('state')).runs.length,1);
  store.full = false;
  const offline = open();
  assert.equal((await offline('state')).volatile,true);
  assert.ok((await offline('state')).warning);
  assert.equal((await offline('demo',{})).run,(await offline('demo',{})).run);
  const added = await offline('restore',{bundle});
  assert.equal(added.untrusted_checkpoints,1);
  assert.equal((await offline('restore',{bundle})).runs,0);
  assert.equal((await offline('run?id='+run)).events[1].source,2);
  assert.equal((await offline('search?q=sensor')).matches.length,0);
  const conflict = JSON.parse(JSON.stringify(bundle));
  conflict.events[0].body='Conflicting data';
  await assert.rejects(offline('restore',{bundle:conflict}));
  const pristine = open(newStore());
  const invalid = JSON.parse(JSON.stringify(bundle));
  invalid.documents[0].body='Mismatched digest';
  await assert.rejects(pristine('restore',{bundle:invalid}));
  assert.equal((await pristine('state')).runs.length,0);
  await assert.rejects(pristine('document',{title:'Private',body:'token: ABC123'}));
  await assert.rejects(pristine('consult',{}));
  if (process.argv.includes('--python')) {
    const returned = roundTrip(bundle);
    const restored = await pristine('restore',{bundle:returned});
    assert.equal(restored.untrusted_checkpoints,1);
    assert.equal(restored.runs,2);
    assert.equal(restored.documents,2);
    assert.equal((await pristine('document?id='+first.id)).body,doc.body);
    console.log('Travel ↔ Python bundle checks passed.');
  }
  console.log('Travel offline storage, retrieval, citations, recovery and conflict checks passed.');
})().catch(e => {console.error(e); process.exitCode = 1;});
