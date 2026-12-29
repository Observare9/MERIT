'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const ui={};
function element(){
 return {value:'',children:[],dataset:{},setCustomValidity(msg){this.invalid=msg},
  add(node){this.children.push(node)},append(...kids){this.children.push(...kids)},
  replaceChildren(...kids){this.children=kids;this.value=''},showModal(){this.open=true},close(){this.open=false}};
}
const html=fs.readFileSync('web/index.html','utf8');
for(const [,key] of html.matchAll(/id="discuss-([\w-]+)"/g))ui[key]=element();
const people=['plan','agent','plan','api'].map((access,i)=>({id:'p'+i,name:'M'+i,model:'v',access}));
const state={epoch:'one',desktop:true,isolated_text:{p2:'codex'}}, current={room:{mode:'selected'}};
const calls=[], window={};
let wait=false,release,scenario;
const context={state,current,window,roomProviders:()=>people,effortFor:id=>id==='p0'?'high':'default',message:{value:'original'},
 $:id=>ui[id.slice(8)],rid:()=>1,Option:class{constructor(text,value){this.value=value}},
 document:{createElement:element,createTextNode:t=>t},refresh:()=>{},
 api:async(path,data)=>{
  assert.equal(path,'discussion');calls.push(data);
  if(data.op==='start')return {id:'i',state:'active',speaker:'A',calls:0};
  if(data.op==='stop')return {};
  if(scenario)return scenario.shift();
  if(wait)await new Promise(r=>{release=r});
  return {id:'i',state:'candidate',calls:1,message:{number:1,speaker:'A',recipient:'user',
   kind:'FINAL',text:'<script>untrusted</script>'}};
 }};
