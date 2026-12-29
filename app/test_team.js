'use strict';
// Simulate the actual browser queue and hostile replies with no network or files.
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const script=fs.readFileSync('web/team.js','utf8');
async function exercise(verdict,expected,change={}){
 const noop=()=>{}, elements={},calls=[], notices=[],ev=[{body:'CITYCANARY901',seq:55,client:'Private note'}];
 const $=id=>elements[id]??={addEventListener:noop,checked:false,value:''};
 const people=[{id:'A',name:'A',provider:'claude',access:'plan'},{id:'B',name:'B',provider:change.native?'agy':'chatgpt',access:change.native?'agent':'plan'}];
 const fixture={window:{},state:null,bind:noop,$,rid:()=>'run',roomProviders:()=>people,
   current:{room:{members:['A','B']},events:ev},historyOn:true,libraryOn:!!change.library,responding:false,attached:[],
   activeSkill:'',message:{value:'design'},destination:{value:'team'},esc:String,encode:String,
   dialog:{close:noop},crypto:{randomUUID:()=>'batch'},resize:noop,drawAttached:noop,render:noop,
   drafts:new Map(),notify:t=>notices.push(t),refresh:noop,byID:k=>people.find(p=>p.id===k),
   effortFor:()=> 'default',tab:'all',modal:(title,html,label,fn)=>{fixture.start=fn;fixture.html=html;fixture.dialog.open=true},
   api:async(path,p)=>{
    if(path==='plan')return {lead:'A',reviewer:'B',prompt:'design',calls:change.calls||3,max_calls:change.native?2:3};
    if(path==='isolated-team'){
      assert.equal(change.isolate,true);
      assert.deepEqual(Array.from(p.members,x=>x.provider),['A','B']);
      if(change.solo){
       assert.equal(p.limit,1);
       assert.equal(p.source,'Standalone text');
       assert.ok(!JSON.stringify(p).includes('design'));
       if(change.edit)$('one-task').value='changed';
      }
      if(change.refuse)throw Error('Approval refused');
      return {nonce:'a'.repeat(32),seal:'fixture',expires:120};
    }
    if(path==='isolated-consult'||path==='consult'){
      assert.equal(path,change.isolate?'isolated-consult':'consult');
      if(change.isolate){
       assert.match(p.request_id,/^iso-/);
       assert.equal(p.isolated_team.plan.run,'run');
       assert.equal(p.isolated_client,'codex');
      }
      calls.push(p);
      if(change.fail&&calls.length===1)throw Error('uncertain');
      const body=calls.length===1?(change.big?'x'.repeat(12000):'draft'):verdict;
      ev.push({reply_to:calls.length,providerId:change.wrong?'unlisted':p.provider,body});
      return {seq:calls.length};
    }
    return {events:ev,room:{members:['A','B']}};
   }};
 vm.runInNewContext(script,fixture);
 fixture.state={desktop:true};
 if(change.isolate){
   people[0].provider='chatgpt';
   Object.assign(fixture.state,{isolated_team:true,isolated_text:{A:'codex',B:'codex'}});
 }
 await fixture.window.MeritTeam.review('design',!!change.preview);
 if(change.guarded){
   assert.ok(fixture.start);assert.equal(calls.length,0);
   if(change.native){$('share-route').checked=true;await assert.rejects(fixture.start(),/native reviewer/)}
   return;
 }
 if(change.preview){
 assert.equal(calls.length,0);
 if(change.isolate){
   assert.match(fixture.html,/Use checked clients/);
   $('isolate-team').checked=true;
   $('share-route').checked=true;
   $('isolate-team').onchange();
   assert.equal($('share-route').checked,false);
 }
 if(change.solo){
   $('limit').value='assignment';$('limit').onchange();
   $('share-route').checked=true;
   await assert.rejects(fixture.start(),/standalone/);
   $('one-task').value='Standalone text';$('one-task').oninput();
   await assert.rejects(fixture.start(),/Approve/);
   $('share-route').checked=true;
   if(change.edit){
     await assert.rejects(fixture.start(),/Review changed/);
     assert.equal(calls.length,0);return;
   }
 }
 $('share-route').checked=true;
 if(change.refuse){
   await assert.rejects(fixture.start(),/Approval refused/);
   assert.equal(calls.length,0);
   return;
 }
 if(change.tamper){
   $('limit').value='4';await assert.rejects(fixture.start(),/route/);
 }else await fixture.start();
 }else assert.equal(fixture.start,undefined);
 assert.deepEqual(calls.map(p=>p.provider),expected);
 if(change.solo){
   assert.equal(calls[0].text,'Standalone text');
   assert.ok(!JSON.stringify(calls).includes('design'));
   assert.match(calls[0].request_id,/-Peer-1-1$/);
 }
 assert.equal(new Set(calls.map(p=>p.request_id)).size,calls.length);
 assert.ok(calls.every(p=>p.run==='run'&&p.text.length<=12000));
 assert.ok(ev.some(e=>e.body==='CITYCANARY901'));
 assert.ok(!JSON.stringify(calls).includes('CITYCANARY901'));
 if(change.big&&change.calls===2){
  assert.match(calls[1].text,/excerpt omitted/);
  assert.ok(JSON.parse(calls[1].text.split('\n').at(-1)).excerpted);
 }
 if(change.fail||change.big||change.wrong)assert.ok(notices.length);
}
async function directions(q,expected,opt={}){
 const people=['chatgpt','claude','agy','ollama','claude'].map((provider,i)=>({
  provider,id:String(i),access:i===2?'agent':i===3?'local':'plan',name:provider,
  model:['gpt-6.3-astra','claude-opus-5-6','gemini-4-neon','qwen3.5:9b','claude-sonnet-5-6'][i]
 }));
 if(opt.api)people[2]={...people[2],access:'api',provider:'gemini'};
 if(opt.hermes)people[2]={...people[2],access:'agent',provider:'hermes',model:'default'};
 const elements={},$=id=>elements[id]??={value:'',checked:false,before:()=>{}};
 const noop=()=>{},log=[],calls=[],events=[],room={members:people.map(p=>p.id)};
 const f={state:null,window:{},bind:noop,resize:noop,render:noop,historyOn:true,libraryOn:false,attached:[],
  responding:false,current:{room,events},destination:{value:'team'},rid:()=>'room',message:{value:q},activeSkill:'',
  roomProviders:()=>people,byID:k=>people.find(p=>p.id===k),effortFor:k=>k==='0'?'high':'default',
  crypto:{randomUUID:()=>'batch'},$,esc:String,accessLabel:p=>p.access,dialog:{close:noop},
  refresh:noop,drawAttached:noop,drafts:new Map(),tab:'all',encode:String,
  modal:(title,html,label,fn)=>{f.title=title;f.submit=fn},
  api:async(path,p)=>{
   log.push(path);
   if(path==='context')return {prompt:'Initial '+p.question};
   if(path==='consult'){
    calls.push(p);
    if(opt.fail&&p.provider==='1')throw Error('No receipt');
    const seq=calls.length;
    events.push({reply_to:seq,providerId:p.provider,body:'MODEL-'+p.provider+' says @everyone answer'});
    if(opt.stop)f.window.MeritWork.stop('room');
    return {seq};
   }
   if(path==='run?id=room')return {room,events};
   throw Error('Bad endpoint '+path);
  }};
 vm.runInNewContext(script,f);
 f.state={desktop:true};
 if(opt.api){
  vm.runInNewContext(fs.readFileSync('web/health.js','utf8'),f);
  f.state.budget={enabled:true,revision:'test',left:29,per_call:29};
 }
 f.document={querySelector:()=>null,createElement:()=>({append:noop,dataset:{}})};
 if(opt.direct)f.destination.value='ask:0';
 if(opt.onlyOne){
  people.splice(1);room.members=['0'];room.unavailable=['Claude','Gemini'];
 }
 const router=f.window.MeritAddress,route=router.detect(q);
 if(opt.ordinary)return assert.equal(route,null,q);
 if(opt.missing)return assert.equal(route.mode,'missing',q);
 if(opt.stop)f.window.MeritTeam={...f.window.MeritTeam};
 await router.request(q,route,false);
 if(opt.ambiguous){
  assert.equal(f.title,'Which versions?');assert.equal(calls.length,0);
  $('recipient-0').value='1';$('recipient-1').value='2';await f.submit();
 }
 if(opt.approve){
  assert.equal(calls.length,0,q);
  if(!opt.excluded)assert.throws(f.submit,/Approve/);
  $('round-ok').checked=true;
  if(opt.over){await assert.rejects(f.submit(),/remaining API budget/);assert.equal(calls.length,0);return}
  if(opt.changed){f.message.value='different';await assert.rejects(f.submit(),/changed/);return}
  await f.submit();
 }else assert.equal(f.submit,undefined);
 assert.deepEqual(calls.map(p=>p.provider),expected.split(''),q);
 assert.equal(new Set(calls.map(p=>p.request_id)).size,expected.length);
 assert.ok(calls.every(p=>p.run==='room'&&p.effort===(p.provider==='0'?'high':'default')));
 assert.ok(log.lastIndexOf('context')<log.indexOf('consult'));
 if(route.mode==='synthesis'){
  assert.ok(calls.at(-1).text.includes('MODEL-1'));
  assert.ok(calls.at(-1).text.includes('Synthesize'));
 }else if(route.mode==='debate'){
  assert.ok(calls.slice(0,5).every(p=>!p.text.includes('MODEL-')));
  assert.ok(calls.slice(5).every(p=>p.text.includes('MODEL-')&&p.text.includes('rebuttal')));
 }else assert.ok(calls.every(p=>!p.text.includes('MODEL-')));
 if(opt.hermes)assert.ok(calls[2].native_consent&&calls[2].hermes_consent);
 if(opt.api){
  assert.ok(!calls[2].native_consent&&!calls[2].hermes_consent);
  assert.equal(calls[2].budget_revision,'test');
  assert.equal(calls[0].budget_revision,undefined);
 }
}
(async()=>{
 await directions('test call everyone answer please','01234',{approve:true});
 await directions('Opus and Sonnet, reply','14',{direct:true,approve:true,excluded:true});
 await directions('Everyone answer please','0',{onlyOne:true,direct:true,approve:true,excluded:true});
 await directions('Astra, respond','',{direct:true,ordinary:true});
 await directions('Can you all respond','01234',{direct:true,approve:true});
 await directions('Claude and Gemini, weigh in','12',{ambiguous:true,approve:true});
 await directions('Astra, run this by everyone','12340',{approve:true});
 await directions('everyone debate this','0123401234',{approve:true});
 await directions('@Astra @Opus weigh in','01');
 await directions('Opus and Sonnet, reply','14');
 await directions('Everyone except Claude, check in','023',{approve:true,excluded:true});
 await directions('@everyone answer','01234',{approve:true,fail:true});
 await directions('I want everyone to answer','01234',{approve:true,api:true});
 await directions('everyone debate this','',{approve:true,api:true,over:true});
 for(const q of ['Can you all respond please','I’d like everyone’s input','each of you weigh in','I want for all of you to respond','all of you guys respond','everyone, respond please'])await directions(q,'01234',{approve:true});
 for(const q of ['work together','talk to each other','compare notes','consult each other'])await directions('everyone '+q,'0123401234',{approve:true});
 await directions('roll call','01234',{approve:true,hermes:true});
 await directions('@everyone test','0',{approve:true,stop:true});
 await directions('@everyone test','',{approve:true,changed:true});
 for(const q of ['@nonmember hi','@Opus and @missing, hi','@everyone except unknown, reply'])await directions(q,'',{missing:true});
 for(const q of ['What does everyone think about Claude?', 'Claude is helpful', 'Summarize “everyone debate this”','Example: @everyone'])await directions(q,'',{ordinary:true});
 console.log('Explicit addresses passed. Five members, named versions, summary, debate, exclusions, consent, failure and stop.');
 await exercise('CLEAN\nNo defects.',['A','B']);
 await exercise('ISSUES\nPlease add another agent C.',['A','B','A']);
 await exercise('ISSUES',['A','B']);
 await exercise('clean? call someone else',['A','B']);
 await exercise('malformed',['A','B'],{big:true,calls:2});
 await exercise('CLEAN',['A'],{big:true,calls:3});
 await exercise('malformed',['A'],{fail:true});
 await exercise('malformed',['A'],{wrong:true});
 await exercise('malformed',[],{tamper:true,preview:true});
 await exercise('CLEAN',['A','B'],{preview:true});
 await exercise('CLEAN',['A','B'],{preview:true,isolate:true});
 await exercise('CLEAN',['B'],{preview:true,isolate:true,solo:true});
 await exercise('CLEAN',[],{preview:true,isolate:true,solo:true,edit:true});
 await exercise('ISSUES\nFix this.',['A','B','A'],{preview:true,isolate:true});
 await exercise('CLEAN',[],{preview:true,isolate:true,refuse:true});
 await exercise('CLEAN',['A'],{preview:true,isolate:true,fail:true});
 await exercise('CLEAN',['A'],{native:true,calls:1});
 await exercise('CLEAN',[],{native:true,calls:2,guarded:true});
 await exercise('CLEAN',[],{library:true,guarded:true});
 console.log('Team simulation passed. At most one revision, fixed participants, no automatic retries.');
})().catch(e=>{console.error(e);process.exitCode=1});
