'use strict';
// Synthetic display objects only. Never launch a native chooser, access
// a display, capture a frame, or create an audio device in these checks.
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const code=fs.readFileSync('web/screen_view.js','utf8');
class TestEvent{
 constructor(type,extra){Object.assign(this,{type,isTrusted:true},extra)}
}
class NodeDouble{
 constructor(tag='div'){
  this.handlers=new Map();this.children=[];this.attributes={};this.tag=tag;
 }
 addEventListener(name,fn){this.handlers.set(name,fn)}
 removeEventListener(name,fn){if(this.handlers.get(name)===fn)this.handlers.delete(name)}
 fire(type,fields={}){return this.handlers.get(type)?.(new TestEvent(type,{currentTarget:this,...fields}))}
 setAttribute(k,v){this.attributes[k]=v}
 append(...children){
  for(const child of children){
   child.parent=this;
   child.isConnected=this.isConnected;
   this.children.push(child);
  }
 }
 replaceChildren(...children){
  for(const child of [...this.children])child.remove();
  this.append(...children);
 }
 remove(){
  if(this.parent)this.parent.children=this.parent.children.filter(n=>n!==this);
  this.parent=null;
  this.isConnected=false;
 }
}
function media(...kinds){
 const tracks=kinds.map(kind=>{
  const track=Object.assign(new NodeDouble(),{kind,readyState:'live',stops:0});
  track.stop=()=>{track.stops++;track.readyState='ended'};
  return track;
 });
 return Object.assign(new NodeDouble(),{getTracks:()=>tracks,tracks});
}
function build(){
 let clock=0;
 const state={desktop:true,phone:false};
 const requests=[],timers=new Map(),events=[];
 const window=Object.assign(new NodeDouble(),{isSecureContext:true});
 window.top=window;
 const document=Object.assign(new NodeDouble(),{hidden:false,createElement:tag=>{
  assert.ok(['button','div','span','strong','video'].includes(tag));
  const el=new NodeDouble(tag);
  if(tag==='video')el.play=async()=>{if(env.playError)throw Error('failed')};
  return el;
 }});
 const host=Object.assign(new NodeDouble(),{ownerDocument:document,isConnected:true});
 const navigator={userActivation:{isActive:true},mediaDevices:{
  getDisplayMedia:opts=>new Promise((resolve,reject)=>requests.push({opts,resolve,reject}))
 }};
 const env={window,document,state,navigator,Event:TestEvent,Date:{now:()=>clock},
  setTimeout:(cb,ms)=>{timers.set(cb,ms);return cb},clearTimeout:cb=>timers.delete(cb)};
 vm.runInNewContext(code,env);
 const preview=window.MeritScreenView;
 const open=(event=new TestEvent('click'))=>preview.open(host,event,message=>events.push(message));
 const start=()=>host.children[0].children.at(-1);
 return {env,preview,host,open,start,requests,events,timers,state,window,navigator,document,setTime:t=>clock=t};
}
async function run(){
 const p=build();
 assert.ok(p.preview.supported(),'works even when Reader service is missing');
 p.state.phone=true;assert.ok(!p.preview.supported());p.state.phone=false;
 p.state.desktop=false;assert.ok(!p.preview.supported());p.state.desktop=true;
 p.window.top={};assert.ok(!p.preview.supported());p.window.top=p.window;
 p.window.isSecureContext=false;assert.ok(!p.preview.supported());p.window.isSecureContext=true;
 assert.throws(()=>p.open(new TestEvent('click',{isTrusted:false})));
 assert.throws(()=>p.open(new TestEvent('keydown')));
 const first=p.open();
 assert.equal(p.requests.length,0);
 assert.match(p.host.children[0].children[1].textContent,/No sound, recording, remote control or sharing/);
 const button=p.start();
 await button.fire('click',{isTrusted:false});
 p.navigator.userActivation.isActive=false;
 await button.fire('click');p.navigator.userActivation.isActive=true;
 assert.equal(p.requests.length,0);
 const pending=button.fire('click');
 await button.fire('click');
 assert.equal(p.requests.length,1);
 const {opts,resolve}=p.requests[0];
 assert.equal(opts.video,true);
 assert.equal(opts.audio,false);
 assert.equal(opts.systemAudio,'exclude');
 assert.equal(opts.surfaceSwitching,'exclude');
 assert.equal(opts.selfBrowserSurface,'exclude');
 assert.equal([...p.timers.values()][0],300000);
 first.close();
 assert.equal(p.timers.size,0);
 p.open();
 const late=media('video');
 resolve(late);await pending;
 assert.equal(late.tracks[0].stops,1);
 assert.equal(p.start().tag,'button','late result cannot replace a new disclosure');
 assert.equal(p.events.length,0);
 for(const cause of ['stop','ended','inactive','timeout','hidden','pagehide','error','play']){
  const u=build(),display=media('video'),view=u.open();
  u.env.playError=cause==='play';
  const awaiting=u.start().fire('click');
  u.requests[0].resolve(display);
  await awaiting;
  const video=u.host.children[0];
  if(cause!=='play'){
   assert.equal(video.tag,'video');
   assert.equal(video.srcObject,display);
   assert.equal(video.muted,true);
   assert.equal(video.disablePictureInPicture,true);
   assert.equal(video.disableRemotePlayback,true);
   assert.equal(video.controls,false);
   if(cause==='stop')view.close();
   if(cause==='ended')display.tracks[0].fire('ended');
   if(cause==='inactive')display.fire('inactive');
   if(cause==='timeout')[...u.timers.keys()][0]();
   if(cause==='hidden'){u.document.hidden=true;u.document.fire('visibilitychange')}
   if(cause==='pagehide')u.window.fire('pagehide');
   if(cause==='error')video.fire('error');
   assert.equal(video.srcObject,null);
  }
  view.close();
  assert.equal(display.tracks[0].stops,1,cause);
  assert.equal(u.events.length,cause==='stop'?0:1);
  assert.equal(u.host.children.length,0);
  assert.equal(u.timers.size,0);
  assert.equal(u.window.handlers.size+u.document.handlers.size+display.handlers.size+display.tracks[0].handlers.size,0);
 }
 for(const reject of ['extra audio','timeout pending','hidden pending','detached','denied','ended']){
  const u=build(),display=reject==='extra audio'?media('video','audio'):media('video');
  u.open();const awaiting=u.start().fire('click');
  if(reject==='timeout pending')u.setTime(300001);
  if(reject==='hidden pending'){u.document.hidden=true;u.document.fire('visibilitychange')}
  if(reject==='detached')u.host.isConnected=false;
  if(reject==='ended')display.tracks[0].readyState='ended';
  if(reject==='denied')u.requests[0].reject({name:'NotAllowedError',message:'private window name'});
  else u.requests[0].resolve(display);
  await awaiting;
  if(reject!=='denied')for(const track of display.tracks)assert.equal(track.stops,1,reject);
  assert.equal(u.host.children.length,0);
  assert.equal(u.events.length,1);
  assert.doesNotMatch(u.events[0],/private window/);
 }
 console.log('Screen preview: disclosure, activation, video-only isolation, late results, timeout and teardown passed.');
}
run().catch(err=>{console.error(err);process.exitCode=1});
