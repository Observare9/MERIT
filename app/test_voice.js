'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const {webcrypto}=require('node:crypto');
const noop=()=>{},providers=[
 {name:'Claude',provider:'claude',id:'claude',efforts:['default']},
 {name:'Qwen',provider:'ollama',id:'ollama:qwen',model:'qwen',efforts:['default','on','off']}];
function node(){
 return {style:{},dataset:{},value:'',children:[],focus:noop,setAttribute:noop,addEventListener:noop,remove:noop,
 append(...kids){this.children.push(...kids)},prepend(...kids){this.children.unshift(...kids)},replaceChildren(...kids){this.children=kids},
 classList:{toggle:noop},getBoundingClientRect:()=>({width:width}),
 getContext:()=>({fillRect(){rects++},drawImage:noop})};
}
let width=880,rects=0,spoken;
const els={},$=k=>els[k]??=node(),calls=[];
class Speech{
 start(){spoken=this} abort(){} stop(){}
}
Speech.prototype.processLocally=false;
const window={SpeechRecognition:Speech,matchMedia:()=>({matches:false,addEventListener:noop,removeEventListener:noop})};
const ctx=vm.createContext({document:{createElement:node,documentElement:node()},window,ResizeObserver:class{observe(){}disconnect(){}},
 MutationObserver:class{observe(){}disconnect(){}},navigator:{language:'en-US'},innerWidth:950,
 bind:noop,resize:noop,dialog:node(),state:{providers},roomProviders:()=>{
  const room=ctx.state.rooms?.[ctx.rid()];
  return providers.filter(p=>!room||room.members.includes(p.id));
 },textRoutes:()=>ctx.roomProviders().filter(p=>p.access!=='agent'),destination:{value:'ask:claude'},$,txt:(id,v)=>$(id).textContent=v,
 esc:String,modal:noop,entries:noop,guard:f=>f,crypto:webcrypto,encode:encodeURIComponent,notify:noop,refresh:noop,
 rid:()=> 'fixture',setInterval:noop,clearInterval:noop,cancelAnimationFrame:noop,requestAnimationFrame:noop,
 api:async(path,data)=>{if(path==='consult'){calls.push(data);return {seq:3}}
 return {events:[{seq:3,body:'fixture'}]}}});
