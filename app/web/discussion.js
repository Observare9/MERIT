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

// Open floor uses the normal composer. A match opens a review, never a call.
// The server decides who gets the next turn and when a proposal has agreement.
(() => {
 const node=id=>$('circle-'+id);
 const labels='ABCDE';
 const command=/^\/discuss(?:\s+|$)/i;
 const intent=text=>command.test(text)||/\b(?:talk|speak|chat|respond|reply|listen)\s+(?:directly\s+)?(?:to|with)\s+(?:each other|one another)\b|\b(?:amongst?|between)\s+yourselves\b|\b(?:open (?:the )?floor|have a (?:live |group )?discussion)\b/i.test(text);
 const person=(r,key)=>r.people[labels.indexOf(key)];
 const name=(r,key)=>key==='user'?'You':key==='all'?'everyone':person(r,key)?.name;
 const size=s=>Array.from(s).length;
 const extras=()=>attached.length||libraryOn||activeSkill;
 const team=()=>state?.desktop&&!state.phone&&!travel&&rid()&&destination.value==='team'&&
   current?.room?.mode==='selected'&&!window.MeritInChat?.here();
 const supported=p=>p.access==='plan'&&['chatgpt','claude'].includes(p.provider)||
   p.access==='local'&&p.provider==='ollama'||p.access==='agent'&&p.provider==='agy';
 let selected,review,live;
 function busy(id){return !!live&&(!arguments.length||id===live.run)}
 function plan(){
  if(!team()||current.room.unavailable?.length||state.epoch!==current.epoch)return null;
  const people=roomProviders();
  if(people.length<3||people.length>5||people.length!==current.room.members.length||!people.every(supported)||
     new Set(people.map(p=>p.id)).size!==people.length)return null;
  const efforts=people.map(p=>effortFor(p.id));
  const key=JSON.stringify([rid(),state.epoch,people.map(p=>[p.id,p.name,p.model,p.provider,p.access]),efforts]);
  return {run:rid(),epoch:state.epoch,people,efforts,key,native:people.some(p=>p.provider==='agy')};
 }
 function checkRoom(){
  if(live&&!live.cancelled&&plan()?.key!==live.key)stop(live,'Team or chat changed.');
  if(review&&review.key!==plan()?.key)clearReview();
 }
 const handles=q=>busy(rid())||!!(team()&&(selected===rid()||intent(q)));
 function clearReview(){
  if(review)review.box.remove();
  review=null;
 }
 function mount(){
  const toggle=document.createElement('button');
  toggle.type='button';toggle.id='circle-open';toggle.textContent='Open floor';
  toggle.title='Everyone can reply, question a teammate or propose an answer.';
  toggle.onclick=()=>{
   if(live||!plan())return;
   selected=selected===rid()?null:rid();
   clearReview();window.MeritTalk?.clearReview();resize();message.focus();
  };
  $('discuss-open').before(toggle);
  const bar=document.createElement('div');
  bar.id='circle-bar';
  bar.innerHTML='<span class="mw-activity" aria-hidden="true"><i></i><i></i><i></i></span>'+
   '<span id="circle-status" role="status"></span><button id="circle-stop" type="button">Stop</button>';
  $('composer').before(bar);
  node('stop').onclick=()=>stop(live);
 }
 function controls(){
  checkRoom();
  const here=busy(rid()),p=plan(),q=message.value.trim();
  if(!team()||selected!==rid())selected=null;
  if(review&&(q!==review.draft||extras()||isPreparing()||responding||window.MeritWork?.busy(rid())))clearReview();
  if(!node('open')){
   if(!p||!$('discuss-open')?.before)return;
   mount();
  }
  $('discuss-open').textContent=p?'Two peers + task':'Live discussion';
  const on=selected===rid()&&!!selected;
  const eligible=!!p&&!live&&!window.MeritWork?.busy(rid());
  node('open').hidden=!eligible;
  node('open').setAttribute('aria-pressed',String(on));
  $('compose-area').classList.toggle('circle-live',here);
  $('compose-area').classList.toggle('circle-chosen',!!(on||review));
  node('bar').hidden=!here;
  if(!here&&!handles(q))return;
  const go=$('go');
  if(here){
   const r=live,v=r.view;
   const count=v?.messages.filter(m=>m.kind==='INTERJECT').length||0;
   node('stop').disabled=!!r.cancelled;
   const status=r.cancelled?'Stopping. A request may still finish.':!v?'Checking participants':
    v.state!=='active'?'Checking the saved discussion':name(r,v.speaker)+' is replying \u00b7 '+(v.pending?v.calls:v.calls+1)+' of '+v.limit+
     (v.waiting.length?' \u00b7 Waiting on '+v.waiting.map(n=>'#'+n).join(', '):'');
   if(node('status').textContent!==status)txt('circle-status',status);
   message.placeholder='Join the discussion...';
   txt('hint',r.sending?'Adding your message...':count>=6?'All six follow-ups used.':size(q)>600?
     'Shorten your message to 600 characters.':'Everyone sees your message on their next turn.');
   go.disabled=!!(r.sending||r.cancelled||!v||v.state!=='active'||!q||count>=6||size(q)>600||extras());
   go.title='Send to this discussion';
  }else{
   message.placeholder='What should everyone discuss?';
   txt('hint',review?'Review the participants above or keep editing.':'Open floor \u00b7 Review before sharing \u00b7 No earlier messages');
   go.disabled=!!(review||!q||isPreparing()||responding||live);
   go.title='Review discussion';
  }
  go.setAttribute('aria-label',go.title);
 }
 function restricted(goal,p){
  const route=window.MeritAddress?.detect(goal);
  return route?.error||route?.excluded||route&&route.ids?.length!==p.people.length||
     /\b(?:except|excluding|exclude|skip|leave out|only|without)\s+@?(?:chatgpt|claude|gemini|astra|gpt|neon|opus|sonnet)\b/i.test(goal)||
     /\b(?:private(?:ly)?|don['\u2019]t (?:share|tell|include|send)|do not (?:share|tell|include|send))\b/i.test(goal);
 }
 function request(q,preview){
  if(busy(rid()))return interject(live,q,preview);
  const p=plan(),goal=q.replace(command,'').trim();
  if(!p||live||window.MeritWork?.busy(rid()))return notify('Choose three to five available participants in Build a team. Use subscriptions, Gemini or local models.');
  if(!goal||size(goal)>1600||extras())return notify('Use a question up to 1,600 characters with no references, library or skill.');
  if(restricted(goal,p))
   return notify('Everyone in Open floor can read the entire discussion. Use a direct message for a smaller audience.');
  window.MeritTalk?.clearReview();
  clearReview();
  const box=document.createElement('section');
  box.id='circle-review';
  box.setAttribute('aria-label','Review discussion');
  box.innerHTML='<div class="circle-people">'+p.people.map((a,i)=>'<span>'+window.MeritChat.mark(a)+
    esc((window.MeritPicker?.display(a)||a.name)+' \u00b7 '+p.efforts[i])+'</span>').join('')+'</div>'+
   '<p>Everyone can read this question and all new replies, including yours. MERIT leaves earlier chat history out and saves the calls here.</p>'+
   (p.native?'<label><input type="checkbox" id="circle-native"> Allow Gemini for this discussion. Antigravity can use native tools, history and another model.</label>':'')+
   '<div class="circle-actions"><label>Call limit <select id="circle-limit">'+Array.from({length:10},(_,i)=>
     '<option'+(i===4?' selected':'')+'>'+(i+6)+'</option>').join('')+'</select></label>'+
   '<button type="button" id="circle-cancel">Cancel</button><button type="button" id="circle-start">Start discussion</button></div>';
  $('composer').before(box);
  const r=review={...p,box,draft:q,goal};
  selected=r.run;
  node('cancel').onclick=()=>{clearReview();selected=null;resize();message.focus()};
  const start=node('start');
  start.disabled=p.native;
  if(p.native)node('native').onchange=()=>{start.disabled=!node('native').checked};
  start.onclick=()=>{
   if(review!==r||start.disabled||live||!box.isConnected||dialog.open)return;
   const limit=Number(node('limit').value);
   if(!Number.isSafeInteger(limit)||limit<6||limit>15||p.native&&!node('native').checked||
      r.key!==plan()?.key||message.value.trim()!==q||extras()||responding||isPreparing()||window.MeritWork?.busy(r.run)){
    clearReview();resize();return notify('The draft or team changed. Review again.');
   }
   start.disabled=true;clearReview();selected=null;
   return launch({...p,goal,limit,draft:q});
  };
  resize();
  (p.native?node('native'):start).focus({preventScroll:true});
 }

 const eventsFor=r=>({run:r.run,id:r.id});
 const visible=r=>r.run===rid()&&state.epoch===r.epoch&&current.epoch===r.epoch;
 function draw(r){
  if(!visible(r))return;
  resize();entries();
  if(tab==='all')window.MeritChat.follow();
 }
 function adopt(r,v){
  if(v?.id!==r.id||!Number.isSafeInteger(v.version)||!Array.isArray(v.messages)||
     !Number.isSafeInteger(v.calls)||v.calls<0||v.calls>r.limit||v.limit!==r.limit||
     !['active','candidate','unresolved','stopped'].includes(v.state)||
     v.state==='active'&&(!person(r,v.speaker)||v.calls>=v.limit&&!v.pending))
   throw Error('Unexpected discussion update.');
  if(r.view&&v.version<=r.view.version)return;
  r.view=v;
 }
 async function cancel(r){
  if(!r.id||r.stopping)return r.stopping;
  r.stopping=api('discussion',{op:'stop',...eventsFor(r)}).then(v=>adopt(r,v))
   .catch(()=>{r.issue='Stop could not be confirmed. Check Usage before trying again.'});
  return r.stopping;
 }
 function stop(r,issue=''){
  if(!r||r.cancelled)return;
  r.cancelled=true;r.issue=issue;
  controls();return cancel(r);
 }
 async function interject(r,text,preview){
  if(r.cancelled||r.sending||r.view?.state!=='active')return;
  if(restricted(text,r))return notify('Open floor shares follow-ups with everyone. Use a separate chat to address a smaller audience.');
  if(preview)return notify('Everyone in this discussion can read your message. Press Enter to share it.');
  if(size(text)>600||extras()||r.view.messages.filter(m=>m.kind==='INTERJECT').length>=6)
   return notify('Use up to six text follow-ups, each up to 600 characters.');
  if(r.key!==plan()?.key)return stop(r,'The team changed.');
  r.sending=true;controls();
  try{
   const v=await api('discussion',{op:'interject',...eventsFor(r),text,nonce:crypto.randomUUID()});
   if(live!==r||r.cancelled)return;
   adopt(r,v);
   if(visible(r)&&message.value.trim()===text){message.value='';drafts.delete(r.run)}
  }catch(e){
   if(live===r&&!r.cancelled)stop(r,'Follow-up could not be confirmed. '+e.message);
  }finally{r.sending=false;if(live===r)draw(r)}
 }
 async function launch(r){
  live=r;tab='all';
  message.value='';drafts.delete(r.run);draw(r);message.focus();
  try{
   const v=await api('discussion',{op:'circle',run:r.run,goal:r.goal,seats:r.people.map(p=>p.id),
    efforts:r.efforts,native:r.native,limit:r.limit,epoch:r.epoch});
   if(!v?.id)throw Error('No discussion receipt.');
   r.id=v.id;adopt(r,v);
   while(!r.cancelled&&r.view.state==='active'){
    checkRoom();if(r.cancelled)break;
    draw(r);
    const after=r.view.calls;
    const result=await api('discussion',{op:'step',...eventsFor(r),after});
    if(r.cancelled)break;
    adopt(r,result);
    if(r.view.calls<=after&&r.view.state==='active')throw Error('No new turn was confirmed.');
    checkRoom();if(r.cancelled)break;
    const saved=await readChat(r.run,current);
    checkRoom();if(r.cancelled)break;
    if(saved.epoch!==r.epoch||!verified(window.MeritChat.collect(saved.events),r,r.view))
     throw Error('A saved reply could not be confirmed. Check the original calls.');
    current=saved;
   }
  }catch(e){
   if(!r.cancelled)stop(r,e.message);
  }finally{
   if(r.cancelled){
    await cancel(r);
    if(visible(r)&&r.id)try{
     const saved=await readChat(r.run);
     if(visible(r)&&saved.epoch===r.epoch)current=saved;
    }catch{r.issue='Check your chat for the last saved reply.'}
   }
   live=null;
   if(visible(r)){
    if(!r.id&&!message.value)message.value=r.draft;
    // A follow-up being typed when the discussion closes is still a draft.
    // Never let a late Enter dispatch it to the default route without review.
    if(message.value.trim())selected=r.run;
    draw(r);
    if(r.issue)notify(r.issue);
    else if(r.cancelled)notify('Stopped. No more turns will be requested.');
   }
   refresh(true);
  }
 }

 // Only collapse a confirmed request/reply pair. If attribution is lost,
 // the ordinary timeline still shows the unmodified journal records.
 function verified(ix,r,v){
  const seen=new Set();
  for(const m of v.messages){
   if(m.speaker==='user')continue;
   const t=ix.turns.get(m.seq),who=person(r,m.speaker);
   if(!who||!t?.prompt||t.audit||ix.receipts.get(m.seq)?.truncated||seen.has(m.seq)||
      t.parts.some(e=>e.providerId!==who.id)||t.prompt.providerId!==who.id||
      !v.seqs.includes(m.seq))return false;
   seen.add(m.seq);
   const text=t.body.trim();
   const fence=/^\x60{3}(?:json)?\s*\n([\s\S]*?)\n\x60{3}$/i.exec(text);
   try{
    const raw=(fence?fence[1]:text).replace(/\r\n/g,'\n');
    const lines=raw.split('\n');
    if(lines.length===2&&lines[0]===m.kind+' '+m.recipient+' '+m.parent&&lines[1].trim()===m.text)continue;
    const a=JSON.parse(raw);
    if(a.kind!==m.kind||a.to!==m.recipient||a.parent!==m.parent||a.text.trim()!==m.text)return false;
   }catch{return false}
  }
  return true;
 }
 function receipt(t){
  const id=t.parts[0].seq;
  const refs=[...t.prompt.ids,...t.parts.slice(1).map(p=>p.seq)];
  return '<details class="inline-prompt" id="circle-call-'+id+'"><summary>Call #'+t.seq+' \u00b7 Prompt and raw reply</summary>'+
   refs.map(n=>'<span id="entry-'+n+'" tabindex="-1"></span>').join('')+
   '<pre class="quoted">'+esc(t.prompt.body)+'</pre><pre class="quoted">'+esc(t.body)+'</pre>'+
   '<button data-read="'+t.seq+'">Inspect call</button></details>';
 }
 const verbs={ASK:'Question',ANSWER:'Answer',DELEGATE:'Request',RESULT:'Result',PROPOSE:'Proposal',AGREE:'Agreed',OBJECT:'Objection',PASS:'Passed'};
 function article(ix,ui,r,v,m){
  if(m.speaker==='user')return '<article class="user"><small>You \u00b7 '+(m.kind==='GOAL'?'Open floor':'To everyone')+' #'+m.number+
   '</small><p class="text" dir="auto">'+esc(m.text)+'</p></article>';
  const t=ix.turns.get(m.seq),p=person(r,m.speaker),parent=v.messages.find(x=>x.number===m.parent);
  const tag=['#'+m.number,verbs[m.kind],'to '+name(r,m.recipient),parent&&'reply to '+name(r,parent.speaker)+' #'+m.parent,
     v.waiting.includes(m.number)&&(v.state==='active'?'Waiting':'Unanswered')].filter(Boolean).join(' \u00b7 ');
  return '<article class="m-answer" id="entry-'+t.parts[0].seq+'" tabindex="-1"><div class="row m-head">'+ui.mark(p)+
   '<h3>'+esc(p.name)+'</h3><small>'+esc(tag)+'</small><time>'+esc(date(t.parts[0].created,true))+'</time></div>'+
   ui.renderText(m.text)+receipt(t)+'</article>';
 }
 function cards(ix,ui,grouped){
  const extra=[];
  const views=new Map((current?.circles||[]).map(v=>[v.id,v]));
  if(live&&visible(live)&&live.view&&!(views.get(live.id)?.version>live.view.version))views.set(live.id,live.view);
  for(const v of views.values()){
   const r=live?.id===v.id?live:{people:v.seats.map((id,i)=>({...state.providers.find(p=>p.id===id),id,name:v.names[i]}))};
   if(!verified(ix,r,v))continue;
   const calls=v.seqs.map(seq=>ix.turns.get(seq));
   if(calls.some(t=>!t?.prompt||grouped.has(t.prompt.seq)))continue;
   const shown=new Set(v.messages.map(m=>m.seq));
   const rows=v.messages.map(m=>article(ix,ui,r,v,m));
   for(const t of calls){
    for(const seq of t.prompt.ids)grouped.set(seq,'');
    for(const e of t.parts)grouped.set(e.seq,'');
    if(!shown.has(t.seq))rows.push('<article class="m-transfer" id="entry-'+t.parts[0].seq+'" tabindex="-1"><small>'+
     esc((t.audit?'Late reply':t.client)+' \u00b7 Kept for review, excluded from the discussion')+'</small>'+receipt(t)+'</article>');
   }
   const pending=r===live&&v.state==='active';
   const status=pending?'':v.state==='candidate'&&!v.waiting.length&&v.proposal?
    'Everyone agreed on proposal #'+v.proposal:v.state==='stopped'?'Discussion stopped':v.state==='active'?
    'Interrupted. This discussion will not resume automatically.':'Unresolved';
   if(status||v.notice)rows.push('<p class="circle-result" role="status">'+esc([status,v.reason,v.notice].filter(Boolean).join(' \u00b7 '))+'</p>');
   if(calls.length)grouped.set(calls[0].prompt.seq,rows);
   else extra.push(...rows);
  }
  return extra;
 }
 window.MeritCircle=Object.freeze({handles,request,checkRoom,busy,controls,cards});
})();
