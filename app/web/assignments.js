'use strict';
// Adapted from a Claude review contribution. Presentation only. Authority is server-side.
function patchStats(raw) {
 if(typeof raw!=='string'||raw.length>2000000||!/^From (?:[0-9a-f]{40}|[0-9a-f]{64}) /.test(raw))return null;
 const lines=raw.split('\n'),files=[];
 const at=i=>(lines[i]??'').replace(/\r$/,'');
 let i=0;
 while(i<lines.length&&!at(i).startsWith('diff --git '))i++;
 while(at(i).startsWith('diff --git ')){
  const path=/^diff --git a\/(\S+) b\/\1$/.exec(at(i++))?.[1];
  if(!path||path.length>150||files.length===4||
   !path.split('/').every(s=>/^[\w][\w.-]{0,75}$/.test(s)&&!s.endsWith('.'))||
   files.some(f=>f.path.toLowerCase()===path.toLowerCase()))return null;
  if(!/^index [0-9a-f]{4,64}\.\.[0-9a-f]{4,64} 100644$/.test(at(i++))||
     at(i++)!=='--- a/'+path||at(i++)!=='+++ b/'+path||!at(i).startsWith('@@ '))return null;
  let added=0,removed=0,oldEnd=1,newEnd=1,eof=false;
  while(at(i).startsWith('@@ ')){
   const h=/^@@ -(\d{1,9})(?:,(\d{1,9}))? \+(\d{1,9})(?:,(\d{1,9}))? @@(?: |$)/.exec(at(i++));
   if(!h||eof)return null;
   let a=Number(h[2]??1),b=Number(h[4]??1);
   const oldPos=Number(h[1])+(a?0:1),newPos=Number(h[3])+(b?0:1);
   if(oldPos<oldEnd||oldPos-oldEnd!==newPos-newEnd)return null;
   oldEnd=oldPos+a;newEnd=newPos+b;
   const before=added+removed;
   while(a||b){
    const c=lines[i++]?.[0];
    if(![' ','+','-'].includes(c)||(c!=='+'&&--a<0)||(c!=='-'&&--b<0))return null;
    if(c==='+')added++;
    if(c==='-')removed++;
    if(at(i)==='\\ No newline at end of file'){
     if((c!=='+'&&a)||(c!=='-'&&b))return null;
     eof=true;i++;
    }
   }
   if(added+removed===before)return null;
  }
  files.push({path,added,removed});
 }
 while(i<lines.length&&!at(i))i++;
 return files.length&&i===lines.length?files:null;
}

