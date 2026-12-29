'use strict';
(() => {
 const el = name => $('discuss-'+name);
 const panel=el('panel'), form=el('plan'), open=el('open'), feed=el('feed');
 let live=null, people=[], run, epoch;
 const eligible=p=>['plan','local','agent'].includes(p.access)&&p.provider!=='hermes';
 const label=p=>p.name+' · '+p.model+' · '+p.discussionEffort;
 const status=text=>{el('status').textContent=text};
 // Only propose a route for *separate* clause-start addresses. Never send from here.
 function splitDraft(text,roster){
  const aliases=window.MeritAddress?.names?.(roster);
  if(!aliases)return null;
  const lookup=new Map(aliases);
  let unmatched=false;
  const parts=[];
  for(const boundary of text.matchAll(/(?:^|[.!?;]\s+|\n)[ \t]*@?/g)){
   const pos=boundary.index+boundary[0].length;
   const line=text.slice(pos,pos+122).match(/^([^,:\n]{1,120})[,:](?=\s|$)/);
   if(!line)continue;
   const alias=line[1],ids=lookup.get(alias.toLowerCase());
   if(!ids){
    if(!/\s/.test(alias)||boundary[0].endsWith('@'))unmatched=true;
    continue;
   }
   parts.push({start:boundary.index+(boundary.index&&/[.!?;]/.test(boundary[0][0])?1:0),
    offset:pos+alias.length+1,ids:[...ids]});
  }
  const pause={review:true};
  if(unmatched&&parts.length)return pause;
  if(parts.length<2)return null;
  if(parts.length!==2||parts[0].start||parts.some(p=>p.ids.length!==1)||
     parts[0].ids[0]===parts[1].ids[0]||/["“”`]|^\s*>|\b(?:except|excluding|instead|i mean|only|private|secret|don't|don’t|do not|never)\b/im.test(text))return pause;
  const pair=parts.map((p,i)=>({id:p.ids[0],job:text.slice(p.offset,parts[i+1]?.start).trim()}));
  if(pair.some(p=>!roster.some(r=>r.id===p.id&&eligible(r))||p.job.length>1200||
    !/[\p{L}\p{N}]/u.test(p.job)||/(?:\.\.\.|…)$/.test(p.job)))return pause;
  return {pair};
 }
 function offer(text,extras){
  if(!state?.desktop||state.phone||current?.room?.mode!=='selected'||!rid())return false;
  const match=splitDraft(text,roomProviders());
  if(!match)return false;
  if(extras||match.review||open.hidden||live||panel.open){
   notify(extras?'Multiple assignments detected. Remove references or send each task separately.':
    'Check the recipients. Use Live discussion to choose two peers or send each task separately. Your draft is saved here.');
   return true;
  }
  open.onclick();
  match.pair.forEach(({id,job},i)=>{el('AB'[i]).value=id;el('ab'[i]).value=job});
  el('goal').value='Work together on the two assignments. Explain your task to your partner, use their reply and give one combined answer.';
  el('goal').setCustomValidity('');
  el('example').hidden=true;
  options();
  return true;
 }
 function clearSample(){
  el('test').hidden=true;
 }
 el('swap').onclick=()=>{
  for(const [a,b] of (el('test').hidden?['AB','ab']:['AB']))[el(a).value,el(b).value]=[el(b).value,el(a).value];
  options();
 };
 let variant=0;
 const samples=[
  ['Tuesday','Wednesday'],['Wednesday','Tuesday']
 ];
 el('example').onclick=()=>{
  const [blocked,answer]=samples[variant++%2];
  el('goal').value='Choose one meeting day from Monday, Tuesday and Wednesday. Use both calendars. End with the day alone.';
  el('a').value='Monday is unavailable. Ask your partner which day they cannot meet. Combine both restrictions before giving your final answer.';
  el('b').value=blocked+' is unavailable. Answer your partner with that restriction.';
  el('goal').setCustomValidity('');
  el('test').textContent='Practice only. Expect '+answer+'. The expected answer stays on this screen. Start uses the selected connections.';
  el('test').hidden=false;el('example').textContent='Change the second calendar';
  options();
 };
 function options(){
  const peers=[el('A').value,el('B').value];
  const selected=peers.map(id=>people.find(p=>p.id===id)?.name);
  el('swap').disabled=!selected.every(Boolean)||peers[0]===peers[1];
  el('preview').textContent=el('swap').disabled?'Choose two different peers. Each sees the question, their own instructions and the discussion.':
    selected[0]+' opens, '+selected[1]+' replies, then '+selected[0]+' brings the answers together. Review both assignments before starting.';
  const native=people.some(p=>peers.includes(p.id)&&p.access==='agent');
  el('notice').hidden=!native;
  el('native').required=native;
  el('native').checked=false;
  el('extra').hidden=!el('C').value;
  el('auto-row').hidden=!el('C').value;
  el('auto').checked=false;
  const available=people.filter(p=>p.access!=='agent'&&state.isolated_text?.[p.id]&&!peers.includes(p.id));
  el('route').textContent=el('C').value?
   'Leave the box below clear to let the peers decide whether to send this task.':
   available.length?'Select a specialist to add one standalone task.':
   'No other checked specialist is available. Run Isolation & model checks in Connections, then reopen this discussion.';
  el('task').required=!!el('C').value;
  for(const seat of ['A','B','C']){
   el(seat).setCustomValidity(el(seat).value&&['A','B','C'].some(s=>s!==seat&&el(s).value===el(seat).value)?
    'Choose different participants.':'');
  }
 }
 function sync(room,roster){
  open.hidden=!state?.desktop||state.phone||!rid()||room?.mode!=='selected'||roster.filter(eligible).length<2;
  if(panel.open&&(run!==rid()||epoch!==state.epoch||open.hidden)){stop();panel.close()}
 }
 open.onclick=()=>{
  run=rid();epoch=state.epoch;
  people=roomProviders().filter(eligible).map(p=>({...p,discussionEffort:effortFor(p.id)}));
  feed.replaceChildren();form.hidden=false;status('');
  el('copy').hidden=true;el('copy').onclick=null;el('progress').hidden=true;clearSample();
  el('example').hidden=!!message.value.trim();el('example').textContent='Try a scheduling puzzle';variant=0;
  for(const seat of ['A','B','C']){
   const list=el(seat);
   list.replaceChildren(new Option(seat==='C'?'No specialist':'Choose participant',''));
   for(const p of people)if(seat!=='C'||(p.access!=='agent'&&state.isolated_text?.[p.id]))
    list.add(new Option(label(p),p.id));
   list.onchange=options;
  }
  el('goal').value=message.value;
  el('goal').setCustomValidity('');
  for(const key of ['goal','a','b','task'])el(key).oninput=()=>{
   clearSample();el('example').hidden=true;
   if(key==='goal')el(key).setCustomValidity('');
   if(key==='task')el('auto').checked=false;
  };
  if(message.value.length>1200)el('goal').setCustomValidity('Shorten your question to 1200 characters.');
  el('a').value='Ask your partner for their input, resolve questions, then summarize the answer.';
  el('b').value='Check the proposal independently. Ask for missing details and answer the question.';
  el('task').value='';
  el('followup').checked=false;
  options();panel.showModal();
 };
 function progress(result,limit){
  el('progress').hidden=false;
  el('meter').max=limit;el('meter').value=result.calls;
  const outstanding=result.waiting||[];
  const links=new Map(result.links||[]);
  const due=outstanding.map(n=>{
   const entry=Array.from(feed.children).find(item=>Number(item.dataset.number)===n);
   return '#'+n+(entry?.dataset.to?' from '+entry.dataset.to:'');
  });
  const waiting=due.length?(result.state==='active'?'Awaiting ':'Unanswered ')+due.join(', '):
    result.state==='candidate'?'No pending replies':result.state==='unresolved'?'Unresolved':
    result.calls?'No open questions':'Opening question';
  el('waiting').textContent=result.calls+' of '+limit+' calls · '+waiting;
  for(const item of feed.children){
   const n=Number(item.dataset.number);
   if(item.dataset.title){
    item.children[0].textContent=item.dataset.title+(links.has(n)?' · reply #'+links.get(n):'');
   }
   if(outstanding.includes(n))item.dataset.waiting='yes';
   else delete item.dataset.waiting;
  }
 }
 function row(title,text,final=false,number=0,to=""){
  const item=document.createElement('li'), head=document.createElement('strong');
  item.dataset.number=String(number);item.dataset.title=title;item.dataset.to=to;
  head.textContent=title;
  if(final)item.dataset.final='yes';
  item.append(head,document.createTextNode(text));feed.append(item);
  panel.scrollTop=panel.scrollHeight;
 }
 async function cancel(job){
  if(job.id)await api('discussion',{op:'stop',run:job.run,id:job.id});
 }
 async function stop(){
  const job=live;
  if(!job||job.stopped)return;
  job.stopped=true;status('Stopping. A client may finish its current request.');
  try{await cancel(job);if(live===job)status('Stopped. No further turns will be requested.')}
  catch{if(live===job)status('No more turns requested. Check the chat for the last reply.')}
 }
 el('stop').onclick=stop;
 el('close').onclick=()=>{if(live)stop();else panel.close()};
 panel.oncancel=e=>{if(live){e.preventDefault();stop()}};
 form.onsubmit=async e=>{
  e.preventDefault();
  if(live)return;
  if(run!==rid()||epoch!==state.epoch){status('The chat changed. Reopen the discussion.');return}
  const seats=['A','B','C'].map(k=>el(k).value).filter(Boolean);
  const names={user:'You',peers:'Both peers'};
  if(seats.length===3&&!state.isolated_text?.[seats[2]]){
   status('The specialist check expired. Check the connection again.');return;
  }
  const recipients={};
  seats.forEach((id,i)=>{
   const participant=people.find(p=>p.id===id);
   names['ABC'[i]]=label(participant);
   recipients['ABC'[i]]=participant.name;
  });
  const limit=Number(el('limit').value);
  const efforts=seats.map(id=>people.find(p=>p.id===id).discussionEffort);
  if(seats.some((id,i)=>effortFor(id)!==efforts[i])){
   status('Effort changed. Reopen the discussion.');return;
  }
  const plan={op:'start',run,epoch,seats,efforts,limit,native:el('native').checked,
   goal:el('goal').value.trim(),a:el('a').value.trim(),b:el('b').value.trim(),
   task:seats.length===3?el('task').value.trim():''};
  if(seats.length===3&&el('auto').checked)plan.assign_on_open=true;
  if(el('followup').checked){
   if(plan.assign_on_open&&limit<6){
    status('Choose at least 6 calls to include both a follow-up and the automatic task.');return;
   }
   plan.require_followup=true;
  }
  const job=live={run};
  form.hidden=true;el('stop').hidden=false;
  status('Checking participants…');
  try{
   let result=await api('discussion',plan);
   job.id=result.id;
   if(job.stopped){await cancel(job);return}
   row('Shared question',plan.goal);
   if(plan.assign_on_open)row('Your task for '+names.C,plan.task);
   progress(result,limit);
   while(result.state==='active'&&!job.stopped){
    if(run!==rid()||epoch!==state.epoch){await stop();return}
    status(names[result.speaker]+' is replying · call '+(result.calls+1)+' of '+limit);
    result=await api('discussion',{op:'step',id:job.id,run,after:result.calls});
    if(job.stopped)return;
    const m=result.message;
    if(m)row(names[m.speaker]+' → '+names[m.recipient]+' · '+m.kind.toLowerCase()+
     (m.parent?' · re #'+m.parent:'')+' · #'+m.number,
     m.kind==='DELEGATE'?plan.task:m.text,m.kind==='FINAL',m.number,recipients[m.recipient]);
    progress(result,limit);
    if(result.state==='candidate'&&m?.kind==='FINAL'){
     el('copy').hidden=false;
     el('copy').onclick=()=>copyText(m.text);
    }
   }
   status(result.state==='candidate'?'Proposed answer · '+result.calls+' calls':
    result.notice||'Unresolved. Review the conversation before continuing.');
  }catch(err){
   if(!job.stopped){
    status('Discussion ended. '+err.message);
    if(!job.id)form.hidden=false;
    try{await cancel(job)}catch{}
   }
  }finally{
   live=null;el('stop').hidden=true;
   refresh(true);
  }
 };
 window.MeritDiscussion={sync,offer,splitDraft};
 if(state&&current)sync(current.room,roomProviders());
})();
