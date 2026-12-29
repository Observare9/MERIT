'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const noop=()=>{},win={}, tick=()=>new Promise(r=>setImmediate(r));
const controls=['backup','drill','enable','status'].map(mh=>({
 dataset:{mh},setAttribute:noop,removeAttribute:noop,disabled:false
}));
const nodes={fields:{querySelectorAll:()=>controls},'mh-body':{isConnected:true},'mh-error':{}};
const data={
 metrics:{seconds:18,window:500,requests:1,counts:{saved:1,replayed:0,limited:0,uncertain:0,failed:0,rejected:0},
 queue:{count:1,p50:0,p95:0},dispatch:{count:1,p50:1567,p95:1567},reported:0,tokens:0},
 backup:{job:'idle',daily:false,latest:null,copies:0},limits:[false,false]
};
const calls=[];
const ctx={window:win,document:undefined,dialog:{open:true},$:id=>nodes[id],
 modal:noop,esc:String,setTimeout:noop,clearTimeout:noop,api:async(path,p)=>{
  assert.equal(path,'operations');calls.push(p.operation);return data;
 }};
vm.runInNewContext(fs.readFileSync('web/health.js','utf8'),ctx);
async function verify(){
 const h=win.MeritHealth;
 h.open();await tick();
 assert.deepEqual(calls,['status']);
 assert.ok(controls[1].disabled);
 assert.match(nodes['mh-body'].innerHTML,/1.57 s/);
 assert.match(nodes['mh-body'].innerHTML,/No complete token counts/);
 data.backup={job:'verified',latest:'v2',checked:'v1',copies:2,daily:true,events:12,pending:2};
 assert.doesNotMatch(h.describe(data),/Restore verified/);
 data.backup.checked='v2';
 controls[3].onclick();await tick();
 assert.match(nodes['mh-body'].innerHTML,/Restore verified for 12/);
 assert.equal(controls[2].dataset.mh,'disable');
 data.backup.job='failed';
 assert.doesNotMatch(h.describe(data),/Restore verified/);
 data.backup.age_seconds=108001;data.backup.paused=true;
 controls[3].onclick();await tick();
 assert.match(nodes['mh-body'].innerHTML,/Check failed.*over 30 hours old.*Daily copies paused/);
 data.backup.age_seconds=-1;
 controls[3].onclick();await tick();
 assert.match(nodes['mh-body'].innerHTML,/ahead of this clock/);
 data.backup.age_seconds=108000;
 controls[3].onclick();await tick();
 assert.doesNotMatch(nodes['mh-body'].innerHTML,/over 30 hours old/);
 data.backup.job='legacy';
 assert.match(h.describe(data),/could not all be verified/);
 data.backup.linked=2;data.backup.legacy=1;
 assert.match(h.describe(data),/Verified exchanges \(2\).*incomplete links \(1\).*Unconfirmed calls \(2\)/);
 data.backup.latest='v3';
 assert.doesNotMatch(h.describe(data),/checks passed/);
 // Late results cannot take over a new modal.
 const before=nodes['mh-body'].innerHTML;
 controls[3].onclick();nodes['mh-body'].isConnected=false;await tick();
 assert.equal(nodes['mh-body'].innerHTML,before);
 let submit,form;
 for(const key of ['ack','max','call','total','stop'])nodes['budget-'+key]={isConnected:true};
 ctx.state={budget:{enabled:false,revision:'old',used:29,left:0,ceiling:0,per_call:0}};
 ctx.modal=(title,html,action,fn)=>{form=html;submit=fn};
 ctx.guard=fn=>fn;ctx.notify=noop;
 ctx.dialog.close=()=>{ctx.dialog.open=false};
 const updates=[];
 ctx.api=async(path,p)=>{
   assert.equal(path,'budget');updates.push({...p});
   return {enabled:p.enable,revision:'new',used:29,left:58,ceiling:87,per_call:29};
 };
 h.editBudget();
 assert.match(form,/Direct paid APIs are off/);
 assert.match(form,/type="checkbox" required/);
 assert.doesNotMatch(form,/id="budget-stop"/);
 nodes['budget-max'].value='0.87';
 nodes['budget-call'].value='0.29';
 nodes['budget-ack'].checked=true;
 nodes['budget-call'].oninput();
 assert.equal(nodes['budget-ack'].checked,false);
 assert.match(nodes['budget-total'].textContent,/Up to 2 new attempts/);
 assert.equal(updates.length,0);
 nodes['budget-ack'].checked=true;
 await submit();
 assert.deepEqual(updates[0],{enable:true,revision:'old',ceiling:'0.87',per_call:'0.29',acknowledge:true});
 assert.equal(ctx.dialog.open,false);
 assert.throws(()=>h.checkBudget(1,'old'),/budget changed/);
 assert.equal(h.checkBudget(2,'new'),'new');
 assert.match(h.budgetNote({...ctx.state.budget,used:80,left:20,ceiling:100,per_call:10}),/80% reserved/);
 assert.match(h.budgetNote({...ctx.state.budget,left:28}),/No more paid attempts/);
 assert.throws(()=>h.checkBudget(3,'new'),/remaining API budget/);
 ctx.dialog.open=true;
 h.editBudget();
 assert.match(form,/\$0\.58 available/);
 assert.match(form,/id="budget-stop"/);
 assert.equal(nodes['budget-ack'].checked,false);
 await nodes['budget-stop'].onclick();
 assert.equal(updates[1].enable,false);
 assert.equal(updates[1].revision,'new');
 assert.equal(ctx.state.budget.enabled,false);
 console.log('Health and budget passed. Checked consent, fractional dollars, stop, stale dialogs, restores and missing usage.');
}
verify().catch(e=>{console.error(e);process.exitCode=1});