const team=fs.readFileSync('web/team.js','utf8');
vm.runInNewContext(team.slice(team.indexOf('// Explicit directions'),team.indexOf('// A short discussion')),context);
vm.runInNewContext(fs.readFileSync('web/discussion.js','utf8'),context);
const sync=mode=>window.MeritDiscussion.sync({mode},people);
(async()=>{
 sync('glass');assert(ui.open.hidden);
 sync('selected');assert(!ui.open.hidden);
 const {splitDraft,offer}=window.MeritDiscussion;
 people.forEach((p,i)=>{p.name=['Ann','Anna','Bo','May'][i];p.provider=['chatgpt','agy','claude','openai'][i]});
 const split=text=>splitDraft(text,people);
 const notices=[];context.notify=t=>notices.push(t);
 for(const q of ['Ann, tell Bo, “Close the door.”','Bo, finish the poster. May is the deadline.',
  'Ann asked Bo to sweep and May to dust.','“Anna, stand up. Bo, sit down,” read May from the script.',
  'May, call Ann. Bo already called Anna.','Anna, ask Ann about prices.','Anna, check.\n> Bo, skip.']){
  assert(!split(q)?.pair,q);
 }
 for(const q of ['Anna, sit down. Ann, I mean Anna, stay there.','Ann, wash the brushes. Bo, don’t.',
  'Anna, read page one. Bo, if you could just...','Ann, a. Bo, b. Anna, c.','Anna, a. Anna, b.',
  'Ann, a. Bo, b. Missing, review.','Ann, fix. May, review.','ChatGPT, fix. Bo, test.']){
  assert(split(q)?.review,q);
 }
 for(const q of ['Ann, open the window. Bo, close the door.','Bo, wait here. Ann, come with me.',
  '@Anna: propose\n@Bo: test','Anna, draw a circle. Ann, colour it in.','Gemini, propose. Claude, test.']){
  assert(split(q)?.pair,q);
 }
 const draft='Anna, check delivery. Ann, test it.';
 assert(offer(draft,true));assert.equal(notices.length,1);
 assert(offer(draft,false));assert.equal(ui.A.value,'p1');assert.equal(ui.B.value,'p0');
 assert.equal(ui.a.value,'check delivery.');assert.equal(ui.b.value,'test it.');
 assert.equal(ui.C.value,'');assert(!ui.native.checked);assert.equal(calls.length,0);
 ui.native.checked=true;ui.swap.onclick();assert.equal(ui.A.value,'p0');assert.equal(ui.a.value,'test it.');
 assert(!ui.native.checked);ui.close.onclick();
 context.message.value='';ui.open.onclick();ui.example.onclick();
 const first=[ui.goal.value,ui.a.value,ui.b.value];
 assert.match(ui.test.textContent,/Wednesday/);ui.example.onclick();
 assert.match(ui.test.textContent,/Tuesday/);assert.equal(ui.goal.value,first[0]);
 assert.equal(ui.a.value,first[1]);assert.notEqual(ui.b.value,first[2]);assert.equal(calls.length,0);
 ui.close.onclick();context.message.value='original';
 ui.open.onclick();
 assert.equal(ui.A.value,'');assert.equal(ui.C.value,'');
 assert.equal(ui.A.children.length,4);assert.equal(ui.C.children.length,2);
 ui.A.value='p1';ui.B.value='p0';ui.C.value='p2';ui.C.onchange();
 assert(ui.native.required);assert(ui.task.required);
 ui.native.checked=true;ui.limit.value='8';ui.task.value='standalone';
 const start=()=>ui.plan.onsubmit({preventDefault(){}});
 await start();
 assert.equal(calls.length,2);assert.equal(calls[0].seats.join(','),'p1,p0,p2');
 assert.equal(calls[0].efforts.join(','),'default,high,default');
 assert.equal(calls[0].task,'standalone');
 assert.deepEqual(Object.keys(calls[1]).sort(),['after','id','op','run']);
 assert.equal(ui.feed.children[1].children[1],'<script>untrusted</script>');
 assert.equal(ui.meter.value,1);assert.equal(ui.meter.max,8);assert.match(ui.waiting.textContent,/No pending/);
 let copied;context.copyText=text=>{copied=text};ui.copy.onclick();assert.equal(copied,'<script>untrusted</script>');
 assert.equal(context.message.value,'original');
 assert.equal(calls[0].assign_on_open,undefined);
 assert.equal(calls[0].require_followup,undefined);
 ui.auto.checked=true;ui.task.oninput();assert.equal(ui.auto.checked,false);
 ui.auto.checked=true;
 ui.followup.checked=true;ui.limit.value='5';
 await start();assert.equal(calls.length,2);assert.match(ui.status.textContent,/6 calls/);
 ui.limit.value='8';
 await start();
 assert.equal(calls[2].require_followup,true);
 assert.equal(calls[2].assign_on_open,true);
 assert.equal(ui.feed.children.at(-2).children[1],'standalone');
 ui.C.onchange();assert.equal(ui.auto.checked,false);
 state.isolated_text={};
 await start();assert.equal(calls.length,4);assert.match(ui.status.textContent,/expired/);
 state.isolated_text={p2:'codex'};
 ui.feed.replaceChildren();
 wait=true;const pending=start();await new Promise(setImmediate);
 await ui.stop.onclick();release();await pending;
 assert.equal(calls.at(-1).op,'stop');assert.equal(ui.feed.children.length,1);
 wait=false;state.isolated_text={p2:'codex'};
 ui.A.value='p1';ui.B.value='p0';ui.C.value='p2';ui.C.onchange();
 ui.native.checked=true;ui.limit.value='8';ui.task.value='standalone';ui.auto.checked=true;ui.followup.checked=false;
 const reply=(number,speaker,recipient,kind,parent,waiting,links=[],state='active')=>({
  id:'i',calls:number,speaker:'A',state,waiting,links,message:{number,speaker,recipient,kind,parent,text:'example'}});
 const before=[reply(1,'A','B','ASK',0,[1]),reply(2,'C','peers','RESULT',0,[1])];
 scenario=[...before,reply(3,'B','user','PASS',1,[1],[],'unresolved')];
 await start();assert.equal(scenario.length,0);
 assert.match(ui.waiting.textContent,/Unanswered #1 from Ann/);
 const ask=()=>ui.feed.children.find(e=>e.dataset.number==='1');
 assert.equal(ask().dataset.waiting,'yes');
 assert.doesNotMatch(ask().children[0].textContent,/reply #2/);
 scenario=[...before,reply(3,'B','A','ANSWER',1,[],[[1,3]]),reply(4,'A','user','FINAL',0,[],[[1,3]],'candidate')];
 await start();assert.equal(scenario.length,0);
 assert.equal(ask().dataset.waiting,undefined);
 assert.match(ask().children[0].textContent,/reply #3$/);
 assert.equal(ask().children[0].textContent.split('reply #').length,2);
 console.log('Discussion UI passed. Neutral seats, native consent, fixed task, text display and Stop.');
})().catch(err=>{console.error(err);process.exitCode=1});

// Submit through the real composer function with no provider available.
{
const load=name=>fs.readFileSync('web/'+name,'utf8');
const nodes={};
const field=()=>({value:'',children:[],dataset:{},setCustomValidity(t){this.error=t},
replaceChildren(...xs){this.children=xs;this.value=''},append(...xs){this.children.push(...xs)},add(x){this.children.push(x)},
showModal(){this.open=true},close(){this.open=false}});
const html=load('index.html');
for(const [,name] of html.matchAll(/id="discuss-([\w-]+)"/g))nodes[name]=field();
const room={mode:'selected'};
const people=['Mira','Rio','Ann','Anna'].map((name,i)=>({id:'p'+i,name,access:i===0?'agent':'plan',provider:['agy','chatgpt','claude','claude'][i],model:'variant'+i}));
const context={$:id=>nodes[id.slice(8)],state:{desktop:true,epoch:1},current:{room},rid:()=>1,roomProviders:()=>people,
message:{value:''},destination:{value:'team'},attached:[],libraryOn:false,travel:false,activeSkill:'',
isPreparing:()=>false,responding:false,dialog:{open:false},window:{},effortFor:()=> 'default',
document:{createElement:field,createTextNode:t=>t},Option:class{constructor(title,v){this.value=v}},refresh(){},
notify(t){context.notice=t},api:async(k,data)=>{throw Error('Unexpected request')}};
const team=load('team.js'),app=load('app.js');
vm.createContext(context);
vm.runInContext(team.slice(team.indexOf('// Explicit directions'),team.indexOf('// A short discussion')),context);
vm.runInContext(load('discussion.js'),context);
vm.runInContext(app.slice(app.indexOf('async function submitMessage('),app.indexOf("$('composer').onsubmit=guard")),context);
context.window.MeritDiscussion.sync(room,people);
(async()=>{
let n=0;
for(const p of people)for(const q of people)if(p!==q)
for(const separator of ['. ','! ','? ','; ','\n','\r\n'])
for(const style of ['plain','mention'])for(const destination of ['ask:p1','team']){
 const text=(style==='mention'?'@':'')+p.name+', prepare'+separator+(style==='mention'?'@':'')+q.name+': check';
 context.message.value=text;context.destination.value=destination;
 await context.submitMessage();
 assert(nodes.panel.open,text);assert.equal(nodes.A.value,p.id,text);assert.equal(nodes.B.value,q.id,text);
 assert.equal(nodes.b.value,'check');assert.equal(nodes.C.value,'');assert(!nodes.native.checked);
 assert.equal(context.message.value,text);
 nodes.close.onclick();n++;
}
for(const text of ['Mira, plan. Rio, review. Anna, do it.','Mira, plan. Bob, review.','Mira, plan. Claude, test.',
'Mira, plan. Rio, don’t.','Mira, plan. Mira, review.','Mira, plan. Rio, check...']){
 context.message.value=text;context.notice='';await context.submitMessage();assert(!nodes.panel.open);assert(context.notice,text);
}
context.attached=[{id:3}];context.message.value='Mira, plan. Rio, review.';context.notice='';await context.submitMessage();
assert.match(context.notice,/references/);
console.log('Composer passed',n,'addressed drafts and 7 stopped drafts. No provider dispatch.');
// A prepared room takes exactly one question from this same composer.
 context.document.createElement=()=>Object.assign(field(),{setAttribute(){}});
 const calls=[],chat=context.window.MeritInChat;
 const node=id=>nodes[id]??=(Object.assign(field(),{
  setAttribute(){},classList:{toggle(){}},before(n){for(const kid of n.children)nodes[kid.id]=kid},
  querySelector:()=>null,querySelectorAll:()=>[]
 }));
 const turns=new Map([[7,{prompt:{body:'<task>'},parts:[{providerId:'p0'}],body:'FINAL: <reply>'}]]);
 const index={turns};
 let release;
 Object.assign(context,{$:node,structuredClone,attached:[],tab:'all',drafts:new Map(),
  txt(){},resize:()=>chat.controls(),entries:()=>chat.render(index),date:()=>'',esc:s=>s.replaceAll('<','&lt;'),
  api:async(path,data)=>{
   assert.equal(path,'discussion');calls.push(data);
   if(data.op==='start')return {id:'one',speaker:'A',state:'active',calls:0};
   if(data.op==='stop')return {};
   await new Promise(resolve=>{release=resolve});
   return {seq:7,state:'candidate',waiting:[],message:{speaker:'A',kind:'FINAL',text:'<reply>'}};
  },readChat:async()=>({room,events:[7],epoch:1})});
 context.window.MeritChat={collect:()=>index,mark:()=>'',follow(){}};
 context.message.focus=()=>{};context.current.events=[];
 context.state.isolated_text={p2:'native'};
 context.roomProviders=()=>people.slice(0,3);
 const plan={seats:['p0','p1','p2'],efforts:Array(3).fill('default'),a:'one',b:'two',task:'fixed',
  limit:8,assign_on_open:true,require_followup:true,native:true};
 assert.throws(()=>chat.configure(1,{...plan,native:false}));
 chat.configure(1,plan);
 plan.task='changed';
 context.message.value='Question <one>';
 await context.submitMessage(true);
 context.attached=[{id:3}];await context.submitMessage();
 assert.equal(calls.length,0);
 context.attached=[];
 const submitted=context.submitMessage();await new Promise(setImmediate);
 assert.equal(calls[0].goal,'Question <one>');assert.equal(calls[0].task,'fixed');
 context.message.value='duplicate';await context.submitMessage();
 assert.deepEqual(calls.map(c=>c.op),['start','step']);
 release();await submitted;
 assert.equal(chat.phase(),'done');
 const view=node('timeline').innerHTML;
 assert.match(view,/Question &lt;one>/);assert.match(view,/&lt;reply>/);assert.match(view,/&lt;task>/);
 assert.doesNotMatch(view,/<reply>|<task>/);
 turns.get(7).body='FINAL: different';assert.equal(chat.render(index),false);
 await context.submitMessage();assert.equal(calls.length,2);
 console.log('Prepared chat passed. Typed question, fixed task, repeat send, saved text and markup.');
})().catch(e=>{console.error(e);process.exitCode=1})
}
