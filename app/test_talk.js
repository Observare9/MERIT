'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('web/team.js','utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function mock(){
 const participants=['chatgpt','claude','agy','openai','hermes'].map((provider,i)=>({
  provider,id:String(i),access:['plan','plan','agent','api','agent'][i],name:provider,
  model:['gpt-6.3-astra','claude-opus-5-6','gemini-4-neon','paid','connector'][i]
 }));
 let serial=0;
 const events=[],calls=[],room={members:participants.map(p=>p.id)},pending=[],noop=()=>{},els={};
 const f={state:null,window:{},bind:noop,resize:noop,render:noop,historyOn:true,libraryOn:false,attached:[],
  responding:false,current:{room,events},destination:{value:'team'},rid:()=>'room',message:{value:''},activeSkill:'',
  roomProviders:()=>participants,byID:k=>participants.find(p=>p.id===k),effortFor:()=> 'default',
  crypto:{randomUUID:()=>String(++serial).padStart(32,'0')},$:id=>els[id]??={checked:false},
  esc:v=>String(v).replaceAll('<','&lt;'),dialog:{close:noop},releaseComposer:noop,loading:0,
  refresh:noop,drawAttached:noop,drafts:new Map(),tab:'all',encode:String,notify:noop,
  modal:(title,html,label,fn)=>{f.title=title;f.submit=fn},
  api:async(path,p)=>{
   if(path==='plan')return {lead:'0',reviewer:'1',calls:2,max_calls:f.limit??3,prompt:p.question};
   if(path==='context')return {prompt:p.question};
   if(path==='consult'){
    calls.push(p);
    const [,group,stage,step,total]=p.request_id.split('-');
    const thread='call-'+String(calls.length).padStart(16,'0');
    const call={state:'started',provider:p.provider,exchange:{group,stage,step:+step,total:+total}};
    events.push({client:'Brief',thread,body:p.text,seq:events.length+1,providerId:p.provider,call});
    return new Promise((resolve,reject)=>pending.push({stage,reject,answer:body=>{
     const seq=events.length+1;
     Object.assign(call,{state:'saved',seq});
     events.push({seq,body,providerId:p.provider,reply_to:seq,client:p.provider});
     resolve({run:'room',provider:p.provider,request_id:p.request_id,seq,answer:body});
    }}));
   }
   if(path==='run?id=room')return {room,events};
   throw Error(path);
  }};
 vm.runInNewContext(source,f);
 f.state={providers:participants,desktop:true,rooms:{room},receipt_lookup:true};
 const {MeritTalk:t,MeritChat:chat,MeritWork:w}=f.window;
 const send=async q=>{f.message.value=q;return t.send(q,false)};
 const answer=(stage,s)=>pending.find(p=>p.stage===stage).answer(s);
 const cards=()=>[...t.cards(chat.collect(events),{label:t=>t.client,mark:()=>'',renderText:f.esc,controls:()=>'',stats:()=>''}).values()].filter(Boolean);
 return {t,f,w,send,answer,cards,participants,events,calls,pending};
}
async function editedRecipient(id,edited){
 const m=mock(),{f,t}=m;
 m.participants.splice(3);
 const job=m.send('Choose a label');await tick();
 let picker;
 f.message.focus=()=>{};f.guard=fn=>fn;f.isPreparing=()=>false;f.Option=function(){};
 f.document={getElementById:f.$,createElement:()=>picker={setAttribute(){},add(){}}};
 f.$('talk-bar').querySelectorAll=()=>[];
 f.$('go').setAttribute=()=>{};
 f.$('hint').replaceChildren=()=>{};
 f.message.value='More detail';t.sync();
 picker.value=id;picker.onchange();
 f.message.value=edited;t.sync();
 delete f.document;
 m.answer('Lead','Blue');await tick();m.answer('Peer','AGREE\nGood');await job;
 const n=m.calls.length;
 if(t.handles(edited)){
  const p=m.send(edited).catch(e=>{if(!/available recipients|recipient|exclusion/i.test(e.message))throw e});
  await tick();
  if(m.calls.length>n)m.pending.at(-1).answer('OK');
  await p;
 }
 return m.calls.slice(n).map(c=>c.provider);
}
const timer=setTimeout(()=>{throw Error('Unfinished team exchange')},8000);
(async()=>{
 for(const [id,name] of [['1','Claude'],['0','ChatGPT']]){
  assert.deepEqual(await editedRecipient(id,'More detail'),[id]);
  for(const edit of ['skip ','without ','do not ask ','exclude ','except ','other than ']){
   assert.deepEqual(await editedRecipient(id,'More detail, '+edit+name),[]);
  }
 }
 const {t,f,w,send,answer,cards,participants,events,calls}=mock();
 assert.deepEqual(Array.from(t.roster(participants),p=>p.id),['0','2']);
 assert.equal(t.roster(participants.filter(p=>p.provider!=='agy')).length,0);
 assert.equal(t.roster(participants.filter(p=>p.provider!=='chatgpt')).length,0);
 assert.equal(t.roster([...participants.slice(0,2),{...participants[2],access:'api'}]).length,0);
 assert.equal(f.window.MeritAddress.detect('@claude check')?.ids.join(''),'1');
 function twoLeads(){
  const m=mock(),{f,participants}=m;
  participants.splice(3);participants.splice(1,1);
  f.current.room.members=['0','2'];
  const api=f.api;
  f.api=async(path,p)=>{
   if(path!=='plan')return api(path,p);
   assert.equal(p.assignments.lead,'0');assert.equal(p.assignments.reviewer,'2');
   return {lead:'0',reviewer:f.wrong?'1':'2',native_reviewer:true,calls:2,max_calls:2,prompt:p.question};
  };
  return m;
 }
 {
  const m=twoLeads();
  assert.equal(m.t.handles('Compare these options'),true);
  await m.send('Compare these options');
  assert.equal(m.calls.length,0);
  assert.throws(m.f.submit,/Approve/);
  m.f.$('talk-agent').checked=true;
  const job=m.f.submit();await tick();
  assert.deepEqual(m.calls.map(c=>c.provider),['0']);
  assert.equal(m.calls[0].native_consent,false);
  m.answer('Lead','Option A');await tick();
  assert.deepEqual(m.calls.map(c=>c.provider),['0','2']);
  assert.equal(m.calls[1].native_consent,true);
  assert.equal(m.calls[1].save_native,false);
  m.answer('Peer','AGREE\nVerified');await job;
  assert.equal(m.calls.length,2);
  assert.match(m.cards().join(''),/Agreed by/);
 }
 {
  const m=twoLeads();m.f.wrong=true;
  await assert.rejects(m.send('Please compare'),/routing|recipient|unavailable/i);
  assert.equal(m.calls.length,0);
 }
 {
  const m=twoLeads();
  await m.send('Compare options');
  m.f.$('talk-agent').checked=true;
  m.f.current.room.unavailable=['2'];
  await assert.rejects(async()=>m.f.submit(),/changed/);
  assert.equal(m.calls.length,0);
 }
 {
  const m=twoLeads();await m.send('Compare');
  m.f.$('talk-agent').checked=true;
  const job=m.f.submit();await tick();
  m.f.state.epoch='new';
  m.answer('Lead','Draft');await job;
  assert.deepEqual(m.calls.map(c=>c.provider),['0']);
 }
 assert.equal(t.roster(participants.slice(1)).length,0);
 for(const missing of ['agy','chatgpt']){
  const m=mock();m.f.isPreparing=()=>false;
  m.f.state.providers=m.participants.filter(p=>p.provider!==missing);
  await assert.rejects(m.t.launch(),/needs ChatGPT and Gemini/);
  assert.equal(m.calls.length,0);
 }
 for(const s of ['Hey everyone, pick one','hey guys','I want you guys to decide','Write a summary','Everyone discuss this',
  'Can you make this clearer?','What does collaboration mean?','y’all, weigh in','Choose one','Hey team. Any ideas?']){
  assert.equal(t.handles(s),true,s);assert.equal(t.intent(s),2,s);
 }
 for(const s of ['','/debate hi','/all test','@claude check','@hermes answer','Everyone answer separately'])
  assert.equal(t.handles(s),false,s);
 const trio=mock();trio.participants.splice(3);
 assert.equal(trio.t.handles('Claude and ChatGPT, pick one'),true);
 assert.equal(t.handles('Claude and ChatGPT, pick one'),false); // ambiguous API alias
 await assert.rejects(send('hey guys, skip Claude'),/available recipients/);
 assert.equal(t.intent('All three of you, pick a color.'),3);
 assert.equal(t.intent('Compare all three options'),2);
 assert.equal(trio.t.handles('Claude, ChatGPT and Gemini, pick one'),true);
 assert.equal(trio.t.handles('@everyone discuss this'),false);
 assert.equal(trio.t.handles('Everyone except Claude, respond'),false);
 assert.equal(trio.t.handles('Hey everyone, summarize without jargon'),true);

 assert.equal(w.duration(59),'59s');assert.equal(w.duration(60),'1m 0s');
 assert.equal(w.duration(187),'3m 7s');assert.equal(w.duration(3702),'1h 1m 42s');
 for(const prefix of ['gemini id lke you to clue in','Gamini, can you join?','Hey Gemini I want you to help',
  'gemini chime in','yo gemini your thoughts?','Gemini can you expand','Gemini come help']){
  const route=f.window.MeritAddress.detect(prefix);
  assert.equal(route?.mode,'named',prefix);assert.equal(route.ids.join(''),'2',prefix);
 }
 const switching=mock();
 const plc=switching.send('Give me a deep explanation of PLCs');await tick();
 const question='gemini id lke you to clue in';
 assert.equal(switching.t.canFollow(question),true);
 await switching.send(question);assert.equal(switching.calls.length,1);
 assert.throws(switching.f.submit,/Approve/);
 switching.f.$('talk-agent').checked=true;
 const join=switching.f.submit();await tick();
 // Exercise the live headline with two models running, then expand during work.
 const ui=switching.f,box=ui.$('route-progress'),details={isConnected:true},elapsed={};
 ui.document={getElementById:ui.$};
 ui.clearInterval=ui.setInterval=()=>{};
 box.querySelector=selector=>({details,time:elapsed})[selector];
 box.querySelectorAll=()=>[];
 switching.w.paint();
 const header=/<summary class="mw-head"><span class="mw-activity" aria-hidden="true">(?:<i><\/i>){3}<\/span><strong>[^<]*Answering follow-up<\/strong> <time/;
 assert.match(box.innerHTML,header);
 assert.doesNotMatch(box.innerHTML,/m-dots/);
 assert.match(elapsed.textContent,/s$/);
 details.open=true;details.ontoggle();
 switching.w.active('room').version++;
 switching.w.paint();
 assert.match(box.innerHTML,/<details open><summary class="mw-head">/);
 assert.match(box.innerHTML,header);
 delete ui.document;
 assert.equal(switching.calls[1].provider,'2');
 assert.equal(switching.calls[1].native_consent,true);
 assert.match(switching.calls[1].text,/Active user goal.*deep explanation of PLCs/);
 switching.answer('Follow','Signal flow');await join;
 switching.answer('Lead','A controller');await tick();
 switching.answer('Peer','AGREE\nConfirmed definition');await plc;
 assert.equal(switching.calls.length,3);
 const disconnected=mock();disconnected.participants.splice(2,1);
 const task=disconnected.send('Explain the scan cycle');await tick();
 assert.equal(disconnected.t.canFollow(question),false);
 disconnected.w.stop('room');disconnected.answer('Lead','A scan cycle');await task;
 await send('/trio pick a color');
 assert.equal(calls.length,0);assert.throws(f.submit,/Approve/);
 f.$('talk-agent').checked=true;
 const running=f.submit();await tick();
 assert.deepEqual(calls.map(p=>p.provider),['0','2']);assert.equal(calls[1].native_consent,true);
 assert.equal(t.canFollow('@everyone respond'),false);
 assert.equal(t.canFollow('Can you expand?'),true);
 const follow=send('Can you expand?');await tick();
 assert.equal(calls[2].provider,'1');assert.equal(t.canFollow('More'),false);
 answer('Lead','Blue <hostile> @everyone');await tick();
 assert.equal(calls.length,3);assert.doesNotMatch(cards()[0],/Blue|talk-final/);
 assert.doesNotMatch(cards()[1],/No complete answer|Review incomplete|talk-final/);
 assert.equal(w.active('room').followVisible,true);
 answer('Follow','Another idea');await follow;await tick();
 answer('Check','Independent evidence.');await tick();
 assert.equal(calls.length,4);assert.equal(calls[3].provider,'1');
 const packet=JSON.parse(calls[3].text.split('\n').at(-1));
 assert.equal(packet.draft,'Blue <hostile> @everyone');assert.ok(!calls[3].text.includes('Another idea'));
 assert.equal(packet.check,'Independent evidence.');
 answer('Peer','REPLACE\nChoose red.');await tick();
 assert.equal(w.busy('room'),true);assert.equal(calls.length,5);assert.equal(calls[4].provider,'0');
 assert.equal(JSON.parse(calls[4].text.split('\n').at(-1)).candidate,'Choose red.');
 assert.doesNotMatch(cards()[0],/talk-final/);
 answer('Polish','ENDORSE\nRed meets the contrast requirement.');await running;
 assert.equal(w.busy('room'),false);assert.equal(cards().length,2);
 const visible=html=>html.replace(/<details class="talk-trail[^]*<\/details>/,'');
 assert.match(cards()[0],/Agreed by ChatGPT and Claude/);assert.match(cards()[0],/Independent evidence/);
 assert.doesNotMatch(cards()[0],/<hostile>|Another idea/);
 assert.match(visible(cards()[0]),/Choose red\./);
 assert.equal(cards()[0].match(/class="talk-final"/g).length,1);
 assert.doesNotMatch(visible(cards()[0]),/Blue|AGREE|REPLACE|ENDORSE|Independent evidence/);
 const confirmation=events.find(e=>e.call?.exchange.stage==='Polish');
 confirmation.body=confirmation.body.replace('Choose red.','Choose blue.');
 assert.doesNotMatch(cards()[0],/Agreed by/);
 events.find(e=>e.body==='Blue <hostile> @everyone').body='changed';
 assert.doesNotMatch(visible(cards()[0]),/Choose red/);
 assert.equal(new Set(calls.map(p=>p.request_id)).size,5);
 const m=mock(),r=m.send('Hey guys, pick a color');await tick();
 m.answer('Lead','Blue');await tick();
 const later=m.send('Explain that.');await tick();
 m.answer('Peer','AGREE\nGood contrast.');await r;
 assert.equal(m.w.busy('room'),true);assert.match(visible(m.cards()[0]),/Blue/);
 assert.doesNotMatch(m.cards()[1],/No complete answer|Review incomplete/);
 m.answer('Follow','It is readable.');await later;
 assert.equal(m.w.busy('room'),false);assert.match(m.cards()[0],/Agreed by/);
 assert.equal(m.calls.length,3);
 for(const limit of [2,3]){
  const d=mock();d.f.limit=limit;
  const result=d.send('Choose a label.');await tick();
  d.answer('Lead','Activity');await tick();
  d.answer('Peer','REPLACE\r\nProgress');await tick();
  if(limit===3)d.answer('Polish','OBJECT\nThis implies a percentage.');
  await result;
  assert.equal(d.calls.length,limit);assert.doesNotMatch(d.cards()[0],/Agreed by/);
  assert.match(d.cards()[0],limit===3?/Review split/:/unconfirmed/);
  assert.match(visible(d.cards()[0]),/Progress/);
  if(limit===3)assert.match(visible(d.cards()[0]),/percentage/);
 }
 const bad=mock(),result=bad.send('Summarize this');await tick();
 bad.answer('Lead','One answer');await tick();bad.answer('Peer','AGREE-ish\nMaybe');await result;
 assert.match(bad.cards()[0],/Review incomplete/);assert.doesNotMatch(bad.cards()[0],/Agreed by/);
 assert.match(visible(bad.cards()[0]),/One answer/);

 for(const fault of ['truncated','missing note','same provider','protocol','scope']){
  const x=mock();const run=x.send('Pick one');await tick();
  x.answer('Lead','A');await tick();
  x.answer('Peer',fault==='missing note'?'AGREE':'AGREE\nA meets the requirement.');await run;
  const brief=x.events.find(e=>e.call?.exchange.stage==='Peer');
  if(fault==='same provider')brief.call.provider='0';
  if(fault==='protocol')brief.body=brief.body.replace('answer-v1','unrecognized-v2');
  if(fault==='scope')brief.body=brief.body.replace('"draft":"A"','"draft":"B"');
  if(fault==='truncated')x.events.push({client:'Receipt',thread:brief.thread,body:'Response #'+brief.call.seq+' · {"truncated":true}'});
  assert.doesNotMatch(x.cards()[0],/Agreed by/,fault);
 }
 const stop=mock(),st=stop.send('/talk colors');await tick();
 stop.w.stop('room');stop.answer('Lead','Blue');await st;
 assert.equal(stop.calls.length,1);assert.doesNotMatch(stop.cards()[0],/Agrees/);
 const change=mock();await change.send('/trio rank these');change.f.$('talk-agent').checked=true;
 change.f.message.value='changed';await assert.rejects(async()=>change.f.submit(),/changed/);
 assert.equal(change.calls.length,0);
 const fail=mock(),turn=fail.send('/talk pick');await tick();fail.pending[0].reject(Error('down'));await turn;
 assert.equal(fail.calls.length,1);assert.equal(fail.w.busy('room'),false);
 const lost=mock(),fallback=lost.send('Pick the best option');await tick();
 lost.events[0].call.state='uncertain';
 lost.pending[0].reject(Object.assign(Error('Stream interrupted'),{terminal:true,uncertain:true}));await tick();
 assert.deepEqual(lost.calls.map(x=>x.provider),['0','1']);
 assert.match(lost.calls[1].text,/independently/);
 lost.answer('Peer','Use option A.');await fallback;
 assert.match(lost.cards()[0],/Claude answered/);assert.doesNotMatch(lost.cards()[0],/Agreed by/);
 assert.match(visible(lost.cards()[0]),/Use option A/);
 const queued=mock();await queued.send('/trio choose a route');queued.f.$('talk-agent').checked=true;
 const active=queued.f.submit();await tick();
 assert.equal(queued.t.canFollow('@gemini check the date'),true);
 assert.equal(queued.t.canFollow('@hermes check the date'),false);
 assert.equal(queued.t.canFollow('@openai calculate'),false);
 queued.f.$('talk-agent').checked=false;
 await queued.send('@gemini check the date');
 assert.throws(queued.f.submit,/Approve/);
 queued.f.$('talk-agent').checked=true;
 const behind=queued.f.submit();await tick();
 assert.equal(queued.calls.length,2);
 queued.answer('Check','Earlier result');await tick();
 assert.equal(queued.calls[2].provider,'2');assert.equal(queued.calls[2].native_consent,true);
 assert.doesNotMatch(queued.calls[2].text,/Earlier result/);
 queued.answer('Follow','The date is fine');await behind;
 queued.answer('Lead','Main');await tick();
 queued.answer('Peer','UNSURE\nConflicting dates.');await active;
 assert.equal(queued.calls.length,4);assert.match(queued.cards()[0],/Unsure/);
 const cancelled=mock();await cancelled.send('/trio stop');cancelled.f.$('talk-agent').checked=true;
 const primary=cancelled.f.submit();await tick();
 await cancelled.send('@gemini check the date');const held=cancelled.f.submit();await tick();
 cancelled.w.stop('room');cancelled.answer('Check','Check');cancelled.answer('Lead','Lead');
 await Promise.all([held,primary]);assert.equal(cancelled.calls.length,2);
 console.log('Short discussions passed. Bound recipients, one parallel follow-up, lane limits, stale consent, failure, Stop and receipt-backed attribution.');
})().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>clearTimeout(timer));
