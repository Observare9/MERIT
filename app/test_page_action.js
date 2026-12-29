'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('web/page_action.js','utf8');
function fixture(){
 const spot={items:[],replaceChildren(...a){this.items=a},contains(a){return this.items.includes(a)}};
 const el=()=>({items:[],append(node){this.items.push(node)},setAttribute(){},isConnected:true,querySelector:()=>({isConnected:true})});
 const fields={'mb-proposal':spot,'nav-native':el(),'nav-recipient':el(),'nav-person':{value:'A'},fields:el()};
 const page={url:'https://example.org/',title:'</textarea>',text:'body</textarea>',links:[{url:'https://example.org/doc',title:'<b>Docs</b>'}]};
 const view={version:1,run:'r',mode:'reader',visible:true,remaining:60,controller:null,eligible:[0]};
 const people=[{id:'A',name:'Alpha',access:'plan',provider:'claude'},{id:'B',name:'Beta',access:'agent',provider:'agy'},
  {id:'C',name:'Paid',access:'api',provider:'gemini'}];
 const calls=[];
 const status=()=>({...view});
 const grant=async member=>{view.controller=member;view.version++;calls.push(member);return status()};
 const reader={page:()=>page,status,claim:grant,delegate:(_,child)=>grant(child),
  async choose(actor,goal,native,epoch){calls.push({actor,goal,native,epoch});return {actor,index:0,version:view.version,run:'r'}},
  async follow(actor,index){calls.push(['follow',actor,index])},async release(){calls.push('release')}};
 const ctx={window:{MeritBrowse:reader},rid:()=>view.run,state:{epoch:'epoch',instance:'instance'},
  roomProviders:()=>people,document:{createElement:el},$:id=>fields[id],attached:[],destination:{value:'team'},
  dialog:{open:true,close(){this.open=false}},esc:s=>s.replaceAll('<','&lt;'),
  modal(title,html,action,callback){ctx.html=html;ctx.send=callback},
  notify:msg=>calls.push('notice'),setInterval(fn){ctx.tick=fn},clearInterval(){},
  api:async(path,data)=>{calls.push([path,data]);return {id:1,title:'Page'}},attach:(...a)=>calls.push(a)};
 vm.runInNewContext(source,ctx);
 return {api:ctx.window.MeritPage,spot,view,ctx,reader,calls,page,people};
}
const turn=()=>new Promise(resolve=>setImmediate(resolve));
const form={member:'A',goal:'Docs'};
(async()=>{
 for(const parent of ['chatgpt','claude','agy','ollama'])for(const swapped of [true,false]){
  const h=fixture();
  h.people[0].provider=parent;
  h.people[0].access=parent==='agy'?'agent':parent==='ollama'?'local':'plan';
  h.people[1].provider='chatgpt';
  h.people[1].access='plan';
  h.view.snapshot='reviewed';
  h.ctx.state.isolated_text=parent==='chatgpt'?{A:'codex',B:'codex'}:{B:'codex'};
  const original=h.reader.claim;
  h.reader.claim=(id,version,scope)=>{
   assert.equal(scope.via,'A');assert.equal(id,'B');
   return original(id);
  };
  h.reader.choose=async(actor,goal,native,epoch,reviewers,isolated,via)=>{
   assert.equal(actor,'B');assert.equal(via,'A');assert.equal(isolated,true);
   assert.equal(native,false);
   return {run:'r',version:2,index:0,actor,via:swapped?'C':via,isolated_client:'codex'};
  };
  h.api.navigate();
  h.ctx.send({...form,child:'B',isolate:'on'});await turn();
  if(swapped){
   assert.deepEqual(h.calls,['B','release','notice']);assert.equal(h.spot.items.length,0);
  }else{
   assert.deepEqual(h.calls,['B']);await h.spot.items[2].onclick();
   assert.deepEqual(h.calls.at(-1),['follow','B',0]);
  }
 }
 for(const confirm of [true,false]){
  const s=fixture();
  s.people[0].provider='chatgpt';
  s.view.snapshot='reviewed-snapshot';
  s.ctx.state.isolated_text={A:'codex'};
  const fields={'nav-isolate':{checked:false},'nav-isolate-row':{},'nav-child':{value:'',options:[{value:''},{value:'B'}]},
    'nav-check-1':{checked:true},'nav-person':{value:'A',options:[{value:'A'},{value:'B'}]}};
  const lookup=s.ctx.$;
  s.ctx.$=id=>fields[id]||lookup(id);
  const original=s.reader.claim;
  s.reader.claim=(actor,v,scope)=>{
   assert.equal(actor,'A');assert.equal(v,1);
   assert.equal(scope.goal,'Docs');assert.equal(scope.snapshot,s.view.snapshot);
   assert.equal(scope.epoch,'epoch');
   return original(actor);
  };
  s.reader.choose=async(actor,goal,native,epoch,reviewers,isolated)=>{
   assert.equal(isolated,true);assert.equal(native,false);assert.equal(reviewers.length,0);
   return {actor,index:0,version:2,run:'r',...(confirm?{isolated_client:'codex'}:{})};
  };
  s.api.navigate();
  assert.match(s.ctx.html,/Isolate this suggestion/);
  fields['nav-isolate'].checked=true;
  fields['nav-isolate'].onchange();
  assert.equal(fields['nav-child'].options[1].disabled,true);
  assert.equal(fields['nav-check-1'].checked,false);
  assert.equal(fields['nav-person'].options[1].disabled,true);
  assert.throws(()=>s.ctx.send({...form,isolate:'on',child:'B'}),/Isolation/);
  assert.throws(()=>s.ctx.send({...form,isolate:'on',check1:'on'}),/Isolation/);
  s.ctx.send({...form,isolate:'on'});await turn();
  if(confirm){
   assert.match(s.spot.items[0].textContent,/isolated/);
   assert.deepEqual(s.calls,['A']);
   await s.spot.items[2].onclick();
   assert.deepEqual(s.calls.at(-1),['follow','A',0]);
  }else{
   assert.equal(s.spot.items.length,0);
   assert.deepEqual(s.calls,['A','release','notice']);
  }
 }
 const f=fixture();
 f.api.navigate();
 assert.doesNotMatch(f.ctx.html,/Paid|example.org|<b>Docs/);
 assert.throws(()=>f.ctx.send({...form,child:'B'}),/native/);
 f.ctx.send({...form,child:'B',consent:'on'});await turn();
 assert.deepEqual(f.calls,['A','B',{actor:'B',goal:'Docs',native:true,epoch:'epoch'}]);
 assert.equal(f.spot.items[1].textContent,f.page.links[0].url);
 const button=f.spot.items[2];
 await button.onclick();await button.onclick();
 assert.deepEqual(f.calls.slice(3),[['follow','B',0]]);
 for(const change of ['version','stopped','epoch','actor','page','room','removed','elapsed']){
  const t=fixture();
  t.api.navigate();t.ctx.send(form);await turn();
  const open=t.spot.items[2];
  if(change==='version')t.view.version++;
  if(change==='stopped')t.view.stopped=true;
  if(change==='epoch')t.ctx.state.epoch='new';
  if(change==='actor')t.view.controller='B';
  if(change==='page')t.page.links[0].url+='2';
  if(change==='room')t.view.run='new';
  if(change==='removed')t.people.shift();
  if(change==='elapsed')t.view.remaining=0;
  await open.onclick();assert.equal(t.calls.at(-1),'notice',change);
 }
 for(const patch of [{version:1},{actor:'B'},{index:'0'},{index:1},{run:'other'}]){
  const t=fixture();
  t.reader.choose=async()=>({actor:'A',index:0,version:2,run:'r',...patch});
  t.api.navigate();t.ctx.send(form);await turn();
  assert.equal(t.spot.items.length,0);assert.deepEqual(t.calls,['A','release','notice']);
 }
 for(const status of ['selected','timeout','invalid','unavailable','abstained']){
  const m=fixture();
  m.view.eligible.push(1);
  m.page.links.push({url:'https://example.org/other',title:'Other'});
  m.reader.choose=async(actor,goal,consent,epoch,reviewers)=>{
   assert.equal(consent,true);
   assert.equal(reviewers.join(','),'B');
   const review={actor:'B',status};
   if(status==='selected')review.index=1;
   return {run:'r',actor:'A',version:2,index:0,reviews:[review]};
  };
  m.api.navigate();
  assert.throws(()=>m.ctx.send({...form,check1:'on'}),/native/);
  m.ctx.send({...form,check1:'on',consent:'on'});
  await turn();
  const [count,url,details,button]=m.spot.items;
  assert.match(count.textContent,/1\/2 chose/);
  assert.equal(url.textContent,m.page.links[0].url);
  assert.equal(details.open,status==='selected');
  if(details.open){
   assert.match(details.items[1].textContent,/example.org\/other/);
   assert.equal(button.textContent,'Open despite split');
  }
  await button.onclick();
  assert.deepEqual(m.calls.at(-1),['follow','A',0]);
 }
 const t=fixture();
 t.api.attach(t.page);
 assert.doesNotMatch(t.ctx.html,/body<\/textarea>/);
 await t.ctx.send({title:'Page',body:'approved text'});
 assert.equal(t.calls[0][0],'document');
 assert.match(t.calls[0][1].body,/Untrusted web excerpt.*\napproved text/);
 assert.deepEqual(t.calls[1],[1,'Page']);
 const r=fixture();r.api.attach(r.page);r.view.version++;
 await assert.rejects(r.ctx.send({title:'Page',body:'private'}),/changed/);
 assert.equal(r.calls.length,0);
 console.log('Reader handoff, approval, stale replies, identity and reviewed attachments passed.');
})().catch(e=>{console.error(e);process.exitCode=1});
