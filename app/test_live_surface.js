'use strict';
// Offline UI contract. No page requests, DOM inspection or provider accounts.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('web/live_surface.js','utf8');
const requests=[],handlers=new Set();
class TestEvent{
 constructor(type='click',isTrusted=true){Object.assign(this,{type,isTrusted})}
}
class Frame{
 constructor(){this.attributes=new Map();this.parentNode=null}
 setAttribute(k,v){this.attributes.set(k,v)}
 set src(value){
  // Isolation must be configured before the first navigation, even on reload.
  assert.equal(this.credentialless,true);
  assert.equal(this.attributes.get('sandbox'),'allow-scripts');
  assert.equal(this.attributes.get('referrerpolicy'),'no-referrer');
  for(const capability of ['geolocation','microphone','camera','clipboard-read','payment','display-capture'])
   assert.ok(this.attributes.get('allow').includes(capability+" 'none'"));
  requests.push(value);
 }
 remove(){if(this.parentNode)this.parentNode.childNodes=[];this.parentNode=null}
}
const document={createElement(tag){assert.equal(tag,'iframe');return new Frame()}};
const host=()=>({
 ownerDocument:document,isConnected:true,childNodes:[],
 replaceChildren(el){this.childNodes=[el];el.parentNode=this},
 moveBefore(el,destination){assert.equal(destination,null);el.remove();this.replaceChildren(el)}
});
const window={isSecureContext:true,
 addEventListener(type,handler){assert.equal(type,'pagehide');handlers.add(handler)},
 removeEventListener(type,handler){assert.equal(type,'pagehide');handlers.delete(handler)}};
const state={desktop:true,phone:false,live_surface:true,live_origins:['https://example.org','https://docs.python.org']};
const navigator={userActivation:{isActive:true}},location={origin:'https://merit.example.org'};
vm.runInNewContext(source,{document,window,state,location,navigator,Event:TestEvent,HTMLIFrameElement:Frame,URL});
const api=window.MeritLiveSurface;
const panel=host(),click=new TestEvent(),url='https://example.org/';
assert.equal(api.supported(),false);
assert.throws(()=>api.open(panel,url,click),/unavailable/);
Frame.prototype.credentialless=false;
assert.equal(api.supported(),true);
for(const [field,value] of [['desktop',false],['phone',true],['live_surface',false],['live_origins',[]]]){
 const old=state[field];state[field]=value;
 assert.equal(api.supported(),false);
 assert.throws(()=>api.open(panel,url,click),/unavailable/);
 state[field]=old;
}
window.isSecureContext=false;
assert.equal(api.supported(),false);
window.isSecureContext=true;
assert.equal(api.url('HTTPS://EXAMPLE.ORG:443'),url);
assert.equal(api.url('https://docs.python.org/3/library/#modules'),'https://docs.python.org/3/library/#modules');
for(const input of [null,undefined,{},'http://example.org','ftp://example.org','//example.org',
 'https://example.org.invalid','https://sub.example.org/','https://example.org:8443',
 'https://user:pass@example.org','https://@example.org','https://example.org@localhost/',
 'https://example.org?token=sample','https://example.org/#access_token=sample',
 'https://example.org\\@other.org','https://example.org\n','https://ex%61mple.org',
 'https://[::1]','https://127.1/','https://2130706433','https://router/',
 'blob:https://example.org/photo','file:///test','about:blank','data:text/plain,hi',
 url+'a'.repeat(2049)]){
 assert.equal(api.url(input),null);
 assert.throws(()=>api.open(panel,input,click),/Reader/);
}
for(const origin of [location.origin,'https://localhost','https://a.localhost','https://host.internal',
 'https://host.local','https://192.168.0.1','https://127.0.0.1','https://169.254.169.254']){
 state.live_origins.push(origin);
 assert.equal(api.url(origin+'/'),null);
 state.live_origins.pop();
}
for(const e of [undefined,{type:'click',isTrusted:true},new TestEvent('message'),new TestEvent('click',false)])
 assert.throws(()=>api.open(panel,url,e),/yourself/);
navigator.userActivation.isActive=false;
assert.throws(()=>api.open(panel,url,click),/yourself/);
navigator.userActivation.isActive=true;
assert.throws(()=>api.open({...panel,isConnected:false},url,new TestEvent()),/Reopen/);
assert.equal(requests.length,0);
const first=api.open(panel,url,click);
assert.equal(first.frame.parentNode,panel);
assert.equal(handlers.size,1);
assert.deepEqual(requests,[url]);
assert.throws(()=>first.reload(),/yourself/);
assert.throws(()=>first.reload(click),/yourself/);
assert.throws(()=>api.open(host(),url,click),/yourself/);
state.live_origins.shift();
assert.throws(()=>first.reload(new TestEvent()),/Reader/);
state.live_origins.unshift('https://example.org');
const side=host();
assert.throws(()=>first.move({...side,moveBefore:null}),/select Live/);
first.move(side);
assert.equal(first.frame.parentNode,side);
assert.equal(panel.childNodes.length,0);
assert.deepEqual(requests,[url]);
first.reload(new TestEvent());
assert.deepEqual(requests,[url,url]);
const next=api.open(side,'https://docs.python.org/3/',new TestEvent());
assert.equal(first.frame.parentNode,null);
assert.equal(handlers.size,1);
assert.throws(()=>first.reload(click),/closed/);
assert.equal(next.frame.parentNode,side);
for(const close of [...handlers])close();
assert.equal(handlers.size,0);
assert.equal(next.frame.parentNode,null);
assert.throws(()=>next.reload(click),/closed/);
next.close();
assert.deepEqual(requests,[url,url,'https://docs.python.org/3/']);
console.log('Live surface passed. Desktop capability, trusted click, isolated frame policy, explicit reload, moves and cleanup.');
