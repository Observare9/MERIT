'use strict';
// Desktop-only. Each click approves a single visible stage and no later ones.
(() => {
 const button=(id,label)=>'<button class="btn" type="button" id="dc-'+id+'">'+label+'</button>';
 const labels={
   valid:'Confirmed',unsent:'Unsent',pending:'Awaiting receipt',uncertain:'Delivery uncertain',
   late:'Late receipt · audit only',unverified:'Could not verify',invalid:'Invalid reply'
 };
 const notes={
   waiting:'Waiting for receipts. Check again to see new replies. MERIT will not repeat a send.',
   blocked:'Incomplete. A reply is invalid, unverified or uncertain. No result. Start a new chat to revise.',
   stopped:'Stopped. Later receipts are kept for the record. No result.',
   disconnected:'Reconnect the original participants to continue. No result.',
   ready:'Review the exact messages below. Only this stage will run.'
 };
 function summary(b){
   if(b.status!=='complete')return b.note||notes[b.status]||'No result yet.';
   const c=b.counts, text=c.APPROVE+' approve · '+c.REVISE+' revise · '+c.ABSTAIN+' abstain';
   const prefix=c.APPROVE>=2?'Majority for approval':c.REVISE>=2?'Majority for revision':'No majority';
   return prefix+' — '+text+'. Advisory only. No action taken.';
 }
 function body(b){
   const label=seat=>seat+'. '+esc(b.people[seat-1].name);
   const people='<ol>'+b.people.map(p=>'<li><strong>'+esc(p.name)+'</strong> · '+esc(p.model)+
     (p.native?' · Native agent':'')+'</li>').join('')+'</ol>';
   if(!b.id)return '<p>Each reviewer gets the proposal and all earlier rounds, without other chat history.</p>'+
     people+'<p>Review, critique and advisory vote. Up to 9 calls, plus 3 optional challenges for a split vote. Approve each round separately. Plan limits and agent permissions apply.</p>'+
     '<label>Proposal<textarea id="dc-question" rows="5" maxlength="1600"></textarea></label>'+
     '<p>One proposal per chat. Freezing sends nothing.</p>'+button('create','Freeze proposal');
   const latest=b.stages.at(-1);
   let html='<h3 id="dc-summary">'+esc(summary(b))+'</h3><details><summary>Proposal and participants</summary><pre>'+esc(b.question)+'</pre>'+people+'</details>';
   b.stages.forEach((stage,index)=>{
     const count=stage.slots.filter(s=>s.state==='valid').length;
     html+='<details '+(stage===latest?'open':'')+'><summary>'+(index+1)+' · '+esc(stage.title)+' · '+count+'/3 valid</summary>';
     stage.slots.forEach((s,i)=>{
       const slot=stage===latest?' id="dc-slot-'+(i+1)+'"':'';
       html+='<section><b>'+label(i+1)+'</b> · <span'+slot+'>'+labels[s.state]+(s.seq?' #'+s.seq:'')+'</span>'+
         (s.text?'<pre>'+esc(s.text)+'</pre>':'')+'</section>';
     });
     html+='</details>';
   });
   if(b.status==='complete'){
     const notices={
       ready:'Preview the proposal and three ballots below. This follow-up cannot change a vote.',
       waiting:'Waiting for challenge replies. Check receipts to refresh.',
       closed:'Follow-up closed. Missing responses count for nothing. Later arrivals are for audit only.',
       blocked:'One or more replies could not be confirmed. Check receipts or end the follow-up without resending.',
       disconnected:'Reconnect the original participants to continue.',
       complete:'Challenge round complete. The original vote stands.'
     };
     if(b.challenge)html+='<p role="'+(b.challenge==='blocked'?'alert':'status')+'">'+esc(notices[b.challenge])+'</p>';
     if(b.can_challenge)html+='<section><h3>Reviewers disagree</h3><p>Ask for one concrete objection and a test from each reviewer. Preparing a round sends nothing. Recording your decision ends the review.</p>'+button('challenge','Prepare three challenges')+'</section>';
     if(b.decision){
       const d=b.decision;
       html+='<section class="dc-record"><h3>Local decision · '+esc(d.outcome)+'</h3><p>Based on receipt #'+d.citation+' · '+esc(d.recorded)+' UTC</p><pre>'+esc(d.reason)+'</pre><p>Recorded on this device. No action taken.</p></section>';
     }else if(b.can_record){
       const options=b.stages.flatMap(stage=>stage.slots.map((s,i)=>s.state!=='valid'?'':'<option value="'+s.seq+'">#'+s.seq+' · '+esc(stage.title)+' · '+label(i+1)+'</option>')).join('');
       html+='<section class="dc-record"><h3>Your decision</h3><p>Save a final note for this chat. It stays local and runs no actions.</p>'+
         '<label>Outcome<select id="dc-outcome"><option value="">Choose an outcome</option><option value="accept">Accept</option><option value="revise">Revise</option><option value="defer">Defer</option></select></label>'+
         '<label>Evidence<select id="dc-citation"><option value="">Choose a verified reply</option>'+options+'</select></label>'+
         '<label>Reason<textarea id="dc-reason" rows="3" maxlength="1200"></textarea></label>'+button('preview','Review decision')+
         '<div id="dc-confirm" hidden><pre id="dc-note"></pre>'+
         (b.challenge==='closed'?'<label class="check"><input id="dc-exclude" type="checkbox" autocomplete="off">I understand that missing and late replies are excluded.</label>':'')+
         button('edit','Edit')+button('record','Confirm final local decision')+'</div></section>';
     }else if(!b.challenge||['complete','closed'].includes(b.challenge))html+='<p>Reconnect the original participants and verify receipts to record your decision.</p>';
   }
   if(b.jobs.length){
     html+=b.challenge?'<p>Ballots may identify their authors. Check each preview before sharing.</p>':'<p>Each recipient sees the same evidence. Earlier stages are shared in full. Check for private details before sending.</p>';
     for(const j of b.jobs){
       html+='<details><summary>Preview for '+label(j.seat)+'</summary><pre>'+esc(j.text)+'</pre></details>';
       if(b.people[j.seat-1].native)html+='<label class="check"><input type="checkbox" autocomplete="off" id="dc-allow-'+j.seat+'">Allow '+label(j.seat)+' once. Its tools, permissions, hooks and history may apply.</label>';
     }
   }
   return html+'<div class="mh-actions" id="dc-actions">'+(b.jobs.length?button('send','Send '+b.jobs.length+' · '+esc(latest.title)):'')+
     button('refresh','Check receipts')+(!['complete','stopped'].includes(b.status)?button('stop','Stop review'):'')+
     (b.challenge&&!['complete','closed'].includes(b.challenge)?button('finish','End follow-up and exclude later replies'):'')+'</div>'+
     (['complete','stopped'].includes(b.status)?'':'<p>Stop blocks new sends. Submitted calls continue even if you stop or close.</p>');
 }


 function open(){
   const run=rid(),epoch=state.epoch;
   if(!run||!state.desktop||state.phone||current?.epoch!==epoch)throw Error('Refresh the chat first.');
   modal('Decision review','<section id="dc-root" aria-live="polite">Checking participants and receipts...</section>');
   const root=$('dc-root');
   let serial=0, last=null, sending=false, updating=false;
   const active=()=>dialog.open&&root.isConnected&&rid()===run&&state.epoch===epoch;
   const same=id=>active()&&id===serial;
   const bind=(key,fn)=>{
     const node=$('dc-'+key);
     if(node)node.onclick=guard((...args)=>{
       if(!active()||$('dc-'+key)!==node)return;
       const error=$('form-error');
       if(error)error.hidden=true;
       return fn(...args);
     });
   };
   function render(b,note=''){
     last=b;
     root.innerHTML=(note?'<p role="alert">'+esc(note)+'</p>':'')+body(b);
     for(const node of root.querySelectorAll('input[type=checkbox]'))node.checked=false;
     bind('create',()=>{
       const question=$('dc-question').value.trim();
       if(!question)throw Error('Enter a proposal.');
       return fetchBoard('create',{question,members:b.people.map(p=>p.provider)});
     });
     bind('stop',()=>fetchBoard('stop',{id:b.id}));
     bind('challenge',()=>fetchBoard('challenge',{id:b.id,evidence:b.evidence}));
     bind('finish',()=>fetchBoard('close_challenge',{id:b.id,evidence:b.original}));
     let draft=null;
     const fields=()=>({outcome:$('dc-outcome').value,reason:$('dc-reason').value.trim(),citation:Number($('dc-citation').value)});
     function edit(){
       draft=null;
       $('dc-confirm').hidden=true;
       $('dc-note').textContent='';
       if($('dc-exclude'))$('dc-exclude').checked=false;
       for(const id of ['reason','outcome','citation','preview'])$('dc-'+id).disabled=false;
       $('dc-reason').focus();
     }
     bind('preview',()=>{
       const d=fields();
       const reply=b.stages.flatMap(stage=>stage.slots).find(s=>s.seq===d.citation&&s.state==='valid');
       if(!reply||!d.outcome||!d.reason)throw Error('Select an outcome and a verified reply, then add your reason.');
       draft=d;
       $('dc-note').textContent=d.outcome+' · Receipt #'+d.citation+'\n'+reply.text+'\n\nYour reason\n'+d.reason;
       for(const id of ['reason','outcome','citation','preview'])$('dc-'+id).disabled=true;
       $('dc-confirm').hidden=false;
       $('dc-edit').focus();
     });
     bind('edit',edit);
     bind('record',()=>{
       if(!draft||!active()||last!==b||updating)return;
       if(JSON.stringify(fields())!==JSON.stringify(draft)){edit();throw Error('Review the changed selection.')}
       const exclude_missing=$('dc-exclude')?.checked===true;
       if(b.challenge==='closed'&&!exclude_missing)throw Error('Review which replies will be excluded.');
       const record=draft;draft=null;
       return fetchBoard('record',{...record,id:b.id,evidence:b.evidence,confirm:true,exclude_missing});
     });
     bind('refresh',()=>fetchBoard('status',{},'',true));
     bind('send',async()=>{
       if(!active()||last!==b||sending||updating)return;
       const batch=b.jobs.map(job=>{
         if(!b.people[job.seat-1].native)return job;
         if(!$('dc-allow-'+job.seat)?.checked)throw Error('Review each native agent permission before sending.');
         return {...job,native_consent:true};
       });
       sending=true;
       const ticket=++serial;
       $('dc-send').disabled=true;
       $('dc-send').textContent='Waiting for replies...';
       $('dc-refresh').disabled=true;
       // Transport completion is provisional until the server checks receipts.
       // Stop, closing or switching chats invalidates every outstanding update.
       let settled=0;
       const progress=()=>{$('dc-summary').textContent=settled+' / '+batch.length+' requests finished · Awaiting verification'};
       progress();
       for(const j of batch){
         const permission=$('dc-allow-'+j.seat);
         if(permission){permission.checked=false;permission.disabled=true}
         $('dc-slot-'+j.seat).textContent='In progress';
       }
       const replies=await Promise.allSettled(batch.map(async j=>{
         let label='Delivery uncertain';
         try{
           await api('consult',j);
           label='Checking receipt';
         }finally{
           if(same(ticket)){
             $('dc-slot-'+j.seat).textContent=label;
             settled++;progress();
           }
         }
       }));
       sending=false;
       if(!same(ticket))return;
       const missed=replies.find(r=>r.status==='rejected');
       return fetchBoard('status',{},missed?'Check receipts. '+missed.reason.message:'');
     });
   }
   async function fetchBoard(op='status',args={},note='',refresh=false){
     if(!active()||updating)return;
     updating=true;
     const ticket=++serial;
     for(const node of root.querySelectorAll('button'))node.disabled=true;
     try{
       const b=await api('council',{run,epoch,op,...args});
       if(!same(ticket))return;
       if(b.run!==run||b.epoch!==epoch||last?.id&&(last.id!==b.id||b.version<last.version||
           ['complete','stopped'].includes(last.status)&&last.status!==b.status))
         throw Error('Review changed. Reopen the chat.');
       const reset=refresh&&last?.jobs.some(j=>$('dc-allow-'+j.seat)?.checked);
       const focusRefresh=refresh&&(!root.ownerDocument||root.ownerDocument.activeElement===root.ownerDocument.body||
         root.ownerDocument.activeElement===$('dc-refresh'));
       render(b,reset?'Refresh cleared agent permissions. Review the current recipients and messages before sending.':note);
       if(focusRefresh)$('dc-refresh')?.focus();
       if(op!=='status'){
         const heading=root.querySelector?.('h3');
         if(heading){heading.tabIndex=-1;heading.focus()}
       }
     }catch(e){
       if(!same(ticket))return;
       root.innerHTML='<p role="alert">'+esc(e.message)+'</p>'+button('refresh','Check receipts');
       bind('refresh',()=>fetchBoard());
     }finally{updating=false}
   }
   return fetchBoard();
 }
 // A page restored from browser history must not restore an approval.
 function invalidate(){
   const root=$('dc-root');
   if(root){
     root.remove();
     if(dialog.open)dialog.close();
   }
 }
 window.addEventListener('pagehide',invalidate);
 window.addEventListener('pageshow',e=>{if(e.persisted)invalidate()});
 window.MeritCouncil={open,body,summary};
})();
