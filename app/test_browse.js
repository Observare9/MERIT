'use strict';
// Exercise the actual panel handlers with synthetic rooms. No external pages,
// browser accounts, provider calls or services are needed for this suite.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const source=fs.readFileSync('web/browse.js','utf8');
const tick=()=>new Promise(done=>setImmediate(done));
function panel(flags={}){
 const nodes=new Map(),timers=new Set(),calls=[],sent=[];
 class Element{
  constructor(tag='div',id=''){
   this.tagName=tag;
   this.listeners={};this.attributes={};this.children=[];this.dataset={};this.value='';
   this.textContent='';this.id=id;
   const classes=new Set();
   this.classList={toggle:(c,v)=>v?classes.add(c):classes.delete(c),contains:c=>classes.has(c)};
  }
  set id(value){this._id=value;if(value)nodes.set(value,this)}
  get id(){return this._id}
  set innerHTML(value){
   this.html=value;
   for(const [,tag,id] of value.matchAll(/<([a-z]+)[^>]*\bid="([^"]+)"/g))new Element(tag,id);
  }
  get innerHTML(){return this.html}
  setAttribute(k,v){this.attributes[k]=v}
  removeAttribute(k){delete this.attributes[k];delete this[k]}
  addEventListener(k,f){this.listeners[k]=f}
  fire(type,extra={}){
   return this.listeners[type]({target:this,type,preventDefault(){},stopPropagation(){},...extra});
  }
  closest(tag){return this.tagName===tag?this:null}
  append(node){this.children.push(node)}
  replaceChildren(...nodes){this.children=nodes;this.html=''}
  after(node){this.append(node)}
  prepend(node){this.children.unshift(node)}
  focus(){document.activeElement=this}
 }
 new Element('div','compose-area');new Element('button','attach');
 const document=Object.assign(new Element(),{
  activeElement:null,body:new Element('body'),getElementById:id=>nodes.get(id),
  createElement:tag=>new Element(tag)
 });
 const window=Object.assign(new Element(),{MeritPage:{attach:data=>sent.push(data),navigate:()=>sent.push('ask')}});
 const node=id=>nodes.get('mb-'+id);
 const state={desktop:true,browse:true,instance:'test',epoch:'1',...flags};
 const env={
  room:'room-a',state,document,window,URL,AbortController,rid:()=>env.room,
  roomProviders:()=>[{id:'alpha',name:'Assistant A'},{id:'beta',name:'Assistant B'}],
  setTimeout:fn=>{timers.add(fn);return fn},clearTimeout:fn=>timers.delete(fn),
  api:async(path,data,signal)=>{
   calls.push({path,data,signal});
   return env.respond(data,path,signal);
  },
  respond:()=>snapshot()
 };
 vm.runInNewContext(source,env);
 const browser=window.MeritBrowse;
 const click=(key,extra={})=>node('panel').fire('click',{target:typeof key==='string'?node(key):key,...extra});
 const example=i=>{const b=new Element('button');b.dataset.example=String(i);return click(b)};
 const open=async()=>{node('open').fire('click');await tick()};
 const address=url=>{node('address').value=url;node('address').fire('input')};
 const submit=url=>{address(url);return node('bar').fire('submit')};
 const poll=async()=>{assert.equal(timers.size,1);[...timers][0]();await tick()};
 return {state,document,window,node,browser,env,calls,open,click,example,submit,address,poll,sent,timers};
}
const snapshot=(version=0,custom={})=>({
 version,page:null,busy:false,canBack:false,canForward:false,stopped:false,
 events:[],eligible:[],remaining:0,controller:null,...custom
});
const demo={
 title:'</h1><script>bad()</script>',url:'https://example.org/',
 text:'<img src="x" onerror=bad()>&</p>',html:'<script>bad()</script>',token:'never',
 truncated:true,links:[{title:'Next',url:'https://example.org/next'},{title:'Other',url:'https://example.com/'}]
};
const loaded=(v,custom={})=>snapshot(v,{page:demo,eligible:[0],events:[{version:v,actor:'You',label:'Read page'}],...custom});
async function offline(){
 for(const settings of [{browse:false},{phone:true},{desktop:false},{}]){
  const p=panel(settings);
  if(!Object.keys(settings).length)p.env.room='';
  await p.open();
  assert.equal(p.calls.length,0);
  assert.ok(p.node('viewport').innerHTML.includes('Try a sample'));
  await p.click('sample');assert.equal(p.browser.status().mode,'sample');
  assert.match(p.node('viewport').innerHTML,/greenhouse/);
  await p.example(1);await p.example(2);await p.click('back');
  assert.match(p.node('viewport').innerHTML,/gap in the record/);
  await p.click('forward');assert.match(p.node('viewport').innerHTML,/Checking the connection/);
  assert.equal(p.browser.page(),null);
  await p.click('dock');assert.ok(p.document.body.classList.contains('mb-side'));
  await p.click('reader');await p.click('close');
  assert.equal(p.browser.status().visible,false);
  assert.equal(p.calls.length,0);
  assert.equal(p.document.body.classList.contains('mb-side'),false);
 }
}
async function reader(){
 const p=panel(),{node,browser,env,calls}=p;
 await p.open();
 assert.equal(calls.length,1);
 assert.equal(calls[0].data.action,'status');
 for(const bad of ['javascript:alert(1)','http://example.org','https://example.org:8000',
   'https://x:y@example.org','127.0.0.1','[::1]','host.local','//x.org','https://x.org\\@evil.org']){
  await p.submit(bad);
  assert.equal(node('external').hidden,true,bad);
  assert.equal(node('submit').disabled,true,bad);
 }
 assert.equal(calls.length,1);
 env.respond=()=>loaded(1);
 await p.submit('example.org');
 assert.equal(calls.at(-1).data.url,'https://example.org/');
 const frame=node('viewport').children[0];
 assert.equal(frame.tagName,'iframe');
 assert.equal(frame.attributes.sandbox,'');
 assert.equal(frame.attributes.referrerpolicy,'no-referrer');
 assert.match(frame.srcdoc,/default-src 'none'/);
 assert.doesNotMatch(frame.srcdoc,/<script|<img|<a |<form/);
 assert.match(frame.srcdoc,/&lt;script&gt;/);assert.match(frame.srcdoc,/shortened/);
 const style=frame.srcdoc.match(/<style>(.*?)<\/style>/)[1];
 const hash='sha256-'+createHash('sha256').update(style).digest('base64');
 assert.ok(frame.srcdoc.includes(hash));
 assert.ok(fs.readFileSync('workspace_app.py','utf8').includes(hash),'CSP must allow only the exact stylesheet');
 await p.click('dock');await p.poll();
 assert.equal(node('viewport').children[0],frame,'repainting or docking must not reset page');
 await p.click('attach');await p.click('ask');
 assert.equal(p.sent[0].text,demo.text);assert.equal(p.sent[1],'ask');
 assert.ok(!('html' in p.sent[0])&&!('token' in p.sent[0]));
 p.sent[0].links[0].title='changed';
 assert.equal(browser.page().links[0].title,'Next');
 await p.click('activity');assert.match(node('drawer').children[0].textContent,/You · Read page/);
 await p.click('links');
 env.respond=()=>loaded(2,{canBack:true,page:{...demo,url:demo.links[0].url,text:'next'}});
 await p.click(node('drawer').children[0]);
 assert.equal(calls.at(-1).data.index,0);
 assert.ok(!('actor' in calls.at(-1).data)&&!('token' in calls.at(-1).data));
 assert.equal(node('address').value,demo.links[0].url);
 env.respond=()=>loaded(3,{canForward:true});
 await p.click('back');assert.equal(calls.at(-1).data.action,'back');
 env.respond=({action})=>{if(action==='status')return loaded(5);throw Error('Network unavailable')};
 await p.submit('example.com');
 assert.equal(browser.status().version,5);
 assert.match(node('error').textContent,/Network unavailable/);
 assert.equal(node('address').value,demo.url);
 await p.click('close');assert.equal(calls.at(-1).data.action,'close');
 assert.equal(browser.page(),null);assert.equal(p.timers.size,0);
}
async function approval(){
 {
  const isolated=panel(),r=isolated.browser;
  isolated.env.respond=()=>loaded(1,{snapshot:'current'});
  await isolated.open();
  const scope={epoch:'1',goal:'Docs',snapshot:r.status().snapshot,via:'beta'};
  await assert.rejects(r.claim('alpha',1,{...scope,snapshot:'stale'}),/Page changed/);
  isolated.env.respond=()=>loaded(2,{snapshot:'current',controller:'alpha',remaining:59,token:'single'});
  await r.claim('alpha',1,scope);
  const sent=isolated.calls.at(-1).data;
  assert.equal(sent.isolated_client,'codex');
  assert.equal(sent.goal,'Docs');
  assert.equal(sent.snapshot,'current');
  assert.equal(sent.via,'beta');
  assert.equal(sent.member,'alpha');
  isolated.env.respond=()=>({index:0,version:2,actor:'alpha',via:'beta',run:isolated.env.room,isolated_client:'codex'});
  await r.choose('alpha','Docs',false,'1',[],true,'beta');
  assert.equal(isolated.calls.at(-1).data.via,'beta');
  assert.equal(isolated.calls.at(-1).data.isolated_client,'codex');
  assert.equal(isolated.calls.at(-1).data.token,'single');
 }
 const p=panel(),{node,browser,env,calls}=p;
 env.respond=()=>loaded(1);
 await p.open();
 await assert.rejects(browser.claim('alpha',0),/Review/);
 const granted=(v,controller,token)=>loaded(v,{controller,remaining:59,token});
 env.respond=()=>granted(2,'alpha','secret-grant');
 const first=await browser.claim('alpha',1);
 assert.doesNotMatch(JSON.stringify([first,browser.page()]),/secret-grant/);
 assert.match(node('note').textContent,/Assistant A/);
 assert.equal(node('count').textContent,'59s');
 node('proposal').append('Review a link');
 env.respond=()=>granted(2,'alpha');
 await p.poll();
 assert.equal(node('proposal').children.length,1);
 env.respond=()=>granted(3,'beta','second-grant');
 await browser.delegate('alpha','beta');
 assert.equal(calls.at(-1).data.child,'beta');
 assert.ok(!('token' in calls.at(-1).data)&&!('actor' in calls.at(-1).data));
 assert.equal(node('proposal').children.length,0);
 await assert.rejects(browser.follow('alpha',0),/Approval changed/);
 await assert.rejects(browser.follow('beta',1),/approved link/);
 env.respond=()=>({index:0,version:3,run:env.room,actor:'beta'});
 const suggestion=await browser.choose('beta','Choose a page',false,'1');
 assert.equal(calls.at(-1).path,'browser-choice');
 assert.equal(calls.at(-1).data.token,'second-grant');
 assert.equal(calls.at(-1).data.goal,'Choose a page');
 env.respond=()=>loaded(4);
 const followed=browser.follow('beta',suggestion.index);
 await assert.rejects(browser.follow('beta',0),/Approval changed/);
 await followed;
 assert.equal(calls.at(-1).data.actor,'beta');
 assert.equal(calls.at(-1).data.token,'second-grant');
 assert.equal(browser.status().controller,null);
 env.respond=()=>granted(5,'alpha','third-grant');
 await browser.claim('alpha',4);
 let finish;
 env.respond=()=>new Promise(resolve=>{finish=resolve});
 const pending=browser.choose('alpha','Goal',false,'1');
 env.respond=()=>loaded(6);
 await browser.release();
 assert.equal(calls.at(-1).data.version,5);
 finish({index:0});
 await assert.rejects(pending,/Approval changed/);
 env.respond=()=>loaded(7,{stopped:true,delivery_uncertain:true});
 await p.click('stop');assert.equal(node('stop').textContent,'Resume');
 assert.match(node('note').textContent,/delivery uncertain/i);
 env.respond=()=>loaded(8);
 await p.click('stop');assert.equal(calls.at(-1).data.action,'reset');
}
async function late(){
 const p=panel(),{env,browser,calls}=p;
 await p.open();
 let finish;
 env.respond=()=>new Promise(resolve=>{finish=resolve});
 const stopped=p.submit('example.org');
 env.respond=()=>snapshot(1,{stopped:true});
 await p.click('stop');
 finish(loaded(10));await stopped;
 assert.equal(browser.status().stopped,true);
 assert.equal(p.node('error').hidden,true,'an intentional stop is not an error');
 env.respond=()=>snapshot(2);
 await p.click('stop');
 env.respond=()=>new Promise(resolve=>{finish=resolve});
 const pending=p.submit('example.org');
 assert.equal(browser.status().busy,true);
 const signal=calls.at(-1).signal;
 env.respond=()=>snapshot(2,{stopped:true});
 env.room='room-b';
 assert.equal(browser.page(),null);
 browser.sync();
 assert.equal(calls.at(-1).data.run,'room-a');
 assert.equal(calls.at(-1).data.action,'stop');assert.ok(signal.aborted);
 env.respond=()=>snapshot();
 await p.open();
 finish(loaded(99));await pending;
 assert.equal(browser.status().run,'room-b');assert.equal(browser.page(),null);
 assert.equal(p.node('error').hidden,true);
}
async function preview(){
 const p=panel({browse:false}),{node,window,browser}=p;
 let opened=0,closed=0,endPreview;
 window.MeritScreenView={
  supported:()=>true,
  open:(host,event,end)=>{
   assert.equal(event.type,'click');
   endPreview=end;
   opened++;
   host.replaceChildren('local disclosure');
   return {close:()=>{closed++}};
  }
 };
 await p.open();
 assert.equal(node('screen').hidden,false);
 assert.equal(opened,0);
 await p.click('screen');
 assert.equal(browser.status().mode,'screen');
 assert.equal(browser.page(),null);
 assert.equal(node('end-screen').hidden,false);
 assert.equal(node('attach').hidden,true);
 assert.equal(node('ask').hidden,true);
 assert.equal(node('address').disabled,true);
 await p.click('dock');browser.sync();
 assert.equal(node('viewport').children[0],'local disclosure');
 assert.equal(closed,0);
 await p.click('end-screen');
 assert.equal(browser.status().mode,'reader');
 assert.equal(node('end-screen').hidden,true);
 assert.equal(closed,1);
 await p.click('screen');endPreview('Preview ended.');
 assert.equal(node('error').textContent,'Preview ended.');
 assert.equal(browser.status().mode,'reader');
 await p.click('screen');await p.click('reader');
 assert.equal(closed,3);
 await p.click('screen');p.env.room='room-b';browser.sync();
 assert.equal(browser.status().visible,false);
 assert.equal(closed,4);
 assert.equal(p.calls.length,0,'local preview must work without the Reader service');
}
async function live(){
 const p=panel({live_origins:['https://example.org']}),{node,window,browser}=p;
 let opened=0,closed=0,reloaded=0;
 window.MeritLiveSurface={
  supported:()=>true,url:input=>['https://example.org','https://example.org/'].includes(input)?'https://example.org/':null,
  open:(host,href,event)=>{
   assert.equal(event.type,'click');
   opened++;host.replaceChildren('live-page');
   return {close(){closed++},reload(e){assert.equal(e.type,'click');reloaded++}};
  }
 };
 assert.equal(window.MeritLiveSurface.url('https://example.org.invalid/'),null);
 await p.open();p.address('example.org');browser.sync();assert.equal(opened,0);
 await p.click('live');assert.equal(opened,1);assert.equal(browser.page(),null);
 assert.equal(node('address').attributes['aria-label'],'Initial live address');
 await p.click('dock');await p.click('dock');browser.sync();
 assert.equal(node('viewport').children[0],'live-page');assert.equal(closed,0);
 await p.click('reload');assert.equal(reloaded,1);
 p.state.epoch='2';browser.sync();assert.equal(closed,1);
 assert.equal(browser.status().visible,false);
}
(async()=>{
 await offline();await reader();await approval();await late();await live();await preview();
 console.log('Browser panel: offline sample, Reader isolation, controls, stale replies, Live docking and local preview passed.');
})().catch(err=>{console.error(err);process.exitCode=1});
