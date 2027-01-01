'use strict';
// Offline contract test using lightweight test doubles, no browser, UI or network.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const {webcrypto}=require('node:crypto');
const html=fs.readFileSync('web/index.html','utf8');
// Check the authored palette tokens. Browser scrolling and system colors require a visual pass.
function checkMenuFocus(){
 const css=fs.readFileSync('web/style.css','utf8');
 assert.match(css,/\.dialog-list \.line-btn:focus-visible\{outline:2px solid var\(--ink\);outline-offset:-\d+px/);
 assert.match(css,/forced-colors:active.*outline-color:ButtonText/);
 const luminance=hex=>{
   const raw=hex==='white'?'ffffff':hex.slice(1);
   const [r,g,b]=(raw.length===3?raw.replace(/./g,'$&$&'):raw).match(/../g).map(pair=>parseInt(pair,16)/255)
     .map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);
   return .2126*r+.7152*g+.0722*b;
 };
 for(const dark of ['yes','no'])for(const palette of ['default','slate','midnight','cedar']){
   const colors={};
   for(const [,sel,vars] of css.matchAll(/^:root([^{}]*)\{([^{}]*)\}/gm)){
     if(sel.includes('data-dark')&&!sel.replaceAll('"','').includes('data-dark='+dark+']'))continue;
     if(sel.includes('data-palette')&&!sel.includes('data-palette='+palette+']'))continue;
     for(const [,key,value] of vars.matchAll(/--(surface|hover|ink|bg):([^;}]+)/g))colors[key]=value;
   }
   for(const key of ['surface','hover','bg']){
     const a=luminance(colors.ink),b=luminance(colors[key]);
     assert.ok((Math.max(a,b)+.05)/(Math.min(a,b)+.05)>=3,palette+' '+dark+' '+key);
   }
 }
}
checkMenuFocus();
const data=new Map();
const memory={getItem:k=>data.get(k)??null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k)};
const inert=()=>{};
const E=()=>({value:'',dataset:{},style:{},hidden:false,attributes:{},focus:inert,open:false,scrollHeight:20,
 setAttribute(k,v){this.attributes[k]=v},addEventListener:inert,classList:{toggle:inert},querySelectorAll:()=>[],
 close(){this.open=false},showModal(){this.open=true},querySelector:()=>null});
