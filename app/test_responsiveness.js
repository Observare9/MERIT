'use strict';
// Deferred providers run the production planner, scheduler, handoff and transcript matcher.
const assert=require('node:assert/strict'), vm=require('node:vm'), fs=require('node:fs');
const code=fs.readFileSync('web/team.js','utf8');
const tick=()=>new Promise(r=>setImmediate(r));
const nothing=()=>{};
function build(){
 const people=['chatgpt','claude','ollama','claude','agy','agy'].map((provider,n)=>({
  id:String(n),name:'member'+n,model:'model'+n,provider,access:provider==='ollama'?'local':provider==='agy'?'agent':'plan'
 }));
 const roster={members:people.map(p=>p.id)},events={A:[],B:[]},calls=[],logs=[],notices=[];
 const box=()=>({value:'',setAttribute:nothing,addEventListener:nothing});
 const nodes={},$=k=>nodes[k]??=box();
 const snapshot=id=>({run:{id},room:roster,events:events[id].slice()});
 let count=0,seq=0,peak=0,active=0,reads=0;
 const f={state:null,window:{},document:undefined,bind:nothing,$,rid:()=>f.current.run.id,current:snapshot('A'),
  esc:String,encode:String,roomProviders:()=>people,byID:id=>people.find(p=>p.id===id),effortFor:()=> 'default',
  message:{value:''},destination:{value:'team'},attached:[],drafts:new Map(),activeSkill:'',tab:'all',
  responding:false,dialog:{open:false,close:nothing},resize:nothing,render:nothing,refresh:nothing,drawAttached:nothing,
  libraryOn:false,historyOn:true,notify:v=>notices.push(v),setTimeout:fn=>setImmediate(fn),crypto:{randomUUID:()=>String(++count).padStart(32,'0')},
  accessLabel:p=>p.name,modal:(title,html,act,fn)=>{f.submit=fn},
  api:async(path,data)=>{
   logs.push(path);
   if(path==='context')return {prompt:data.question};
   if(path.startsWith('run?id=')){
    reads++;
    if(f.broken)throw Error('snapshot dropped');
    return snapshot(path.slice(7));
   }
   if(path==='receipt')return f.recover(data);
   assert.equal(path,'consult');
   const {run,provider,request_id}=data;
   const family=f.byID(provider).provider;
   active++;peak=Math.max(peak,active);
   assert.ok(active<=3);
   const n=calls.filter(c=>!c.done&&c.family===family).length;
   assert.ok(n<(family==='claude'?2:1));
   const thread='call-'+(calls.length+1).toString(16).padStart(16,'0');
   events[run].push({seq:++seq,providerId:provider,client:'Brief',thread,body:data.text});
   return new Promise((resolve,reject)=>{
    const call={family,data,finish(outcome='ok'){
     assert.ok(!call.done);call.done=true;active--;
     if(outcome==='fail')return reject(Error('Delayed fixture failed'));
     const id=++seq,answer='body-'+provider+'-'+id;
     events[run].push({client:'Fixture',body:answer,seq:id,providerId:provider,reply_to:id});
     events[run].push({seq:++seq,thread,client:'Receipt',body:'Response #'+id+' · {}'});
     call.receipt={seq:id,provider,run,request_id,answer};
     if(outcome==='lost')return reject(Object.assign(Error('Lost response'),{uncertain:true}));
     if(outcome==='mismatch')return resolve({...call.receipt,run:'elsewhere'});
     resolve(f.legacy?{seq:id}:call.receipt);
    }};
    calls.push(call);
   });
  }};
 vm.runInNewContext(code,f);
 f.state={desktop:true,receipt_lookup:true,rooms:{A:roster,B:roster},providers:people};
 const w=f.window.MeritWork;
 const begin=ids=>{
  const items=ids.map(id=>({stage:'Reply',p:f.byID(id)}));
  f.message.value='ask';
  const j=w.start(f.rid(),'ask','Test',items);
  const promise=Promise.all(items.map(i=>w.schedule(j,i,'task '+i.p.id,{request_id:f.crypto.randomUUID()}))).finally(()=>w.finish(j));
  return {j,promise};
 };
 return {f,w,people,begin,calls,logs,events,notices,metrics:()=>({active,peak,reads}),
   visit:id=>{f.current=snapshot(id);w.visit(id)},
   complete:async()=>{
    for(let n=0;n<30;n++){
     await tick();const next=calls.filter(x=>!x.done).at(-1);
     if(!next)return;
     next.finish();
    }
    throw Error('Queue failed to settle');
   }};
}
async function queuedApproval(change){
 const {f,w,visit,begin,calls,complete}=build();
 // A occupies the native-agent lane. B has permission but must wait.
 const a=begin(['5']);
 visit('B');
 const dest='ask:4',chat=f.window.MeritChat;
 f.destination.value=dest;chat.grant(dest);
 const item={stage:'Reply',p:f.byID('4')},j=w.start('B','draft','Test',[item]);
 const pending=w.schedule(j,item,'original draft',{request_id:f.crypto.randomUUID(),grant:chat.scope(dest),native_consent:true});
 assert.equal(calls.length,1);
 if(change!=='keep')chat.revoke();
 if(change==='regrant')chat.grant(dest);
 await complete();await a.promise;await pending;w.finish(j);
 assert.equal(calls.length,change==='keep'?2:1,'queued '+change);
 if(change==='regrant'){
  assert.ok(chat.allowed(dest));
  const next={stage:'Reply',p:f.byID('4')},job=w.start('B','fresh','Test',[next]);
  const retry=w.schedule(job,next,'fresh draft',{request_id:f.crypto.randomUUID(),grant:chat.scope(dest),native_consent:true});
  await complete();await retry;w.finish(job);
  assert.equal(calls.length,2);assert.equal(calls[1].data.text,'fresh draft');
 }
}
async function verify(){
 for(const change of ['keep','revoke','regrant'])await queuedApproval(change);
 {
  const {f,w,begin,calls,metrics,complete,visit,events}=build();
  const a=begin(['0','1','2','3','4','5']);
  assert.equal(calls.length,3);
  assert.equal(f.message.value,'');
  f.message.value='next';
  assert.throws(()=>w.start('A','next','dup',[{p:f.byID('0')}]),/already/);
  assert.equal(f.message.value,'next');
  visit('B');
  const b=begin(['1']);f.message.value='B unsent';f.attached=[{id:123}];
  calls[2].finish();await tick();
  assert.equal(calls[3].data.run,'B','other room must not starve');
  await complete();await Promise.all([a.promise,b.promise]);
  assert.equal(metrics().peak,3);
  assert.equal(f.message.value,'B unsent');assert.equal(f.attached[0].id,123);
  assert.equal(f.rid(),'B');assert.ok(!w.busy('A'));assert.equal(w.nextState('A'),'Replied');
  visit('A');assert.equal(w.nextState('A'),'');
  const data=f.window.MeritChat.collect(events.A);
  assert.equal(data.turns.size,6);
  for(const t of data.turns.values()){
   assert.equal(t.prompt.providerId,t.parts[0].providerId);
   assert.equal(t.prompt.body,'task '+t.parts[0].providerId);
  }
 }
 {
  const {f,w,begin,calls}=build();
  const a=begin(['0','1','2','3','4']);
  w.stop('A');
  for(const call of calls)call.finish();
  await a.promise;
  assert.equal(calls.length,3);assert.equal(a.j.items.filter(i=>i.state==='Cancelled').length,2);
  assert.ok(!w.busy('A'));
 }
 for(const outcome of ['lost','mismatch','legacy','fail']){
  const {f,begin,calls,w}=build();
  let polls=0;
  f.recover=()=>++polls===1?{state:'started'}:{state:'saved',...calls[0].receipt};
  if(outcome==='legacy'){f.state.receipt_lookup=false;f.legacy=true}
  const a=begin(['1']);calls[0].finish(outcome);
  const [result]=await a.promise;
  if(outcome==='lost'){assert.ok(result.text.startsWith('body-1'));assert.equal(polls,2)}
  if(outcome==='legacy')assert.equal(result.text,calls[0].receipt.answer);
  if(outcome==='mismatch'){assert.equal(result,null);assert.equal(a.j.items[0].state,'Unconfirmed');assert.equal(a.j.recover,false)}
  if(outcome==='fail'){assert.equal(result,null);assert.equal(a.j.recover,true)}
  assert.equal(calls.length,1);assert.ok(!w.busy('A'));
 }
 {
  const {f,calls,complete}=build();
  const text=f.message.value='@everyone discuss new design';
  const router=f.window.MeritAddress;
  await router.request(text,router.detect(text),false);
  f.$('round-ok').checked=true;f.broken=true;
  const round=f.submit();
  for(let i=0;i<6;i++){
   await tick();
   assert.ok(calls.length<=6);
   calls[i].finish(i===1?'fail':'ok');
  }
  await complete();await round;
  assert.equal(calls.length,11);
  for(const c of calls.slice(6)){
    assert.notEqual(c.data.provider,'1');
    assert.ok(c.data.text.includes('body-0-'));
    assert.ok(!c.data.text.includes('body-1-'));
    assert.ok(!c.data.text.includes('Give one concise opening position.'));
    assert.ok(c.data.text.length<=12000);
  }
 }
 {
  const {f,begin,calls}=build();
  const a=begin(['1']);
  f.current.events.push({seq:9000,body:'newer'});
  calls[0].finish();await a.promise;
  assert.equal(f.current.events.at(-1).seq,9000);
 }
 {
  const {f,begin,calls}=build();
  const data=new Map();
  f.sessionStorage={getItem:k=>data.get(k),setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)};
  f.state.instance='fixture';
  const a=begin(['0','1','2','3']);
  const saved=new Map(data);
  assert.ok(saved.size===1);
  assert.ok(![...saved.values()][0].includes('task '));
  assert.ok(![...saved.values()][0].includes('ask'));
  const reload=build();
  reload.f.state.instance='fixture';reload.f.sessionStorage=f.sessionStorage;
  let receiptCount=0;
  reload.f.recover=req=>({...req,state:'saved',seq:++receiptCount});
  reload.visit('A');await tick();
  assert.equal(reload.calls.length,0);
  assert.equal(receiptCount,3);
  assert.equal(reload.w.nextState('A'),'Check replies');
  assert.ok([...data.values()][0].includes('Not sent'));
  // Dropping one provider must not erase recovery for the rest of the round.
  const partial=build();
  partial.f.state.receipt_identity=true;
  partial.people.splice(1,1);
  partial.f.state.instance='fixture';
  partial.f.sessionStorage={getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v),removeItem:k=>saved.delete(k)};
  const checked=[];
  partial.f.recover=req=>{
   assert.equal(req.include_identity,true);assert.equal(req.return_reply,undefined);
   checked.push(req.provider);
   return {...req,state:'saved',seq:57,run:req.provider==='2'?'B':'A'};
  };
  partial.visit('A');await tick();
  assert.deepEqual(checked,['0','2']);
  assert.deepEqual(JSON.parse([...saved.values()][0]).items.map(i=>i.state),
    ['Saved','Unconfirmed','Unconfirmed','Not sent']);
  assert.equal(partial.calls.length,0);
  assert.equal(partial.w.nextState('A'),'Check replies');
  const moved=build(),pending=new Map(data);
  moved.f.state.instance='fixture';
  moved.f.sessionStorage={getItem:k=>pending.get(k),setItem:(k,v)=>pending.set(k,v),removeItem:k=>pending.delete(k)};
  const attempts=[];
  let release;
  moved.f.recover=req=>{
   attempts.push([req.run,req.provider]);
   const result={...req,state:'saved',seq:77+attempts.length};
   return attempts.length===1?new Promise(resolve=>{release=()=>resolve(result)}):result;
  };
  const record=JSON.parse([...pending.values()][0]);
  for(const item of record.items)delete item.seq;
  pending.set([...pending.keys()][0],JSON.stringify(record));
  moved.visit('A');moved.visit('B');release();await tick();
  assert.deepEqual(attempts,[['A','0']]);
  moved.visit('A');await tick();
  assert.deepEqual(attempts,[['A','0'],['A','1'],['A','2']]);
  assert.equal(moved.calls.length,0);
  f.window.MeritWork.stop('A');
  for(const call of calls)call.finish();
  await a.promise;
 }
 {
  const {f,begin,calls}=build();
  f.destination.value='ask:4';f.window.MeritChat.grant('ask:4');
  assert.ok(f.window.MeritChat.allowed('ask:4'));
  const a=begin(['4']);calls[0].finish('fail');await a.promise;
  assert.ok(!f.window.MeritChat.allowed('ask:4'));
 }
 {
  const {f,w,begin,calls}=build(),stops=[],original=f.api;
  f.state.dispatch_recovery=true;
  f.api=async(path,data)=>{
   if(path!=='stop-send')return original(path,data);
   stops.push([data.run,data.request_id]);return {state:'stopped'};
  };
  const a=begin(['0','1','2','3']);
  w.stop('A');w.stop('A');await tick();
  assert.equal(calls.length,3);
  assert.deepEqual(stops,calls.map(c=>['A',c.data.request_id]));
  assert.match(a.j.stopNotice,/discarded/);
  calls.forEach(c=>c.finish('fail'));await a.promise;
  assert.equal(calls.length,3);
 }
 console.log('Responsive chats passed. Fair scheduling, stop, draft isolation, reversed receipts, lost HTTP responses, partial handoffs and stale snapshots.');
}
verify().catch(e=>{console.error(e);process.exitCode=1});
