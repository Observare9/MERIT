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

// Single-use, explicitly prepared discussion in an empty selected room.
// No command parsing. The ordinary composer supplies the question; server checks the plan.
(()=>{
 let room=null;
 const here=()=>room&&room.id===rid();
 function check(r){
  const members=roomProviders();
  if(!here()||r!==room||!state.desktop||state.phone||state.epoch!==r.epoch||
     current.room?.mode!=='selected'||members.length!==r.seats.length||
     r.seats.some((p,i)=>!members.some(x=>x.id===p.id&&x.model===p.model&&x.access===p.access)||
       effortFor(p.id)!==r.plan.efforts[i])||
     (r.seats[2]&&!state.isolated_text?.[r.seats[2].id]))throw Error('Discussion setup changed. No further sends.');
 }
 function configure(id,plan){
  if(room||rid()!==id||current.events.length||destination.value!=='team'||!state.desktop||state.phone||
     current.room?.mode!=='selected'||plan.seats.length!==3||new Set(plan.seats).size!==3||
     !plan.native||plan.limit>9||plan.limit<6||!plan.assign_on_open||!plan.require_followup)
    throw Error('Expected a fresh, approved three-person room.');
  const seats=plan.seats.map(id=>roomProviders().find(p=>p.id===id));
  if(seats.some(p=>!p||!['plan','agent','local'].includes(p.access)||p.provider==='hermes')||
     seats[2].access==='agent'||!state.isolated_text?.[seats[2].id])throw Error('Unavailable participant.');
  room={id,plan:structuredClone(plan),seats,epoch:state.epoch,rows:[],phase:'ready',status:'',question:''};
  check(room);
  const line=document.createElement('div');
  line.id='inline-bar';
  const notes=document.createElement('details'),summary=document.createElement('summary');
  summary.textContent='Case notes';
  notes.append(summary);
  for(const [i,k] of ['a','b','task'].entries()){
   const item=document.createElement('p');
   item.textContent=seats[i].name+' · '+plan[k];
   notes.append(item);
  }
  const notice=document.createElement('span');
  notice.id='inline-state';notice.setAttribute('role','status');
  const stop=document.createElement('button');
  stop.type='button';stop.id='inline-stop';stop.textContent='Stop';stop.onclick=cancel;
  line.append(notes,notice,stop);
  $('composer').before(line);
  room.notes=notes;
  entries();resize();message.focus();
 }
 function controls(){
  const on=!!here();
  if(!room)return;
  $('compose-area').classList.toggle('in-discussion',on);
  $('inline-bar').hidden=!on;
  message.readOnly=on&&room.phase!=='ready';
  if(!on)return;
  const live=room.phase==='live';
  $('inline-state').textContent=room.status||room.seats.map(x=>x.name).join(' · ');
  $('inline-stop').hidden=!live;
  message.placeholder=live?'Discussion in progress':room.phase==='ready'?'Ask your team…':'Discussion closed';
  const go=$('go');
  go.disabled=room.phase!=='ready'||!message.value.trim()||message.value.length>420;
  go.title='Send to discussion';go.setAttribute('aria-label',go.title);
  txt('hint',room.phase==='ready'?'One discussion · Up to '+room.plan.limit+' calls · No attachments':
      live?'Only the approved task goes to the specialist.':'');
 }
 function render(index){
  if(!here()||tab!=='all')return false;
  const r=room,root=$('timeline'),html=[];
  if(!r.question)return false;
  html.push('<article class="user"><p class="text" dir="auto">'+esc(r.question)+'</p></article>');
  for(const {message:m,seq} of r.rows){
   const t=index.turns.get(seq),person=r.seats['ABC'.indexOf(m.speaker)];
   if(!t||!t.prompt||t.parts[0].providerId!==person?.id)return false;
   const raw=t.body.trim();
   if(m.speaker==='C'?raw!==m.text:!raw.startsWith(m.kind+':')||raw.slice(m.kind.length+1).trim()!==m.text)return false;
   const next=r.seats['ABC'.indexOf(m.recipient)]?.name;
   const label=m.kind==='FINAL'?'Final answer':m.kind==='PASS'?'Unresolved':next?'to '+next:'to both';
   const stamp='entry-'+seq;
   html.push('<article class="m-answer" id="'+stamp+'"><div class="row m-head">'+window.MeritChat.mark(person)+
     '<h3>'+esc(person.name)+'</h3><small>'+esc(label)+'</small><time>'+esc(date(t.parts[0].created,true))+'</time></div>'+
     '<p class="text" dir="auto">'+esc(m.text)+'</p><details class="inline-prompt"'+
     ($(stamp)?.querySelector('details[open]')?' open':'')+'><summary>Prompt</summary><pre class="quoted">'+
     esc(t.prompt.body)+'</pre></details></article>');
  }
  const fragment=html.join('');
  if(root.dataset.presented!==String(r.rows.length)||!root.querySelector('.user')||
     root.querySelectorAll('.inline-prompt').length!==r.rows.length)root.innerHTML=fragment;
  root.dataset.presented=String(r.rows.length);
  return true;
 }
 function draw(r){
  if(!here()||room!==r)return;
  controls();entries();window.MeritChat.follow();
 }
 async function cancel(){
  const r=room;
  if(!r||r.phase!=='live')return;
  r.phase='stopped';r.status='Stopped · no more turns';draw(r);
  if(r.session)try{await api('discussion',{op:'stop',run:r.id,id:r.session})}catch{}
 }
 async function send(q,preview){
  const r=room;
  if(!here()||r.phase!=='ready')return;
  if(destination.value!=='team'||attached.length||activeSkill||libraryOn||preview||current.events.length||
     !q||q.length>420||/[\r\n]/.test(q))return notify('Send a single question of up to 420 characters without attachments.');
  check(r);
  r.phase='live';r.question=q;r.notes.open=false;
  message.value='';drafts.delete(r.id);tab='all';r.status='Starting discussion';resize();draw(r);
  try{
   let out=await api('discussion',{...r.plan,op:'start',run:r.id,goal:q,epoch:r.epoch});
   r.session=out.id;
   if(r.phase!=='live'){
    await api('discussion',{op:'stop',id:r.session,run:r.id});return;
   }
   while(out.state==='active'&&r.phase==='live'){
    check(r);
    const who=r.seats['ABC'.indexOf(out.speaker)];
    r.status=who.name+' is replying…';controls();
    out=await api('discussion',{op:'step',id:r.session,run:r.id,after:out.calls});
    if(r.phase!=='live')return;
    check(r);
    if(out.message){
     const saved=await readChat(r.id);
     if(r.phase!=='live')return;
     check(r);
     const turn=window.MeritChat.collect(saved.events).turns.get(out.seq);
     if(!turn?.prompt||turn.parts[0].providerId!==who.id||saved.epoch!==r.epoch)
      throw Error('The saved turn could not be confirmed.');
     current=saved;r.rows.push(out);draw(r);
    }
   }
   if(r.phase==='live'){
    r.phase='done';r.status=out.state==='candidate'&&!out.waiting.length?
     'Discussion complete · '+r.rows.length+' replies':'Unresolved · check the saved turns';
   }
  }catch(e){
   if(r.phase==='live'){
    await cancel();
    r.phase='failed';r.status='Discussion stopped · '+e.message;
   }
  }finally{draw(r)}
 }
 window.MeritInChat=Object.freeze({configure,controls,render,send,here,
  phase:()=>room?.phase, count:()=>room?.rows.length});
})();