// Match the generator's exact script layout. Only checked-in JS runs in the VM.
function travelSeed(bundle,portable,app){
 const start='<script>window.MERIT_SEED=',end=';</script><script>';
 const i=bundle.indexOf(start),j=bundle.indexOf(end,i+start.length);
 assert.ok(i>=0&&j>i+start.length,'Missing Travel seed');
 const expected=end+portable+'</script><script>'+app+'</script></body>';
 assert.ok(bundle.startsWith(expected,j),'Travel scripts differ from source');
 assert.equal(bundle.toLowerCase().split('<script').length,4,'Unexpected Travel script count');
 const seed=JSON.parse(bundle.slice(i+start.length,j));
 assert.ok(Array.isArray(seed.skills)&&Array.isArray(seed.example));
 return seed;
}
async function exercise(travel){
 const elements=Object.fromEntries([...html.matchAll(/ id="([^"]+)"/g)].map(m=>[m[1],E()]));
 const document={documentElement:E(),body:E(),addEventListener:inert,querySelector:()=>E(),getElementById:k=>elements[k]};
 const window={crypto:webcrypto, MERIT_SEED:{example:[['GitHub','review','One result']],skills:[]},
       localStorage:memory,addEventListener:inert};
 const ctx=vm.createContext({window,document,localStorage:memory,crypto:webcrypto,matchMedia:()=>({matches:true,addEventListener:inert}),
   location:{hash:''},history:{replaceState:inert,pushState:inert},navigator:{platform:'Win32'},innerHeight:900,innerWidth:1350,
   setTimeout:inert,clearTimeout:inert,setInterval:inert,URLSearchParams,TextEncoder,console,AbortSignal});
 const run=s=>vm.runInContext(s,ctx);
 const source=name=>fs.readFileSync('web/'+name+'.js','utf8').replaceAll('\r\n','\n');
 const app=source('app');
 if(!travel){
   ctx.fetch=async url=>({ok:true,json:async()=>({runs:[],project:'MERIT',version:'0.6.0',rooms:{},projects:[],documents:0,skills:[],profiles:[],providers:[],token:'test'})});
 }
 if(travel){
   const portable=source('portable');
   if(process.argv[2]){
     const bundle=fs.readFileSync(process.argv[2],'utf8');
     window.MERIT_SEED=travelSeed(bundle,portable,app);
     assert.throws(()=>travelSeed('',portable,app),/Missing Travel seed/);
     assert.throws(()=>travelSeed(bundle,portable,app+' '),/differ from source/);
     assert.throws(()=>travelSeed(bundle+'<script></script>',portable,app),/script count/);
   }
   run(portable);
 }
 run(app);
 await new Promise(resolve=>setImmediate(resolve));
 assert.ok(!elements.trouble.textContent,elements.trouble.textContent);
 assert.equal(elements.destination.value,'lookup');
 assert.equal(document.documentElement.dataset.dark,'yes');
 run("themeUpdate({mode:'light',accent:'clay',size:'large'})");
 assert.equal(document.documentElement.dataset.dark,'no');assert.equal(document.documentElement.dataset.accent,'clay');
 run("themeUpdate({mode:'system'})");
 const names=['Decafé','My Café','Café: Menu','Our Café','Tea'];
 ctx.commands=names.map((label,i)=>({label,keywords:i===1?'bar':''}));
 assert.equal(run("rankCommands(commands,'CAFÉ!').map(x=>x.label).join('|')"),'Café: Menu|My Café|Our Café|Decafé');
 assert.equal(run("rankCommands(commands,'cafe-bar')[0].label"),'My Café');
 assert.equal(run("rankCommands(commands,'').length"),5);
 assert.equal(run("sourceText('<img src=bad>')"),'&lt;img src=bad&gt;');
 assert.equal(run("formattedAnswer('**<img>**')"),'<strong>&lt;img&gt;</strong>');
 assert.equal(run("formattedAnswer('\x60<script>\x60')"),'<code>&lt;script&gt;</code>');
 if(!travel){
  elements.destination.selectedOptions=[{text:'ChatGPT'}];
  run("state.providers=[{id:'ollama:q',name:'Qwen',access:'local'},{id:'chatgpt:a:reg',name:'ChatGPT',provider:'chatgpt',access:'plan'},{id:'agy:default',name:'Agent',access:'agent'}];destinations()");
  assert.equal(elements.destination.value,'ask:chatgpt:a:reg');
  assert.equal(run("textRoutes().map(p=>p.id).join(',')"),'ollama:q,chatgpt:a:reg');
  run("state.providers=state.providers.slice(1);destinations()");
  assert.ok(!elements.destination.innerHTML.includes('Two-model review'));
  run("current={run:{id:'pair-test'},room:{mode:'selected',members:['chatgpt:a:reg','agy:default'],unavailable:[]},events:[]};destinations()");
  assert.equal(elements.destination.value,'team');
  run("current.room={mode:'selected',members:['chatgpt:a:reg'],unavailable:['Gemini']};destinations()");
  assert.equal(elements.destination.value,'team');
  await assert.rejects(run("readyPrompt('Synthetic prompt')"),/teammate is unavailable/);
  run("current=null;destinations()");
  elements['add-profile']=E();
  elements['profile-list']=E();
  ctx.rows=[
   {name:'Local',available:true,skills:['research'],successes:0,attempts:2},
   {name:'<label>',available:false,skills:[],successes:'<count>',attempts:'A & B'}
  ];
  run("state.profiles=rows;profiles()");
  const summary=elements.fields.innerHTML;
  assert.ok(summary.includes('0 of 2 accepted'));
  assert.ok(summary.includes('&lt;label&gt;'));
  assert.ok(summary.includes('&lt;count&gt; of A &amp; B accepted'));
  assert.ok(!summary.includes('<count>'));
  run("state.profiles=[];dialog.close()");
  elements['access-mode']=E();
  run(fs.readFileSync('web/fleet.js','utf8'));
  run("connectionPanel({mode:'hybrid',account:'<test account>',saved:true,enabled:['chatgpt'],claude:true,agy:true,codex:true,api:false})");
  assert.ok(elements.fields.innerHTML.includes('Continue with ChatGPT'));
  assert.ok(elements.fields.innerHTML.includes('&lt;test account&gt;'));
  assert.ok(!elements.fields.innerHTML.includes('Include session API keys'));
  assert.ok(elements.fields.innerHTML.includes('Review access'));
  run("connectionPanel({mode:'custom',saved:false,enabled:[],api:true})");
  assert.ok(elements.fields.innerHTML.includes('Include session API keys'));
  run(fs.readFileSync('web/health.js','utf8'));
  elements.list=E();
  for(const key of ['max','call','ack','total'])elements['budget-'+key]=E();
  run("state.desktop=true;state.budget={enabled:false,revision:'',used:0,left:0,ceiling:0,per_call:0};settings()");
  assert.match(elements.fields.innerHTML,/Health and backups/);
  assert.match(elements.fields.innerHTML,/API budget/);
  const index=elements.fields.innerHTML.split('<b>API budget</b>')[0].split('data-item="').pop().split('"')[0];
  await elements.list.onclick({target:{closest:()=>({dataset:{item:index}})}});
  assert.equal(elements['dialog-title'].textContent,'API budget');
  assert.equal(elements.submit.textContent,'Enable paid APIs');
  assert.equal(elements['budget-ack'].checked,false);
  run("state.phone=true;settings()");
  assert.doesNotMatch(elements.fields.innerHTML,/Health and backups|API budget/);
  run("state.phone=false");
  // Delta reads only apply to the exact validated transcript and session.
  const endpoints=[];
  const base={run:{id:'room'},events:[{seq:5,body:'first'}],epoch:'one',snapshot_seq:5};
  let patch={run:base.run,epoch:'one',snapshot_seq:9,events:[{seq:9,body:'answer'}],links:[{seq:5,providerId:'member'}],after:5};
  ctx.base=base;
  ctx.localRead=async path=>{
   endpoints.push(path);
   return path.includes('&after=')?patch:{run:base.run,epoch:'new',snapshot_seq:1,events:[{seq:1,body:'fresh'}]};
  };
  run("state.run_delta=true;state.epoch='one';api=localRead");
  const merged=await run("readChat('room',base)");
  assert.equal(merged.events.length,2);
  assert.equal(merged.events[0].providerId,'member');
  assert.equal(base.events[0].providerId,undefined);
  assert.equal(endpoints[0],'run?id=room&after=5&epoch=one');
  for(const bad of [{after:6},{epoch:'two'},{events:[{seq:9},{seq:6}]},{snapshot_seq:11},
    {links:null},{links:[{seq:4}]},{links:[{seq:5,body:'unexpected overwrite'}]},
    {links:[{seq:5},{seq:5}]},{events:[{seq:'9'}]}]){
   const original=patch;patch={...patch,...bad};
   const fallback=await run("readChat('room',base)");
   assert.equal(fallback.events[0].body,'fresh');
   assert.equal(endpoints.at(-1),'run?id=room');
   patch=original;
  }
  ctx.partialRead=async()=>patch;
  run("api=partialRead");
  await assert.rejects(run("readChat('room')"),/complete chat history/);
  run("api=localRead;state.run_delta=false;delete state.epoch");
  // Load both real send handlers. Only replace the network and dynamic DOM.
  elements.dialog.close();
  document.createElement=E;document.body.append=inert;elements['voice-open'].before=inert;
  elements['compose-area'].prepend=inert;elements['route-progress'].replaceChildren=inert;
  elements.hint.insertAdjacentHTML=inert;
  for(const key of ['outgoing','agree','allow-chat','m-revoke','preview-text'])elements[key]=E();
  ctx.clearInterval=inert;
  run(fs.readFileSync('web/team.js','utf8'));
  const sent=[],prepared=[];
  ctx.stubApi=async (path,p)=>{assert.equal(path,'context');prepared.push(p);return {prompt:p.history?'scoped history '+p.question:p.question}};
  ctx.stubSend=async (path,p)=>{assert.equal(path,'consult');sent.push(p);elements.dialog.close();return 'chat'};
  run("api=stubApi;deliver=stubSend;state.desktop=true;state.providers[1].provider='agy';state.providers[0].efforts=['high'];saveEffort(state.providers[0].id,'high');message.value='hello'");
  await run("Promise.all([submitMessage(),submitMessage()])");
  assert.equal(sent.length,1);assert.equal(prepared.length,1);assert.equal(sent[0].effort,'high');
  assert.equal(sent[0].text,'scoped history hello');assert.equal(sent[0].save_native,false);
  assert.equal(elements.dialog.open,false);assert.equal(elements.go.title,'Send message');
  run("current={run:{id:'chat'},room:{members:state.providers.map(p=>p.id)}};historyOn=false");
  await run("submitMessage()");
  assert.equal(sent[1].text,'hello');assert.equal(prepared[1].run,'chat');
  await run("submitMessage(true)");
  assert.ok(elements.dialog.open);assert.equal(sent.length,2);elements.dialog.close();
  await run("libraryOn=true;submitMessage()");assert.ok(elements.dialog.open);elements.dialog.close();
  await run("libraryOn=false;attached=[{id:1}];submitMessage()");assert.ok(elements.dialog.open);elements.dialog.close();
  run("attached=[];destination.value='ask:agy:default'");
  await run("submitMessage()");assert.ok(elements.dialog.open);assert.equal(sent.length,2);
  assert.match(elements.fields.innerHTML,/allow-chat/);
  elements.agree.checked=true;elements['allow-chat'].checked=true;
  await run("submitAction()");assert.equal(sent.length,3);
  await run("submitMessage()");assert.equal(sent.length,4);assert.equal(sent[3].native_consent,true);
  elements['m-revoke'].onclick();await run("submitMessage()");assert.ok(elements.dialog.open);
  elements.dialog.close();run("destination.value='ask:chatgpt:a:reg'");
  const changed=run('submitMessage()');run("current.run.id='another'");
  await assert.rejects(changed,/changed/);assert.equal(sent.length,4);
  assert.equal(run("isPreparing()"),false);
  let finishContext,showDelay,cancel;
  ctx.setTimeout=(fn,delay)=>{if(delay===350)showDelay=fn};
  elements.hint.append=button=>{if(button.textContent==='Cancel before sending')cancel=button};
  elements.hint.replaceChildren=inert;
  ctx.stalled=async()=>new Promise(resolve=>{finishContext=resolve});
  const waiting=run("api=stalled;message.value='cancel this draft';submitMessage()");
  showDelay();
  assert.equal(elements.message.readOnly,false);assert.ok(cancel);
  cancel.onclick();
  assert.equal(run("isPreparing()"),false);
  assert.equal(elements.message.value,'cancel this draft');
  finishContext({prompt:'late response'});await waiting;
  assert.equal(sent.length,4,'late context was not dispatched');
  // A reply may arrive after the user withdraws future access or switches away and back.
  run("api=stubApi;current.run.id='chat';destination.value='ask:agy:default';message.value='synthetic review'");
  const chat=window.MeritChat,agent='ask:agy:default';
  let finishSend;
  ctx.deferredSend=()=>new Promise(resolve=>{elements.dialog.close();finishSend=resolve});
  run("deliver=deferredSend");
  async function beginReview(remember=true){
   await run("submitMessage(true)");
   assert.ok(elements.dialog.open);
   elements.agree.checked=true;elements['allow-chat'].checked=remember;
   finishSend=null;
   const pending=run('submitAction()');
   assert.ok(finishSend);
   return {pending,finish:finishSend};
  }
  for(const [label,interrupt] of [
   ['revoke button',()=>elements['m-revoke'].onclick()],
   ['explicit revoke',()=>chat.revoke()],
   ['switch back',()=>run("destination.value='ask:chatgpt:a:reg';destination.onchange();destination.value='ask:agy:default';destination.onchange()")],
   ['reset',()=>chat.clear()],
   ['history changed twice',()=>run("historyOn=true;resize();historyOn=false;resize()")]
  ]){
   chat.grant(agent);run('resize()');
   const turn=await beginReview();
   interrupt();
   assert.ok(!chat.allowed(agent),label+' must withdraw access immediately');
   turn.finish('chat');await turn.pending;
   assert.ok(!chat.allowed(agent),label+' must survive a late success');
  }
  const once=await beginReview(false);
  once.finish('chat');await once.pending;assert.ok(!chat.allowed(agent));
  const fresh=await beginReview();
  assert.ok(!chat.allowed(agent),'pending approval does not authorize follow-ups');
  fresh.finish('chat');await fresh.pending;assert.ok(chat.allowed(agent),'fresh approval works');
  const routes=[];
  elements['isolated-client']=E();
  ctx.captureRoute=async(path,p)=>{routes.push([path,p.isolated_client]);elements.dialog.close();return 'chat'};
  run("deliver=captureRoute;state.isolated_text={'chatgpt:a:reg':'codex'};destination.value='ask:chatgpt:a:reg';destination.onchange()");
  for(const use of [false,true]){
   await run("submitMessage(true)");
   assert.ok(elements.dialog.open);
   assert.match(elements.fields.innerHTML,/Use isolated Codex/);
   elements['isolated-client'].checked=use;
   await run('submitAction()');
  }
  await run("state.isolated_text={};submitMessage(true)");
  assert.doesNotMatch(elements.fields.innerHTML,/isolated-client/);
  await run('submitAction()');
  assert.deepEqual(routes,[['consult',undefined],['isolated-consult','codex'],['consult',undefined]]);
  console.log('Direct send passed. History, effort, duplicate prevention, previews, scoped native consent and chat changes.');
  return;
 }
 ctx.sample={title:'Sensor guide',body:'The sensor is a local instrument. <A & B> "note" and \'quote\''};
 const doc=await run("api('document',sample)");
 elements['doc-preview']=E();
 ctx.docId=doc.id;
 await run('viewDoc(docId)');
 assert.equal(elements['doc-preview'].textContent,ctx.sample.body);
 assert.ok(!elements.fields.innerHTML.includes('local instrument'));
 run('dialog.close()');
 await run("deliver('answer',{question:'sensor'},'sensor')");
 assert.match(elements.timeline.innerHTML,/Sensor guide/);
 assert.equal(run('current.events.length'),2);
 assert.equal(run("current.events[0].client"),'You');
 await run("deliver('note',{text:'new note',client:'You',thread:'personal'},'new note')");
 await run("save('checkpoint',{run:rid(),request_id:'c1',source:3,text:'Approved note'},'OK')");
 assert.match(elements.timeline.innerHTML,/Approved note/);
 assert.ok(elements.timeline.innerHTML.includes('data-source="3"'));
 run("current.events.push({...current.events[0],seq:'<number>',source:'<reference>',client:sample.body,body:sample.body});entries()");
 const timeline=elements.timeline.innerHTML;
 assert.ok(timeline.includes('&lt;A &amp; B&gt; &quot;note&quot; and &#39;quote&#39;'));
 for(const raw of ['<number>','<reference>','<A & B>'])assert.ok(!timeline.includes(raw));
 run('current.events.pop();entries()');
 await run("newRun()");
 assert.equal(elements.home.hidden,false);
 assert.equal(run("state.runs.length"),1);
 await run("demo()");
 assert.match(elements.title.textContent,/pstack/);
 console.log('Passed desktop and Travel shell tests, appearance, command ranking, chat, lookup, memory and example.');
}
exercise(false).then(()=>exercise(true)).catch(e=>{console.error(e);process.exitCode=1});