function run(s){return vm.runInContext(s,ctx)}
for(const f of ['fleet'])run(fs.readFileSync('web/'+f+'.js','utf8'));
const ps=[{id:'q',voiceName:'Qwen'},{id:'c',voiceName:'Claude'},{id:'g',voiceName:'Gemini'}];
assert.equal(JSON.stringify(ctx.voiceTarget('Claude, check logs',ps)),JSON.stringify({id:'c',text:'check logs'}));
for(const text of ['Hey Claude, hi','Qwen:  ','Qwen: ,','ClaudeX do it','hi'])assert.equal(ctx.voiceTarget(text,ps),null);
assert.equal(ctx.voiceTarget('Qwen hi',[...ps,{id:'q2',voiceName:'qwen'}]),null);
const aliases=ctx.voiceNames([
 {provider:'claude',model:'claude-opus-5-6',id:'a'},
 {provider:'claude',model:'claude-sonnet-5-6',id:'b'},
 {provider:'chatgpt',model:'gpt-6.3-astra',id:'c'},
 {provider:'chatgpt',model:'gpt-6.2-astra',id:'d'},
 {provider:'openai',model:'gpt-6.3-astra',id:'e',access:'api'}
]);
assert.deepEqual([...aliases.values()],['Opus 5.6','Sonnet 5.6','Astra 6.3','Astra 6.2','API GPT']);
const spokenRoster=Array.from(aliases,([id,voiceName])=>({id,voiceName}));
assert.equal(ctx.voiceTarget('Astra, compare the drafts',spokenRoster),null);
assert.equal(ctx.voiceTarget('Astra 6.2, compare the drafts',spokenRoster).id,'d');
(async()=>{
 const check=ctx.window.MeritChecks;
 assert.equal(check.eligible({provider:'openai',id:'openai:v',access:'api'}),false);
 assert.equal(check.eligible({provider:'hermes',id:'hermes:v',access:'agent'}),false);
 assert.equal(check.eligible({provider:'agy',id:'agy:a',access:'agent'}),true);
 ctx.performance=performance;
 {
  const rows=['A','B','C','D','E'].map(code=>({p:{id:'agy:'+code,access:'agent',provider:'agy'},code}));
  let requests=0,receipts=0;
  const b={rows,active:true};
  await check.execute(b,'test',async(path,q)=>{
   if(path.startsWith('run?'))return {events:[{seq:2,actual:'mock'}]};
   const code=q.provider.slice(-1);
   const answer=({A:'B',B:'A',C:'C',D:'D',E:'E'})[code];
   if(path==='consult'){
    requests++;
    assert.equal(q.native_consent,true);
    assert.ok(q.text.startsWith('Reply with exactly '+code+' and nothing else.'));
    if(['C','D'].includes(code))throw Error('No acknowledgement');
   }else{
    assert.equal(path,'receipt');receipts++;
    if(code==='D')return {state:'uncertain'};
   }
   return {...q,seq:2,answer,state:'saved',run:code==='E'?'wrong':q.run};
  },()=>{});
  assert.deepEqual(rows.map(r=>r.status.split(' · ')[0]),['Wrong reply','Wrong reply','Verified','Unconfirmed','Unconfirmed']);
  assert.ok(rows[2].status.includes('Reported: mock'));
  assert.deepEqual([requests,receipts,b.active],[5,5,false]);
  let sent=0;
  const stopped={rows:rows.slice(0,2),active:true};
  await check.execute(stopped,'test',async(path,q)=>{
    if(path==='consult'){sent++;stopped.stop=true}
    return {...q,seq:2,answer:'A',state:'saved'};
  },()=>{});
  assert.equal(sent,1);assert.equal(stopped.rows[1].status,'Stopped before sending');
  console.log('Model tests passed: wrong codes, lost replies, identity, no retries and stop.');
 }
 providers.push({id:'agy:default',name:'Antigravity',access:'agent',provider:'agy',efforts:['default']});
 ctx.room('call');assert.equal($('stage').children.length,2);$('microphone').onclick();
 assert.ok(!$('audience').innerHTML.includes('Antigravity'));
 assert.ok(spoken.processLocally);
 spoken.onresult({results:[[{transcript:'Qwen, hello'}]]});spoken.onend();
 assert.equal(calls.length,0);assert.equal($('spoken').value,'hello');
 await $('send-voice').onclick();await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual(calls.map(x=>x.provider),['ollama:qwen']);
 assert.equal(calls[0].text,'hello');
 $('audience').onchange({target:{value:'claude',checked:true}});
 $('spoken').value='selected recipients only';await $('send-voice').onclick();
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(calls.length,3);
 assert.deepEqual(calls.slice(1).map(c=>c.provider).sort(),['claude','ollama:qwen']);
 $('audience').onchange({target:{value:'agy:default',checked:true}});
 $('spoken').value='do not dispatch';await $('send-voice').onclick();
 assert.equal(calls.length,3);
 window.releaseRoom();
 // A blocked recipient may exist on the server while absent from this chat.
 ctx.state.rooms={fixture:{members:['ollama:qwen']}};
 ctx.room();
 assert.ok(!$('audience').innerHTML.includes('Claude'));
 $('audience').onchange({target:{value:'claude',checked:true}});
 $('spoken').value='blocked';await $('send-voice').onclick();
 assert.equal(calls.length,3);
 window.releaseRoom();
 let activeRun,allocation;
 ctx.rid=()=>activeRun;
 ctx.select=async run=>{activeRun=run};
 const prior=ctx.api;
 ctx.api=async(path,body)=>{
  if(path==='room'){
   allocation=body;
   return {run:'locked',room:{members:body.members}};
  }
  assert.notEqual(path,'create');
  return prior(path,body);
 };
 ctx.room();$('spoken').value='first voice message';
 await $('send-voice').onclick();await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual([...allocation.members],['claude']);
 assert.equal(allocation.mode,'selected');
 assert.equal(calls.length,4);
 assert.equal(calls[3].run,'locked');
 window.releaseRoom();
 providers[0].access='api';
 ctx.state.budget={enabled:false,revision:'v',per_call:10,left:10};
 vm.runInContext(fs.readFileSync('web/health.js','utf8'),ctx);
 ctx.room();$('spoken').value='paid session';
 await assert.rejects($('send-voice').onclick(),/Paid APIs are off/);
 assert.equal(calls.length,4);
 assert.equal($('spoken').value,'paid session');
 ctx.state.budget.enabled=true;
 await $('send-voice').onclick();await new Promise(resolve=>setImmediate(resolve));
 assert.equal(calls[4].budget_revision,'v');
 assert.equal(calls[3].provider,'claude');
 assert.ok(!$('audience').innerHTML.includes('Qwen'));
 window.releaseRoom();
 console.log('Passed voice routing, group turns, room permissions and on-device recognition checks.');
})().catch(e=>{console.error(e);process.exitCode=1});