if(typeof module!=='undefined')module.exports=patchStats;
else (()=>{
 const el=k=>$('assign-'+k),panel=el('panel'),body=el('body'),status=t=>el('status').textContent=t;
 const make=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n};
 const button=(text,fn,main)=>{const b=make('button',text,main?'primary':'');b.type='button';b.onclick=fn;return b};
 function field(parent,label,value='',rows=0){
  const wrap=make('label',label),f=make(rows?'textarea':'input');
  if(rows)f.rows=rows;
  f.value=value;wrap.append(f);parent.append(wrap);return f;
 }
 const states={'plan-issued':'1 of 3 · Awaiting plan','review-plan':'2 of 3 · Check the plan','proposal-issued':'3 of 3 · Awaiting proposal',
  'needs-context':'Incomplete · more context requested',review:'Ready for review',rendering:'Checking the proposal',
  denied:'Blocked · check the assignment and start over',revoked:'Stopped · pending work cannot publish',expired:'Expired · start a new assignment'};
 let current=null,active=false,serial=0;
 function sync(){el('open').hidden=!(state?.desktop&&!state.phone&&!travel)}
 async function recent(){
  try{
   const result=await api('assignments',{op:'list'});
   const select=el('runs');
   select.replaceChildren(new Option('Recent assignments',''));
   for(const id of result.runs)select.add(new Option(id.slice(0,12),id));
   select.value=current?.reference||'';
  }catch{status('Could not load recent assignments.')}
 }
 function lock(value){
  active=value;
  for(const f of panel.querySelectorAll('button,select,input,textarea'))if(f!==el('stop'))f.disabled=value;
 }
 async function request(data){
  const stopping=data.op==='stop';
  if(active&&!stopping)return;
  const version=++serial;
  lock(true);
  status(stopping?'Stopping.':data.op==='send-plan'?'Waiting for Claude to return a plan.':
   data.op==='send-proposal'?'Waiting for Claude to return suggested edits.':'Checking locally.');
  if(data.op.startsWith('send-'))panel.scrollTop=0;
  try{
   const result=await api('assignments',data);
   if(version!==serial)return;
   render(result);
   if(data.op==='prepare')await recent();
  }catch(err){
   if(version!==serial)return;
   if(data.reference){
    try{
     const view=await api('assignments',{op:'status',reference:data.reference});
     if(version!==serial)return;
     render(view);
    }catch{body.replaceChildren()}
   }
   if(version===serial)status(err.message+' Check the status before trying again.');
  }finally{if(version===serial)lock(false)}
 }
 function setup(sample=false){
  if(active)return;
  current=null;
  el('runs').value='';el('stop').hidden=el('refresh').hidden=true;
  status('Start with a small, specific assignment');
  body.replaceChildren();
  const nonce=crypto.randomUUID().replaceAll('-','');
  const label=make('label','Delivery'),route=make('select'),note=make('p');
  route.add(new Option('Manual transfer','manual'));
  route.add(new Option('Claude Code / Sonnet 5.6 / supervised','claude-sonnet-5-6'));
  label.append(route);body.append(label,note);
  const worker=field(body,'Worker label',sample?'reviewer-A':'');
  route.onchange=()=>{
   const auto=route.value!=='manual';
   worker.parentElement.hidden=auto;
   note.textContent=auto?'Windows only. Enable Claude Code in Connections first. Review the brief before sending, then approve the plan for a second call. Uses subscription allowance. Keep extra usage off. Tools are disabled. This native client can access your account and managed settings. It is outside the isolation lab. Limit of 8,000 encoded characters.':
    'Copy and paste both replies yourself. The worker label is for your records. MERIT cannot verify pasted replies.';
  };
  route.onchange();
  worker.placeholder='Use a short label, e.g. reviewer-A';
  const goal=field(body,'Task',sample?'Rewrite the incomplete status for clarity.':'',2);
  const criteria=field(body,'Acceptance checks · one per line',sample?'Use fewer than 80 characters.\nAsk for a new request.':'',2);
  const exclude=field(body,'Keep out of scope · one per line',sample?'Do not promise deletion.':'',2);
  const docs=make('div');
  body.append(make('h3','Selected documents'),make('p','Paste text only. Use short filenames. Leave out secrets, private details and unrelated material. Up to 12 documents and 4 edit targets.'),docs);
  const inputs=new Map();
  function add(name='',value='',editable=false){
   if(inputs.size>=12){status('Limit reached. Remove a document to add another.');return}
   const box=make('div',undefined,'assign-doc'),head=make('div',undefined,'discussion-head');
   const filename=field(head,'File name',name);filename.placeholder='notes.txt';
   const select=make('select');select.setAttribute('aria-label','Document access');
   select.add(new Option('Read only','read'));select.add(new Option('Propose edits','edit'));select.value=editable?'edit':'read';
   head.append(select,button('Remove',()=>{inputs.delete(box);box.remove()}));box.append(head);
   const content=field(box,'Contents',value,3);
   inputs.set(box,()=>({name:filename.value.trim(),text:content.value,edit:select.value==='edit'}));
   docs.append(box);
  }
  add(sample?'notice.txt':'',sample?'Done.':'',true);
  if(sample)add('rule.txt','When information is missing, end this run. A reviewer starts a separate request.');
  const lines=f=>f.value.split('\n').map(v=>v.trim()).filter(Boolean);
  body.append(make('p','30 minutes per run. Preparing the brief sends nothing.'));
  const buttons=make('div',undefined,'assign-buttons');
  buttons.append(button('Add document',()=>add()),button('Prepare brief',()=>{
   const files=Array.from(inputs.values(),f=>f()),auto=route.value!=='manual';
   const name=auto?'Claude':worker.value.trim();
   if(!/^[\w][\w.-]{0,63}$/.test(name)||!goal.value.trim()||!lines(criteria).length||!lines(exclude).length||
    !files.some(f=>f.edit)||files.some(f=>!f.name||!f.text.trim())){
    status('Fill in the brief, use a label without spaces and select at least one file for edits.');return;
   }
   request({op:'prepare',nonce,worker:name,...(auto?{delivery:route.value}:{}),task:goal.value.trim(),accept:lines(criteria),exclude:lines(exclude),files});
  },true));
  body.append(buttons);
 }
 function render(view){
  current=view;body.replaceChildren();panel.scrollTop=0;
  const phase=view.status,reference=view.reference,worker=view.worker;
  const auto=view.delivery==='claude-sonnet-5-6';
  const pending=['plan-issued','review-plan','proposal-issued','rendering'].includes(phase);
  el('stop').hidden=!pending;el('refresh').hidden=false;
  status(states[phase]||'Check status');
  body.append(make('p',worker+' · '+reference.slice(0,12)+(pending?' · expires '+new Date(view.deadline*1000).toLocaleTimeString():'')));
  if(auto){
   const audit=view.evidence;
   if(audit){
    const summary=make('div',undefined,'assign-evidence');
    const outcome=audit.phase==='previous'?'Earlier build. No completion check recorded.':
     audit.phase==='invalid'?'Incomplete record. Review the event list.':
     audit.phase==='review'?'All 10 local records match the reviewed assignment.':
     audit.uncertain?'Delivery uncertain. Check with the provider before starting another run.':
     audit.phase==='approval-needed'?'Plan received. Waiting for your approval.':'Local assignment record';
    summary.append(make('strong',outcome));
    if(Number.isInteger(audit.attempts)){
     const approvals=audit.approval?'Plan approval recorded. ':'';
     summary.append(make('p',approvals+audit.attempts+' of 2 send attempts recorded. No automatic retries.'));
    }
    body.append(summary);
   }
   body.append(make('p','Signed-in Claude Code / Sonnet 5.6. Each send shares the displayed packet. Stop prevents acceptance of a pending reply. It cannot recall sent text.'));
   if(view.packet&&audit?.phase==='prepared'){
    status('1 of 3 - Review the planning brief');
    const preview=field(body,'Text to send',view.packet,7);
    preview.readOnly=true;preview.className='packet';
    body.append(button('Send to Claude for a plan',()=>request({op:'send-plan',reference,preview_hash:view.preview_hash}),true));
   }else if(pending&&phase!=='review-plan'){
    status(view.in_flight?'Waiting for Claude':view.claimed?'Delivery unconfirmed':'Preview closed');
    body.append(make('p',view.in_flight?'Refresh for the latest result.':'No automatic retry. Stop this run before preparing a new assignment.'));
   }
  }else if(view.packet){
   body.append(make('h3',phase==='plan-issued'?'Planning brief':'Approved assignment'),
    make('p','Check the exact text before copying. Only this packet goes to the worker. Keep it now. Reopening never releases another copy.'));
   const packet=field(body,'Worker packet',view.packet,6);
   packet.readOnly=true;packet.className='packet';
   body.append(button('Copy packet',()=>copyText(view.packet)));
  }else if(phase==='plan-issued'||phase==='proposal-issued'){
   body.append(make('p','The packet was already issued. Paste the matching reply, or stop and create a fresh assignment.'));
  }
  if(!auto&&(phase==='plan-issued'||phase==='proposal-issued')){
   const f=field(body,phase==='plan-issued'?'Plan reply · JSON':'Proposal reply · JSON','',5);
   body.append(make('p','Only paste the JSON object from the worker. Invalid or mismatched replies can end this run.'));
   body.append(button(phase==='plan-issued'?'Check plan':'Check proposal',()=>{
    try{JSON.parse(f.value)}catch{status('Paste a valid JSON object without formatting marks.');return}
    request({op:phase==='plan-issued'?'plan':'submit',reference,worker,reply:f.value});
   },true));
  }
  if(phase==='review-plan'){
   const p=view.preview;
   body.append(make('h3','Proposed approach'),make('p',p.approved_plan.plan),make('h3','Acceptance checks'));
   const checks=make('ol');for(const item of p.acceptance)checks.append(make('li',item));body.append(checks);
   for(const name of Object.keys(p.files))body.append(make('p',(p.editable.includes(name)?'May propose changes · ':'Read only · ')+name));
   const details=make('details');details.append(make('summary','Review all text before approval'),make('pre',JSON.stringify(p,null,2)));
   if(auto&&view.evidence?.phase!=='approval-needed'){
    body.append(make('p','Check the local record. Approval is unavailable.'));
   }else if(auto){
    body.append(details,make('p','Approval sends the displayed documents and plan to Claude once. You decide whether to use the returned patch.'),
     button('Approve and send to Claude',()=>request({op:'send-proposal',reference,approval:view.approval}),true));
   }else body.append(details,make('p','Approval prepares the second packet once. It cannot apply changes.'),
     button('Approve plan',()=>request({op:'approve',reference,worker,approval:view.approval}),true));
  }
  if(phase==='needs-context')body.append(make('p',view.reason||'Start a new assignment to share additional information.'));
  if(phase==='review'){
   body.append(make('h3','Proposed changes'),make('p','Nothing has been applied. Check the full patch before using it.'));
   const stats=patchStats(view.patch);
   if(stats)for(const file of stats){
    const row=make('div',undefined,'change');row.append(make('span',file.path),make('span','+'+file.added+' / −'+file.removed));body.append(row);
   }
   body.append(make('pre',view.patch),button('Copy patch',()=>copyText(view.patch)),make('p','SHA-256 · '+view.checksum));
  }
  const log=make('details');log.append(make('summary','Local record · '+view.events.length+' events'),make('p',view.events.join(' → ')));
  body.append(log);
 }
 function open(){if(!panel.open)panel.showModal();if(!body.childElementCount)setup();recent()}
 el('new').onclick=()=>setup();el('sample').onclick=()=>setup(true);
 el('runs').onchange=()=>{if(el('runs').value)request({op:'status',reference:el('runs').value})};
 el('stop').onclick=()=>{if(current)request({op:'stop',reference:current.reference})};
 el('refresh').onclick=()=>{if(current)request({op:'status',reference:current.reference})};
 el('open').onclick=open;el('close').onclick=()=>panel.close();
 window.MeritAssignments={sync,open};
 sync();
})();
