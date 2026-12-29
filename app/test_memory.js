'use strict';
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const elements={},actions=[],copies=[],errors=[];
const $=key=>elements[key]??={isConnected:true,value:'',querySelectorAll:()=>[]};
const page={window:{},dialog:{open:true},$,guard:f=>f,esc:s=>String(s).replaceAll('<','&lt;'),
  current:{events:[{providerId:'a',reply_to:19},{providerId:'b',reply_to:20},{providerId:'a',reply_to:19}]},
  modal:(_,html)=>{
    assert.ok(html.includes('#19'));assert.ok(!html.includes('#20'));
    assert.equal(html.includes('value="project"'),!!page.current.room?.project);
    $('mm-turn').value='19';$('mm-side').value='reply';$('mm-range').value='chat';
  },
  fail:e=>errors.push(e.message),copyText:s=>copies.push(s)};
vm.runInNewContext(fs.readFileSync('web/memory.js','utf8'),page);
const {quoted,open}=page.window.MeritMemory;
const raw='🙂e\u0301\r\n<quote>\r\nlast', normalized=raw.replaceAll('\r\n','\n');
const first=normalized.indexOf('<'),end=normalized.indexOf('last');
assert.deepEqual({...quoted(raw,first,end)},{start:5,quote:'<quote>\r\n'});
assert.throws(()=>quoted(raw,1,3));
assert.throws(()=>quoted(raw,0,1));
assert.throws(()=>quoted(raw,first,first));
assert.throws(()=>quoted('x'.repeat(801),0,801));
assert.equal(quoted('🙂'.repeat(800),0,1600).quote.length,1600);
async function run(){
 let pins=[],revision='',stale=false;
 const scope={run:'room',provider:'a',cursor:21,epoch:'fresh'};
 page.api=async(path,d)=>{
   assert.equal(path,'participant-memory');
   assert.equal(d.run,'room');assert.equal(d.provider,'a');
   actions.push(d.operation);
   if(d.operation==='pin'){
     assert.equal(d.quote,'<quote>\r\n');
     assert.equal(d.start,5);assert.equal(d.source_digest,'hash');assert.equal(d.revision,'');
     pins.push({turn:19,side:'reply',quote:d.quote});revision='new';
   }
   return {...scope,body:raw,pins:[...pins],source_digest:'hash',revision,text:stale?'changed':pins.length?'approved':'',digest:'view'};
 };
 const participant={provider:'claude',id:'a',name:'A'};
 await open(participant,scope,()=>{});
 assert.equal($('mm-save').disabled,true);
 const input=$('mm-source');
 input.selectionStart=first;input.selectionEnd=end;
 await $('mm-add').onclick();
 assert.equal(copies.length,0);
 assert.match($('mm-list').innerHTML,/&lt;quote>/);
 assert.equal($('mm-copy').disabled,false);
 await $('mm-copy').onclick();
 assert.deepEqual(copies,['approved']);
 stale=true;await $('mm-copy').onclick();
 assert.match(errors.pop(),/changed/);assert.equal($('mm-copy').disabled,true);
 assert.deepEqual(actions,['list','pin','list','list']);
 stale=false;
 await open(participant,scope,()=>{});
 $('mm-cancel').focus=()=>{};
 const replace=()=> $('mm-list').onclick({target:{closest:s=>s.includes('replace')?{dataset:{replace:'0'}}:null}});
 input.selectionStart=end;input.selectionEnd=end+4;
 const count=actions.length;
 replace();
 assert.match($('mm-diff').textContent,/last/);
 assert.match($('mm-diff').textContent,/<quote>/);
 $('mm-cancel').onclick();
 assert.equal($('mm-apply').onclick,null);
 assert.equal(actions.length,count);
 replace();
 input.selectionStart=0;
 const original=page.api;
 page.api=async(p,d)=>{
   assert.equal(d.operation,'replace');assert.equal(d.index,0);
   assert.equal(d.revision,'new');assert.equal(d.quote,'last');
   return {...scope,pins:[],revision:'next',text:'',digest:''};
 };
 await $('mm-apply').onclick();
 assert.equal(errors.length,0);assert.equal($('mm-change').hidden,true);
 page.current.room={project:'project1'};
 page.state={runs:[{id:'earlier',title:'<source>'}]};
 const searches=[];
 let changed=false;
 page.api=async(path,d)=>{
   if(d.operation!=='recall')return original(path,d);
   assert.equal(d.run,scope.run);assert.equal(d.provider,scope.provider);
   assert.equal(d.revision,'new');assert.equal(d.query,'green');
   assert.equal(d.project,d.scope==='project'?'project1':undefined);
   searches.push(d.scope);
   return {...scope,scope:d.scope,revision:changed?'stale':'new',limited:true,unavailable:true,
     total:1,terms:1,matches:[{quote:'green <script>',turn:7,side:'reply',run:d.scope==='project'?'earlier':'room',
       matched:1,start:5,end:19,source_digest:'<digest>'}]};
 };
 await open(participant,scope,()=>{});
 const query=$('mm-query'),range=$('mm-range'),results=$('mm-results');
 query.focus=()=>{};
 query.value='...';
 await $('mm-search').onclick();
 assert.match($('mm-found').textContent,/distinct words/);
 assert.deepEqual(searches,[]);
 assert.equal($('mm-copy').disabled,false);
 query.value='green';
 let prevented=false;
 await query.onkeydown({key:'Enter',preventDefault:()=>{prevented=true}});
 assert.ok(prevented);
 assert.match(results.innerHTML,/This chat/);
 assert.match(results.innerHTML,/green &lt;script>/);
 assert.match(results.innerHTML,/&lt;digest>/);
 assert.match(results.innerHTML,/Characters 6.19/);
 assert.match($('mm-found').textContent,/unavailable/);
 assert.match($('mm-found').textContent,/64 chats/);
 range.value='project';range.onchange();
 assert.equal(results.innerHTML,'');
 await $('mm-search').onclick();
 assert.deepEqual(searches,['chat','project']);
 assert.match(results.innerHTML,/&lt;source>/);
 assert.equal($('mm-view').textContent,'approved');
 assert.equal($('mm-digest').textContent,'view');
 assert.deepEqual(copies,['approved']);
 $('mm-clear').onclick();
 assert.equal(results.innerHTML,'');assert.equal(query.value,'');
 query.value='green';changed=true;
 await $('mm-search').onclick();
 assert.match(errors.pop(),/changed/);
 assert.equal(results.innerHTML,'');
 assert.equal($('mm-copy').disabled,true);
 page.api=original;
 let release;
 const prior=page.api;
 page.api=async(...args)=>new Promise(r=>{release=()=>r(prior(...args))});
 const pending=open(participant,scope,()=>{});
 input.isConnected=false;
 $('mm-view').textContent='next dialog';
 release();await pending;
 assert.equal($('mm-view').textContent,'next dialog');
 assert.deepEqual(copies,['approved']);
 console.log('Participant memory passed. Unicode, ranked recall, scope, exact selection, stale and closed dialogs.');
}
run().catch(e=>{console.error(e);process.exitCode=1});
