'use strict';
// Preserve the native destination as the single source of routing choices.
// Names, labels and capabilities come from this session, never from free text.
(() => {
 const families=[
   ['ChatGPT','chat',['chatgpt','openai','codex']],
   ['Claude','star',['claude','anthropic']],
   ['Gemini','diamond',['gemini','agy']],
   ['Harness Link','arrow',['hermes']],
   ['Vagabonds','branch',[]]
 ];
 const actions=[
   ['pair','Two-model review','branch'],['lookup','Search library','book'],
   ['note','Save note','memo'],['brief','Prepare a brief','arrow']
 ];
 const tag=mode=>mode==='glass'?'Glass House':mode==='archive'?'Imported archive':'Handpicked';
 const scope=()=>state?.rooms?.[rid()]||current?.room||null;
 const available=(people,room)=>{
   if(!room)return people;
   const allowed=new Set(room.mode==='archive'?[]:room.members);
   return people.filter(p=>allowed.has(p.id));
 };
 const members=()=>available(state?.providers||[],scope());
 const family=p=>families.find(([, ,kinds])=>kinds.includes(p.provider))||families.at(-1);
 const destinationsNow=()=>new Set(Array.from(destination.options).filter(o=>!o.disabled).map(o=>o.value));
 const countText=n=>n+' model'+(n===1?'':'s');
 const cap=text=>text[0]?.toUpperCase()+text.slice(1);
 function pretty(p){
   const m=p.model;
   if(p.provider==='hermes')return !m||m==='default'?'Hermes':'Hermes · '+m;
   if(p.provider==='codex')return !m||m==='default'?'Codex':'Codex · '+m;
   if(p.provider==='agy'&&(!m||m==='default'))return 'Antigravity';
   if(p.provider==='claude'&&['opus','sonnet','haiku','fable'].includes(m))return 'Claude '+cap(m)+' (alias)';
   if(!m||m==='default')return p.name;
   if(/^gemini-[a-z]+(?:-[a-z]+)*$/.test(m))return m.split('-').map(cap).join(' ');
   const claude=/^claude-(opus|sonnet|haiku)-(\d+)-(\d+)$/.exec(m);
   if(claude)return 'Claude '+cap(claude[1])+' '+claude[2]+'.'+claude[3];
   const version=/^(gpt|gemini)-([\d.]+)-([a-z]+(?:-[a-z]+)*)$/.exec(m);
   if(version)return (version[1]==='gpt'?'GPT-':'Gemini ')+version[2]+' '+version[3].split('-').map(cap).join(' ');
   return m;
 }
 const access=p=>p.access==='api'?'Metered API':p.provider==='claude'?'Claude Code':
   p.provider==='agy'?'Antigravity':p.provider==='hermes'?'Harness Link':
   p.access==='agent'?'Native agent':p.access==='plan'?'Subscription':p.access==='local'?'Local':accessLabel(p);
 const display=p=>pretty(p)+(p.access==='api'?' · API':'');
 const effort=id=>typeof effortFor==='function'?effortFor(id):'default';
 const level=v=>v==='xhigh'?'Extra high':cap(v);
 function mark(p){
   const f=family(p);
   return '<span class="mp-mark mp-tone-'+families.indexOf(f)+'" aria-hidden="true">'+icon(f[1])+'</span>';
 }
 function item(key,ic,label,note='',active=false){
   return '<button type="button" class="mp-link" data-pick="'+key+'"'+(active?' aria-pressed="true"':'')+'>'+
     icon(ic)+'<span>'+esc(label)+'</span>'+(note?'<small>'+esc(note)+'</small>':'')+'</button>';
 }
 function panel(label,lead,content,note='',expanded=false){
   return '<details class="mp-panel"'+(expanded?' open':'')+'><summary>'+lead+'<b>'+esc(label)+'</b><small>'+
     esc(note)+'</small><i aria-hidden="true"></i></summary>'+content+'</details>';
 }
 function details(p){
   const alias=p.model==='default'||(p.provider==='claude'&&['opus','sonnet','haiku','fable'].includes(p.model));
   const last=alias&&p.last?.actual&&p.last.actual!=='unknown'?' · Last: '+p.last.actual:'';
   return '<span class="mp-name"><strong>'+esc(pretty(p))+'</strong><small>'+
     esc(access(p)+(p.access==='agent'&&p.model==='default'?' · Provider default':'')+last)+'</small></span>';
 }
 function effortField(p,i){
   if(!p.efforts||p.efforts.length<2)return '<small class="mp-fixed" title="This connection sets its own effort">Default only</small>';
   const value=effort(p.id);
   return '<select class="mp-level" aria-label="Effort for '+esc(pretty(p)+' · '+access(p))+'" data-effort="'+i+'">'+
     p.efforts.map(v=>'<option value="'+esc(v)+'"'+(value===v?' selected':'')+'>'+esc(level(v))+'</option>').join('')+'</select>';
 }
 function groups(people,selected,multiple=false,flat=false){
   function row(p,i){
     const chosen=selected.has(p.id),title=' title="'+esc(p.name)+'"';
     const inside=(flat?mark(p):'')+details(p);
     const levelNow=effort(p.id);
     const badge=levelNow==='default'?'':'<small class="mp-value">'+esc(level(levelNow))+'</small>';
     const choice=multiple?
       '<label class="mp-model"'+title+'><input type="checkbox" data-member="'+i+'"'+(chosen?' checked':'')+'>'+inside+'</label>':
       '<button type="button" class="mp-model"'+title+' data-choice="'+i+'" aria-pressed="'+chosen+'">'+inside+badge+
        (chosen?'<span class="mp-check" aria-hidden="true">✓</span>':'')+'</button>';
     return '<div class="mp-row" data-index="'+i+'">'+choice+(multiple?effortField(p,i):'')+'</div>';
   }
   if(flat)return people.map(row).join('');
   const byFamily=new Map(families.map(f=>[f,[]]));
   people.forEach((p,i)=>byFamily.get(family(p)).push({p,i}));
   return families.map(f=>{
     const group=byFamily.get(f);
     if(!group.length)return '';
     const n=group.filter(({p})=>selected.has(p.id)).length;
     return panel(f[0],mark(group[0].p),group.map(({p,i})=>row(p,i)).join(''),
       n?(multiple?n+' selected':'Current'):countText(group.length),people.length<=3);
   }).join('');
 }
 function disabledText(room){
   const missing=room?.unavailable||[];
   return missing.length?'<p class="mp-missing">Unavailable · '+esc(missing.join(', '))+'</p>':'';
 }
 function searchBox(people){
   return people.length<7?'':'<label class="mp-find">'+icon('find')+
     '<input id="mp-query" aria-label="Filter models" type="search" placeholder="Find a model or version" maxlength="80" autocomplete="off"></label>';
 }
 function enableFilter(people,box){
   const input=$('mp-query');
   if(!input)return;
   const normalize=s=>s.toLowerCase().replace(/[-_.·]+/g,' ');
   const keys=people.map(p=>normalize([family(p)[0],pretty(p),p.name,p.model,access(p)].join(' ')));
   const rows=Array.from(box.querySelectorAll('[data-index]'));
   const panels=Array.from(box.querySelectorAll('details'));
   let saved=null;
   input.onkeydown=e=>{
     if(e.key==='Enter'){
       e.preventDefault();
       const row=rows.find(x=>!x.hidden);
       row?.querySelector('button,input:not(:disabled),select')?.focus();
     }
   };
   input.oninput=()=>{
     const q=normalize(input.value).trim();
     const tokens=q?q.split(/\s+/):[];
     if(q&&!saved)saved=panels.map(d=>d.open);
     for(const row of rows)row.hidden=!tokens.every(token=>keys[Number(row.dataset.index)].includes(token));
     panels.forEach((d,i)=>{
       d.hidden=!!q&&!d.querySelector('[data-index]:not([hidden])');
       d.open=q?!d.hidden:saved?.[i]??d.open;
     });
     if(!q)saved=null;
     $('mp-empty').hidden=!q||rows.some(x=>!x.hidden);
     box.scrollTop=0;
   };
 }
 const noMatches='<p class="mp-empty" id="mp-empty" hidden>No matching models</p>';
 const canAssign=()=>destinationsNow().has('team')&&typeof window.MeritTeam?.assign==='function';
 function open(){
   if(!state||responding)return;
   const room=scope(),enabled=destinationsNow();
   const people=members().filter(p=>enabled.has('ask:'+p.id));
   const active=destination.value;
   const rows=(room?.project?item('project','folder','Open project chats'):'')+
     actions.filter(([v])=>enabled.has(v)).map(([v,label,ic])=>item(v,ic,label,'',v===active)).join('');
   const title=room?.mode==='archive'?'Imported archive':room?'Address a participant':'Choose a model';
   const intro=room?.mode==='archive'?'Imported chats are read-only for models.':
     room?[room.project_name,tag(room.mode),countText(people.length)].filter(Boolean).join(' · '):
     '';
   const team=enabled.has('team')?item('team','branch','Auto route','',active==='team'):'';
   const everyone=room&&people.length>1?item('everyone','chat','Ask everyone','One independent reply each')+item('discuss','branch','Discuss together','Share replies · Two calls each'):'';
   const assign=canAssign()?item('assign','tune','Assign roles'):'';
   const list=groups(people,new Set([active.slice(4)]),false,!!room&&people.length<=6);
   const hermes=enabled.has('hermes')&&!people.some(p=>p.provider==='hermes')?
     panel('Harness Link',icon('arrow'),item('hermes','memo','Hermes','Manual handoff')):'';
   const createLink=state.rooms?item('create','plus',room?'New chat with different members':'Choose participants',room?'Starts empty':''):'';
   modal(title,'<div id="mp-chooser" class="mp-view">'+(intro?'<p>'+esc(intro)+'</p>':'')+disabledText(room)+
     (team?'<div class="mp-auto">'+team+assign+'</div>':'')+everyone+searchBox(people)+
     '<div id="mp-list" class="mp-list">'+list+hermes+noMatches+'</div>'+
     '<div class="mp-extras">'+(rows?panel('Actions',icon('plus'),rows):'')+createLink+
     ((!people.length||room?.unavailable?.length)&&!state.phone&&state.desktop?item('connect','tune','Manage connections'):'')+'</div></div>');
   enableFilter(people,$('mp-list'));
   $('mp-chooser').onclick=guard(e=>{
     const b=e.target.closest('[data-pick],[data-choice]');
     if(!b||busy)return;
     const key=b.dataset.pick;
     if(key==='create')return setup({fromComposer:!current,fromChat:!!room&&room.mode!=='archive'});
     if(key==='project')return openProject();
     if(key==='connect')return connectHelp();
     if(key==='everyone'||key==='discuss'){
       const draft=(key==='discuss'?'@everyone discuss ':'@everyone ')+message.value.replace(/^(?:@(?:everyone|all)\b\s*(?:(?:debate|discuss)\b\s*)?|\/(?:all|everyone|debate)\b\s*)/i,'');
       if(draft.length>3200)throw Error('Shorten your draft to add @everyone.');
       if(enabled.has('team')&&destination.value!=='team')setDest('team');
       else if(!destination.value.startsWith('ask:')&&destination.value!=='team')setDest('ask:'+people[0].id);
       dialog.close();message.value=draft;resize();message.focus();return;
     }
     if(key==='assign'&&canAssign())return window.MeritTeam.assign();
     const p=people[Number(b.dataset.choice)];
     const next=key||(p&&'ask:'+p.id);
     if(!destinationsNow().has(next)||(p&&!members().some(x=>x.id===p.id)))throw Error('This choice is no longer available.');
     setDest(next);
   });
 }
 function effortTable(people){
   return people.map((p,i)=>'<div class="mp-row" data-index="'+i+'">'+mark(p)+details(p)+effortField(p,i)+'</div>').join('');
 }
 function collect(box,people,allow){
   const values=[];
   for(const field of box.querySelectorAll('[data-effort]')){
     const p=people[Number(field.dataset.effort)];
     if(!p||!allow.has(p.id))continue;
     if(!p.efforts.includes(field.value))throw Error('Choose an effort supported by this model.');
     if(field.value!==effort(p.id))values.push([p.id,field.value]);
   }
   return values;
 }
 function apply(values){
   for(const [id,value] of values)saveEffort(id,value);
 }
 function editEffort(){
   if(!state||responding)return;
   const value=destination.value;
   const people=members().filter(p=>!value.startsWith('ask:')||p.id===value.slice(4));
   if(!people.length)return;
   const assign=canAssign()?item('assign','branch','Apply and assign roles'):'';
   const applyHere=()=>{
     const active=new Set(members().map(p=>p.id));
     if(people.some(p=>!active.has(p.id)))throw Error('Participants changed. Reopen effort settings.');
     apply(collect($('mp-levels'),people,active));
     resize();
   };
   modal('Model effort','<div class="mp-view">'+
     searchBox(people)+'<div id="mp-levels" class="mp-list">'+effortTable(people)+noMatches+'</div>'+
     (assign?'<div id="mp-assign">'+assign+'</div>':'')+'</div>','Apply',()=>{
       applyHere();dialog.close();message.focus();
     });
   enableFilter(people,$('mp-levels'));
   if(assign)$('mp-assign').onclick=guard(()=>{if(!busy&&canAssign()){applyHere();window.MeritTeam.assign()}});
 }

 function projectList(title,options,description,kind,people=[]){
   const rows=options.filter(Boolean);
   menu(title,rows,description);
   const list=$('list');
   if(!list)return;
   list.classList.add('mp-project-list');
   if(people.length>4){
     const names=people.map(p=>'<div class="mp-row">'+mark(p)+details(p)+'</div>').join('');
     list.insertAdjacentHTML('beforebegin','<div class="mp-roster">'+panel('Participants',icon('chat'),names,countText(people.length))+'</div>');
   }
   if(rows.length<7)return;
   list.insertAdjacentHTML('beforebegin','<label class="mp-find">'+icon('find')+'<input id="mp-locate" type="search" autocomplete="off" maxlength="80" placeholder="Find '+kind+'" aria-label="Find '+kind+'"></label>');
   const search=$('mp-locate');
   search.oninput=()=>{
     const query=search.value.trim().toLowerCase();
     for(const b of list.querySelectorAll('[data-item]')){
       const row=rows[Number(b.dataset.item)];
       b.hidden=row.ic!=='plus'&&!row.label.toLowerCase().includes(query);
     }
   };
   search.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();list.querySelector('[data-item]:not([hidden])')?.focus()}};
 }
 function openProject(project=state?.projects?.find(p=>p.id===scope()?.project)){
   if(responding)return;
   if(!project)return projects();
   const people=available(state.providers,project);
   const chats=state.runs.filter(r=>state.rooms?.[r.id]?.project===project.id);
   const options=[
     people.length&&cmd('New chat in project','plus',()=>setup({project}),'Keep these participants'),
     ...chats.map(r=>cmd(r.title,'chat',exitTo(()=>select(r.id)),date(r.created))),
     cmd('All projects','folder',projects)
   ];
   const names=people.length>4?countText(people.length):people.map(display).join(', ');
   projectList(project.name,options,tag(project.mode)+' · '+(names||'No members available')+
     (project.unavailable?.length?' · Unavailable · '+project.unavailable.join(', '):''),'chats',people);
 }
 function projects(){
   if(!state?.rooms||responding)return;
   if(innerWidth<=850)nav(false);
   const counts=new Map();
   for(const r of state.runs){
     const key=state.rooms[r.id]?.project;
     if(key)counts.set(key,(counts.get(key)||0)+1);
   }
   projectList('Projects',[cmd('New project','plus',()=>setup({newProject:true}),'Choose who can share context across chats'),
     ...(state.projects||[]).map(project=>{
       const n=counts.get(project.id)||0;
       return cmd(project.name,'folder',()=>openProject(project),
         [tag(project.mode),countText(project.members.length),n+' chat'+(n===1?'':'s')].join(' · '));
     })],'','projects');
 }
 async function create(payload,draft,values){
   const result=await api('room',payload);
   apply(values);
   dialog.close();
   state=await api('state');
   await select(result.run);
   if(rid()!==result.run)return;
   if(draft&&!message.value){message.value=draft;resize()}
   message.focus();
 }
 function setup({newProject=false,project=null,fromComposer=false,fromChat=false}={}){
   if(!state?.rooms||responding)return;
   if(innerWidth<=850)nav(false);
   const people=available(state.providers,project);
   const draft=fromComposer&&!current?message.value:'';
   const seed=fromComposer&&destination.value.startsWith('ask:')?
     people.find(p=>p.id===destination.value.slice(4)&&p.access!=='api'):null;
   const initial=new Set(fromChat?members().map(p=>p.id):seed?[seed.id]:[]);
   const title=newProject?'New project':project?'New chat in '+project.name:'New chat';
   const head=newProject?'<input aria-label="Project name" autofocus required maxlength="100" name="projectName" placeholder="Project name">':
     '<input aria-label="Chat title" name="chatTitle" maxlength="140" placeholder="Chat title (optional)">';
   const tabs='<div class="mp-segments" role="group" aria-label="Who has access?">'+
     '<button type="button" id="mp-select" aria-pressed="true">'+icon('chat')+'Handpicked</button>'+
     '<button type="button" id="mp-glass" aria-pressed="false">'+icon('diamond')+'Glass House</button></div>';
   const group=project?'<p>'+esc(tag(project.mode))+' · Project participants stay the same.</p>'+disabledText(project):
      tabs+'<p id="mp-description"></p>';
   const fallback=!newProject&&!project?'<button class="link" id="mp-plain" type="button">Choose later</button>':'';
   const empty=people.length?'':'<p>No models available. Check your connections.</p>';
   const scopeNotice=newProject||project?'<small>Confirmed exchanges may appear as context in other project chats.</small>':'';
   let glass=false;
   const choices=()=>Array.from($('mp-people').querySelectorAll('input[data-member]'));
   const selected=()=>project||glass?people:choices().filter(el=>el.checked).map(el=>people[Number(el.dataset.member)]);
   const list=project?effortTable(people):groups(people,initial,true);
   modal(title,'<div class="mp-view" id="mp-setup">'+head+group+empty+searchBox(people)+
     '<div id="mp-people" class="mp-list">'+list+noMatches+'</div>'+
     '<div class="mp-bottom"><div id="mp-summary" aria-live="polite"></div>'+fallback+'</div>'+scopeNotice+
     (draft?'<small>Only unsent text carries over. Reattach any references.</small>':'')+
     (fromChat?'<small>Only your selection carries over. Chat history stays in the original chat.</small>':'')+'</div>',
     newProject?'Create project':'Start chat',async form=>{
       const picked=selected();
       const ids=picked.map(p=>p.id);
       if(!ids.length)throw Error('Choose a model to start.');
       const input=project?{project:project.id}:{mode:glass?'glass':'selected',members:ids};
       if(newProject){
         input.project_name=form.projectName.trim();
         if(!input.project_name)throw Error('Enter a name for this project.');
         input.title=input.project_name;
       }else input.title=form.chatTitle.trim()||'New chat';
       const values=collect($('mp-people'),people,new Set(ids));
       await create(input,draft,values);
     });
   enableFilter(people,$('mp-people'));
   function update(){
     const picked=selected(),summary=$('mp-summary');
     $('submit').disabled=!picked.length;
     const paid=picked.filter(p=>p.access==='api').length;
     const info=paid?' · '+paid+' metered':'';
     summary.textContent=picked.length?
       (picked.length<=2?picked.map(display).join(', '):countText(picked.length)+' selected')+info:
       'Choose at least one model';
     summary.title=picked.map(display).join(', ');
     if(project)return;
     for(const d of $('mp-people').querySelectorAll('details')){
       const options=Array.from(d.querySelectorAll('input'));
       const n=glass?options.length:options.filter(x=>x.checked).length;
       d.querySelector('summary small').textContent=n?n+' selected':countText(options.length);
       d.classList.toggle('mp-has',!!n);
     }
   }
   function mode(all){
     glass=all;
     $('mp-select').setAttribute('aria-pressed',String(!all));
     $('mp-glass').setAttribute('aria-pressed',String(all));
     $('mp-description').textContent=all?
       'All listed models can receive context. Only those called use quota. New connections stay outside.':
       'Only selected models can receive context.';
     for(const input of choices()){
       if(all&&!input.disabled){input.dataset.prior=String(input.checked);input.checked=true}
       if(!all&&input.disabled)input.checked=input.dataset.prior==='true';
       input.disabled=all;
     }
     update();
   }
   if(!project){
     $('mp-select').onclick=()=>mode(false);
     $('mp-glass').onclick=()=>mode(true);
     $('mp-people').onchange=update;
     mode(false);
   }else update();
   if($('mp-plain'))$('mp-plain').onclick=guard(exitTo(()=>select(null)));
 }
 function sync(){
   if(!state||!destination.options)return;
   let trigger=$('mp-trigger'),effortButton=$('mp-effort');
   if(!trigger){
     trigger=document.createElement('button');
     trigger.type='button';trigger.id='mp-trigger';trigger.setAttribute('aria-haspopup','dialog');
     trigger.innerHTML='<span></span><i aria-hidden="true"></i>';
     trigger.onclick=guard(open);destination.before(trigger);
     destination.hidden=true;
   }
   if(!effortButton){
     effortButton=document.createElement('button');
     effortButton.type='button';effortButton.id='mp-effort';effortButton.setAttribute('aria-haspopup','dialog');
     effortButton.onclick=guard(editEffort);
     destination.before(effortButton);
   }
   if(state.rooms&&!$('mp-projects')){
     const projectsBtn=document.createElement('button');
     projectsBtn.type='button';projectsBtn.id='mp-projects';projectsBtn.innerHTML=icon('folder')+'Projects';
     projectsBtn.onclick=guard(projects);
     $('search').after(projectsBtn);
   }
   const value=destination.value;
   const p=value.startsWith('ask:')&&state.providers.find(x=>x.id===value.slice(4));
   const label=p?display(p):
     value==='team'?(scope()?.mode==='glass'?'Glass House · Auto':'Auto · '+countText(scope()?.members?.length||0)):
     value==='hermes'?'Hermes · manual':destination.selectedOptions[0]?.text||'Choose a model';
   trigger.disabled=responding;
   if(trigger.firstElementChild.textContent!==label){
     trigger.firstElementChild.textContent=label;
     trigger.setAttribute('aria-label','Choose a model or action · '+label);
   }
   trigger.title=p?p.name+' · '+access(p):label;
   effortButton.hidden=!p&&value!=='team'&&value!=='pair';
   effortButton.disabled=responding;
   if(!effortButton.hidden){
     const valueLabel=p?level(effort(p.id)):'Effort';
     if(valueLabel!==effortButton.dataset.level){
       effortButton.dataset.level=valueLabel;
       effortButton.innerHTML=icon('tune')+'<span>'+esc(valueLabel)+'</span>';
       effortButton.title=p?'Model effort · '+valueLabel:'Set effort per model';
       effortButton.setAttribute('aria-label',effortButton.title);
     }
   }
 }
 window.MeritPicker=Object.freeze({sync,open,start:opts=>setup(opts),fork:()=>setup({fromChat:true}),projects,openProject,members,efforts:editEffort,display});
 sync();
})();
