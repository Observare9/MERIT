'use strict';
// This file runs after app.js, only on desktop and authorized companion sessions.
const efforts=new Map(), jobs=new Map(), failures=new Set();
const byID=id=>state.providers.find(p=>p.id===id);
function effortFor(id){
 const p=byID(id),e=efforts.get(id);
 return p?.efforts?.includes(e)?e:'default';
}
function saveEffort(id,value){if(byID(id)?.efforts.includes(value))efforts.set(id,value)}
function effortPicker(id){
 const p=byID(id);if(!p)return '';
 return '<label>'+(p.provider==='ollama'?'Thinking':'Requested effort')+'<select id="effort-pick">'+
 (p.efforts||['default']).map(v=>'<option '+(v===effortFor(id)?'selected ':'')+'value="'+esc(v)+'">'+esc(v==='default'?'Provider default':v)+'</option>').join('')+
 '</select></label>';
}
function updateFleet(){
 $('archive').hidden=!!state.phone;
}

// Run the same desktop send and receipt paths as a normal chat. No transcript,
// attachments or previous test answers ever enter a challenge.
window.MeritChecks=(()=>{
 const allowed=new Map([['chatgpt','plan'],['claude','plan'],['agy','agent'],['codex','agent'],['ollama','local']]);
 const eligible=p=>allowed.has(p.provider)&&allowed.get(p.provider)===p.access&&
   p.id.split(':')[0]===p.provider;
 const list=()=>state.desktop&&!state.phone?state.providers.filter(eligible):[];
 const title=p=>window.MeritPicker?.display(p)||p.name;
 let batch=null;
 const same=(r,q)=>r?.run===q.run&&r.provider===q.provider&&r.request_id===q.request_id&&
   Number.isSafeInteger(r.seq)&&r.seq>0&&typeof r.answer==='string';
 async function probe(p,run,code,call){
   const q={run,provider:p.id,request_id:'check-'+crypto.randomUUID(),return_reply:true,include_identity:true};
   const text='Reply with exactly '+code+' and nothing else. Do not use tools, files or external actions.';
   let r,why='';
   try{
     r=await call('consult',{...q,text,effort:'default',native_consent:p.access==='agent'});
   }catch(e){why=e.message||'No confirmation.'}
   // A dropped response can only trigger a read, never another send.
   let receipt;
   try{receipt=await call('receipt',q)}catch{}
   if(!r&&receipt?.state==='unknown'&&why.startsWith('Sign in to Claude Code'))return 'Sign-in required';
   if(!same(receipt,q)||receipt.state!=='saved'||(r&&(!same(r,q)||r.seq!==receipt.seq||r.answer!==receipt.answer)))
     return 'Unconfirmed'+(why?' · '+why:'');
   let name='unknown';
   try{
     const snap=await call('run?id='+encodeURIComponent(run)+'&after='+(receipt.seq-1));
     const actual=snap.events.find(e=>e.seq===receipt.seq)?.actual;
     if(typeof actual==='string'&&/^[A-Za-z0-9.:_ /-]{1,96}$/.test(actual))name=actual;
   }catch{}
   const alias=p.model==='default'||(p.provider==='claude'&&['opus','sonnet','fable','haiku'].includes(p.model));
   const mismatch=p.model&&!alias&&!['unknown','unreported'].includes(name)&&name!==p.model;
   return (receipt.answer.trim()!==code?'Wrong reply':mismatch?'Model mismatch':'Verified')+' · #'+receipt.seq+' · Reported: '+name;
 }
 function paint(b){
   const done=b.rows.filter(r=>r.done).length,ok=b.rows.filter(r=>r.status.startsWith('Verified')).length;
   const pending=b.rows.filter(r=>!r.done&&r.status==='Awaiting reply').length;
   const summary=done+' / '+b.rows.length+' complete · '+ok+' verified'+
     (b.stop?' · Queue stopped · '+pending+' in flight':'');
   const bar=$('check-bar');
   if(bar){
     bar.hidden=!b.active;
     $('check-view').textContent='Model tests · '+summary;
     $('check-view').onclick=()=>report(b);
     $('check-halt').hidden=b.stop;
     $('check-halt').onclick=()=>{b.stop=true;paint(b)};
   }
   if(!dialog.open||!b.node||$('check-status')!==b.node)return;
   b.node.textContent=summary;
   for(const [i,r] of b.rows.entries()){
     const cell=$('check-'+i);
     if(cell.textContent===r.status)continue;
     if(r.done&&!r.status.startsWith('Verified')&&!r.status.startsWith('Stopped'))cell.setAttribute('role','alert');
     cell.textContent=r.status;
   }
   $('check-stop').hidden=!b.active||b.stop;
   $('check-new').hidden=b.active;
 }
 function report(b){
   modal('Model checks','<div id="check-status" role="status"></div>'+
    '<small>'+esc(b.started)+' · Checks verify replies. Model names are provider-reported.</small>'+
    '<div class="check-list" tabindex="0" aria-label="Test results">'+b.rows.map(({p},i)=>'<div><span>'+esc(title(p))+'</span><small id="check-'+i+'"></small></div>').join('')+'</div>'+
    '<button type="button" class="btn" id="check-stop">Stop queued tests</button>'+
    '<button type="button" class="btn" id="check-new">New test</button>');
   b.node=$('check-status');
   $('check-stop').onclick=()=>{b.stop=true;paint(b)};
   $('check-new').onclick=()=>{if(!b.active)prepare()};
   paint(b);
 }
 async function execute(b,run,call,changed){
   const lanes=new Map();
   for(const r of b.rows){
     if(!lanes.has(r.p.provider))lanes.set(r.p.provider,[]);
     lanes.get(r.p.provider).push(r);
   }
   async function worker(){
     while(lanes.size){
       const [key,queue]=lanes.entries().next().value;
       lanes.delete(key);
       for(const r of queue){
         if(b.stop)r.status='Stopped before sending';
         else{
           r.status='Awaiting reply';changed(b);
           const start=performance.now();
           try{r.status=await probe(r.p,run,r.code,call)}
           catch{r.status='Unconfirmed'}
           r.status+=' · '+((performance.now()-start)/1000).toFixed(1)+'s';
         }
         r.done=true;changed(b);
       }
     }
   }
   await Promise.all(Array.from({length:Math.min(3,lanes.size)},worker));
   b.active=false;changed(b);
 }
 async function history(){
   const view=$('past-checks');
   const result=await api('model-checks',{});
   if(!dialog.open||view!==$('past-checks'))return;
   const lines=result.checks.map(x=>{
     const warn=!x.status.startsWith('Reply verified');
     return '<div><span>'+esc(x.route)+'</span><small'+(warn?' role="alert"':'')+'>'+esc(x.status)+
       (x.seq?' · #'+x.seq:'')+(x.actual?'<br>Reported: '+esc(x.actual):'')+'</small></div>';
   });
   const count=result.checks.filter(x=>x.status.startsWith('Reply verified')).length;
   modal('Last model check',lines.length?'<p>'+count+' / '+lines.length+' replies verified</p>'+
     '<small>Historical · Read only · '+esc(result.started||'')+'</small>'+
     '<div class="check-list" tabindex="0" aria-label="Saved results">'+lines.join('')+'</div>':'<p>No saved tests.</p>');
 }
 function prepare(){
   const people=list();
   const past='<button type="button" class="btn" id="past-checks">Last results</button>';
   if(!people.length){
     modal('Test models','<p>No eligible connections.</p>'+past);
     $('past-checks').onclick=guard(history);return;
   }
   const rows=people.map(p=>({p,code:'MERIT-'+crypto.randomUUID().slice(0,8).toUpperCase(),status:'Queued'}));
   modal('Test models',past+'<p>One code per selection. Uses plan allowance. No paid APIs or chat context.</p>'+
    '<p class="dim">Receipts go to a new local chat. Closing this panel leaves tests running.</p>'+
    '<details><summary>Test message</summary><p>Reply with exactly [code] and nothing else. Do not use tools, files or external actions.</p></details>'+
    '<div class="check-list">'+rows.map(({p,code},i)=>'<label><input type="checkbox" id="probe-'+i+'" checked> '+esc(title(p))+' <small>'+code+'</small></label>').join('')+'</div>'+
    (people.some(p=>p.access==='agent')?'<label class="check"><input type="checkbox" id="check-agents">Allow one check per selected native agent route. Its tools, permissions and history may apply.</label>':''),
    'Run selected',async()=>{
      if(batch?.active)throw Error('A check is in progress.');
      const selected=rows.filter((_,i)=>$('probe-'+i).checked);
      if(!selected.length)throw Error('Select a model.');
      if(selected.some(r=>r.p.access==='agent')&&!$('check-agents').checked)throw Error('Review native agent access first.');
      const live=(await api('roster')).providers;
      if(selected.some(({p})=>!live.some(q=>eligible(q)&&q.id===p.id&&q.model===p.model&&q.access===p.access)))
        throw Error('Models changed. Reopen Test models.');
      const result=await api('create',{title:'Model check · '+new Date().toLocaleString()});
      if(!result.run)throw Error('Could not create a test chat.');
      batch={rows:selected,active:true,stop:false,started:new Date().toLocaleString()};
      report(batch);
      void execute(batch,result.run,api,paint);
    });
   $('past-checks').onclick=guard(history);
 }
 return Object.freeze({open:()=>batch?report(batch):prepare(),active:()=>!!batch?.active,eligible,execute});
})();
function modelDirectory(){
 menu('Models',[...roomProviders().map(p=>cmd(p.name,'chat',()=>{
   modal(p.name,effortPicker(p.id)+'<p>'+esc(lastLine(p))+'</p>','Use this model',()=>{
    if(!roomProviders().some(x=>x.id===p.id))throw Error('This model is unavailable in the current chat.');
    saveEffort(p.id,$('effort-pick').value);setDest('ask:'+p.id)
   })
 },p.status+' · '+effortFor(p.id)+' · '+lastLine(p))),
 !state.phone&&cmd('Connections','plus',connectHelp,'ChatGPT, Claude Code, Antigravity and Codex'),
 textRoutes().length&&cmd('Voice room','chat',()=>room(),'Select recipients for a voice turn'),
 cmd('Search library','book',()=>setDest('lookup'),'Search on this computer without a model'),
 cmd('Prepare a handoff','arrow',()=>setDest('brief'),'Copy selected context to Hermes or another assistant')],
 'Configured models · Last confirmed replies');
}
function lastLine(p){
 return p.last?'Last reply · '+p.last.actual+' · effort '+p.last.effort+' requested, '+p.last.reported+' reported':'No confirmed reply from this connection yet.';
}
async function connectHelp(){
 if(!state.desktop||state.phone||!state.connection_mode){
  modal('Connections','<p>Open the updated Connect-Models.pyw on your PC to manage accounts. Use the new tab it opens. Your journal stays in the same folder.</p>');
  return;
 }
 const result=await api('connections',{action:'status'});
 connectionPanel(result);
}
async function isolationPanel(){
 const cfg=await api('isolation',{action:'list'});
 const name=k=>({codex:'Codex',claude:'Claude Code',local:'Local Ollama parser',gemini:'Direct Gemini parser'})[k];
 const rows=cfg.clients.map((r,i)=>'<section><div><strong>'+name(r.client)+'</strong><div class="dim">'+
   esc(r.model)+' · <span id="isolated-status-'+i+'">'+(r.passed?'Checked this session':'Unchecked')+'</span>'+
   (r.matched?'':' · No matching connection')+'</div></div>'+
   '<button type="button" class="btn" id="isolated-test-'+i+'">'+(r.passed?'Retest':'Check client')+'</button></section>').join('');
 modal('Isolation & model checks',
   '<p>Use sample text only. These checks use no account, personal chat or paid request.</p>'+
   '<div class="provider-list"><section><div><strong>Offline model checks</strong><div class="dim">'+
    cfg.models.map(r=>(r.family==='ollama'?'Local Ollama · ':r.family==='gemini'?'Gemini API · ':'Hosted DeepSeek · ')+esc(r.model)).join('<br>')+
    '</div></div><button class="btn" type="button" id="check-profiles">Run checks</button></section>'+
   (state.isolated_team?'<section><div><strong>Codex and Claude Code</strong><div class="dim">Look for requests to other models and retries after Stop. Uses ten temporary sandboxes. No permissions change.</div></div><button type="button" class="btn" id="audit-clients">Audit clients</button></section>':'')+
   (state.isolated_team?'<section><div><strong>Antigravity</strong><div class="dim">Check for extra model requests with fake text. Protected access stays off.</div></div><button type="button" class="btn" id="compare-agy">Compare modes</button></section>':'')+
   (state.isolated_team?'<section><div><strong>Reader delegation</strong><div class="dim">Try Codex and Claude Code with sample labels, early and late Stop, and a fresh approval. This offline check gives neither client live access.</div></div><button type="button" class="btn" id="check-delegation">Test handoff</button></section>':'')+
   rows+'</div><div id="isolation-result" role="status" aria-live="polite"></div>'+
   '<p class="dim">Each check uses a temporary Windows sandbox. For Ollama and direct Gemini it isolates reply processing. The model runs outside. A direct API needs its own connection and budget. Use Review before sending to choose protection.</p>'+
   '<p class="dim">For a standalone task, review a team route with two checked participants. Under Call limit, choose Protected assignment. The reviewer gets only the text you enter there. Signed-in Antigravity remains unavailable for protected tasks.</p>'+
   '<button type="button" class="btn" id="isolation-back">Back to Connections</button>');
 const status=$('isolation-result');
 async function run(data,i){
   if(status.dataset.busy)return;
   status.dataset.busy='1';
   const row=data.action==='check'?$('isolated-status-'+i):null;
   if(row)row.textContent='Checking…';
   status.textContent=data.action==='compare-agy'?'Comparing seven sample requests in temporary Windows sandboxes.':
     data.action==='check-delegation'?'Testing eight sample handoffs in temporary Windows sandboxes.':
     data.action==='audit-clients'?'Watching both clients through exit. This can take a minute.':
     data.action==='check'?'Checking the installed client in a temporary sandbox…':'Checking sample replies, Stop and restart…';
   try{
     status.scrollIntoView({block:'nearest'});
     const reply=await api('isolation',data);
     if(data.action==='check')state=await api('state');
     if(status!==$('isolation-result'))return;
     if(reply.delegation){
       const d=reply.delegation;
       status.textContent=d.cases+' offline handoff checks passed across Codex and Claude Code. Early Stop blocked delivery. Late Stop discarded the result. Windows matched both ends of '+
         d.observations.length+' completed local exchanges. The relay counted '+
         d.observations.reduce((n,item)=>n+item.request_bytes+item.response_bytes,0)+
         ' body bytes across those exchanges. Socket samples can miss brief traffic. Live permissions are unchanged.';
     }else if(reply.audit){
       const extra=reply.audit.some(r=>r.secondary||r.unexpected||r.play||r.other||r.listener);
       status.innerHTML='<strong>'+(extra?'Extra activity needs review.':'No extra model requests observed at the test receiver.')+'</strong>'+
         '<p>Single turns with sample text. Retries were refused. This does not grant access or capture every packet.</p>'+
         reply.audit.map(r=>'<p><strong>'+esc(name(r.client))+' / '+esc(r.case)+'</strong> &middot; '+esc(r.route)+
           ' &middot; Requests '+r.requests+' &middot; Other models '+r.secondary+' &middot; Full copies '+r.copied+
           ' &middot; Retries '+r.retries+' &middot; Unexpected requests '+r.unexpected+' &middot; Proxy attempts '+(r.play+r.other)+
           (r.listener?' &middot; Local listener':'')+(r.end&&!r.accepted?' &middot; Reported completion after cutoff, rejected':'')+'</p>').join('');
     }else if(reply.comparison){
       status.innerHTML='<strong>Antigravity stays outside protected mode.</strong>'+
         reply.comparison.map(r=>'<p>'+esc(r.mode==='desktop'?'Desktop ACP':r.mode==='acp'?'Default ACP':'Print')+' · '+esc(r.case)+
           ' · Play attempts '+r.play+' · Extra requests '+r.aux.length+' · Full prompt on Flash Lite '+r.aux.filter(a=>a[0]&&a[1]).length+
           ' · Local listener observed '+(r.listener?'yes':'no')+(r.end&&!r.accepted?' · Reported completion after cutoff, rejected':'')+'</p>').join('');
     }else if(reply.results){
       status.innerHTML=reply.results.map(r=>'<p><strong>'+esc(r.model)+'</strong> · '+Object.keys(r.cases).length+
         ' offline cases passed. Live access stays off.</p>').join('');
     }else{
       row.textContent='Checked this session';
       $('isolated-test-'+i).textContent='Retest';
       const seen=reply.observation;
       status.textContent=name(reply.client)+' verified the sample reply for '+reply.model+'. This check lasts until restart.'+
         (seen?.pipe_only?' The parser used pipes. Windows sampled its sockets '+seen.client_samples+' times and saw none. No model was contacted.':
          seen?.paired?' Windows matched both ends of the local connection. Socket samples from outside the sandbox included '+
           seen.client_samples+' for the client and '+seen.relay_samples+' for the relay. Brief activity can be missed.':'');
     }
   }catch(e){
     if(row){
       row.textContent='Unchecked';
       state.isolated_text={};
     }
     status.textContent=e.message||'Check incomplete.';
   }
   finally{delete status.dataset.busy;if(status.isConnected)status.scrollIntoView({block:'nearest'})}
 }
 if(state.isolated_team)$('check-delegation').onclick=()=>run({action:'check-delegation'});
 if(state.isolated_team)$('audit-clients').onclick=()=>run({action:'audit-clients'});
 if(state.isolated_team)$('compare-agy').onclick=()=>run({action:'compare-agy'});
 $('check-profiles').onclick=()=>run({action:'offline'});
 cfg.clients.forEach((r,i)=>{$('isolated-test-'+i).onclick=()=>run({action:'check',client:r.client,model:r.model},i)});
 $('isolation-back').onclick=guard(connectHelp);
}
function connectionPanel(c){
 const rows=[
  ['chatgpt','ChatGPT',c.saved?c.account||'Saved account':'Sign in with your ChatGPT plan',true],
  ['claude','Claude Code','Subscription',c.claude],
  ['agy','Antigravity',c.gemini_versions?.length?c.gemini_versions.length+' Gemini versions':'Gemini',c.agy],
  ['codex','Codex','ChatGPT account · native agent',c.codex]
 ];
 const modes=[['hybrid','Subscriptions and local models'],['plans','Subscriptions only'],['local','Local only']];
 if(c.api)modes.push(['custom','Include session API keys']);
 const enabled=id=>c.enabled.includes(id);
 const cached=!!(c.agy&&!enabled('agy')&&c.cached_gemini?.length);
 const choices={claude:c.menu?.claude||[],gemini:cached?c.cached_gemini:c.menu?.gemini||[]};
 const saved=!!(c.remembered?.claude?.length||c.remembered?.gemini?.length);
 const keep=c.remembered!=null&&!!(choices.claude.length||choices.gemini.length);
 const menuNote=c.remembered==null?'':'<section><strong>Model choices on this PC</strong>'+
   (saved?'<details><summary>Saved for updates</summary><p class="dim">'+esc([...c.remembered.claude,...c.remembered.gemini].join(', '))+'</p></details>':'')+
   (keep?'<button type="button" class="btn" id="remember-menu">'+(saved?'Update saved models':'Remember models')+'</button>':'')+
   (saved?' <button type="button" class="btn" id="forget-menu">Forget saved models</button>':'')+'</section>';
 modal('Connections','<label>Available in this session<select id="access-mode">'+modes.map(([k,label])=>
  '<option value="'+k+'" '+(k===c.mode?'selected':'')+'>'+label+'</option>').join('')+'</select></label>'+
  (current?.room?.unavailable?.length?'<p class="mp-missing">Missing from this chat · '+esc(current.room.unavailable.join(', '))+'</p>':'')+
  '<p class="dim">No automatic API fallback.</p>'+
  (state.isolated_text?'<button type="button" class="btn" id="open-isolation">Isolation &amp; model checks</button>':'')+
  '<div class="provider-list">'+rows.map(([id,name,desc,installed])=>{
   const isAgent=['agy','codex'].includes(id);
   const login=id==='chatgpt'?'Continue with ChatGPT':'Sign in';
   const button=(action,label)=>'<button type="button" class="btn" data-link="'+id+'" data-op="'+action+'">'+label+'</button>';
   const status=enabled(id)?c.mode==='local'?'Paused': 'Enabled':'';
   return '<section><div><strong>'+name+'</strong>'+(status?' <small>'+status+'</small>':'')+
    '<div class="dim">'+esc(installed?desc:'Supported native executable unavailable')+'</div></div>'+
    (installed?'<div class="provider-actions">'+(id==='agy'&&enabled(id)?button('catalog','Load Gemini versions'):'')+(enabled(id)?button('disable','Disable'):id!=='chatgpt'||c.saved?button('enable',isAgent?'Review access':'Use sign-in'):'')+
     (!enabled(id)||id==='chatgpt'?button('login',login):'')+'</div>':'')+'</section>';
  }).join('')+'</div>'+menuNote+
  '<p class="dim">Disable applies to this session. Native agents need approval each group turn. Direct chat approvals expire when you leave.</p>'+
  '<a class="source-link" href="https://chatgpt.com/settings/usage" target="_blank" rel="noopener noreferrer">Manage ChatGPT usage ↗</a>');
 if(state.isolated_text)$('open-isolation').onclick=guard(isolationPanel);
 const change=async data=>{
  const next=await api('connections',data);
  state=await api('state');destinations();connectionPanel(next);
 };
 if(keep)$('remember-menu').onclick=()=>modal('Remember models on this PC?',
   '<p>Save names only. Sign-ins, chats and sending permissions stay separate.</p>'+
   (choices.claude.length?'<p>Claude Code: '+esc(choices.claude.join(', '))+'</p>':'')+
   (choices.gemini.length?'<p>Antigravity: '+esc(choices.gemini.join(', '))+'</p>':'')+
   (cached?'<p>This also restores the previously loaded Gemini list in this window.</p>':'')+
   '<p>No message is sent. Native agents can use their own settings, tools and history when you approve a send.</p>',
   'Save model choices',()=>change({action:'remember_menu',menu:choices,include_cache:cached,native_consent:cached}));
 if(saved)$('forget-menu').onclick=()=>modal('Forget saved models?',
   '<p>Clear the shared list for future launches. Current sessions and local chat records stay unchanged.</p>',
   'Forget saved models',()=>change({action:'forget_menu'}));
 $('access-mode').onchange=()=>perform(async()=>{
  try{await change({action:'mode',mode:$('access-mode').value})}
  catch(e){$('access-mode').value=c.mode;throw e}
 });
 for(const button of $('fields').querySelectorAll('[data-link]'))button.onclick=()=>{
  if(busy)return;
  const {link:provider,op:action}=button.dataset, data={provider,action};
  const agent=['agy','codex'].includes(provider);
  if(action==='catalog')return modal('Load Gemini versions','<p>Read the Gemini versions available to your signed-in Antigravity CLI. This opens a native session without sending a prompt or conversation. Existing room membership stays fixed.</p>', 'Load versions',()=>change({...data,native_consent:true}));
  if(action==='disable'||(!agent&&action==='enable'))return perform(()=>change(data));
  const name=rows.find(row=>row[0]===provider)[1];
  const saved=provider==='agy'&&Array.isArray(c.cached_gemini)?c.cached_gemini:[];
  modal(name, (action==='login'?'<p>Finish sign-in in the official browser window. Return here when it completes. Keep your password and sign-in codes out of chat.</p>':'')+
   (agent?'<p>This agent runs on your PC. Its own settings, history, hooks and existing permissions can apply. MERIT declines new permission requests. Approve the first send, then optionally allow follow-ups in that chat.</p>'+
   (saved.length?'<label class="check"><input type="checkbox" name="restore" checked>Restore '+saved.length+' saved Gemini versions with the default</label><p class="dim">'+esc(saved.join(' · '))+'</p>':'')+
   '<label>Model ID (optional)<input name="model" maxlength="100" placeholder="Provider default" pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{0,99}"></label>'+
   '<label class="check"><input type="checkbox" name="consent" required>Enable this native agent for this session</label>':''),
   action==='login'?'Open sign-in':'Enable agent',values=>change({...data,model:values.model?.trim(),native_consent:!!values.consent,
    ...(values.restore?{restore_versions:true,versions:saved}:{})}));
  const restore=$('fields').querySelector('[name="restore"]');
  if(restore){
   const custom=$('fields').querySelector('[name="model"]');
   restore.onchange=()=>{custom.disabled=restore.checked;custom.closest('label').hidden=restore.checked};
   restore.onchange();
  }
 };
}
// Spoken name parser from the Gemini implementation, with punctuation-only turns rejected.
function voiceTarget(text,providers){
 const raw=String(text??'').trim(),low=raw.toLowerCase(),hits=[];
 for(const p of Array.isArray(providers)?providers:[]){
  const name=String(p?.voiceName??'').trim().toLowerCase();
  if(!name||!p?.id||!low.startsWith(name))continue;
  const m=raw.slice(name.length).match(/^(?:[,:] *| +)([\s\S]*)$/);
  if(m)hits.push({id:p.id,text:m[1].trim()});
 }
 return hits.length===1&&/[\p{L}\p{N}]/u.test(hits[0].text)?hits[0]:null;
}
function nameFor(p){
 if(p.provider==='ollama')return (p.model||'').split('/').at(-1).match(/^[a-z]+/i)?.[0]||p.model;
 return ({claude:'Claude',anthropic:'Claude',openai:'GPT',chatgpt:'ChatGPT',gemini:'Gemini'})[p.provider]||p.name;
}
// Freeze spoken names for the session. A disappearing model must never redirect
// an existing nickname to another account or provider.
function voiceNames(routes){
 const names=new Map(),seen=new Map(),families=new Map();
 for(const p of routes){
  const family=nameFor(p);
  families.set(family,(families.get(family)||0)+1);
 }
 for(const p of routes){
  let name=nameFor(p);
  if(families.get(name)>1){
   const m=/^(?:gpt|gemini)-([\d.]+)-([a-z]+)$/.exec(p.model||'');
   const c=/^claude-(opus|sonnet|haiku)-(\d+)-(\d+)$/.exec(p.model||'');
   if(m)name=m[2][0].toUpperCase()+m[2].slice(1)+' '+m[1];
   if(c)name=c[1][0].toUpperCase()+c[1].slice(1)+' '+c[2]+'.'+c[3];
  }
  if(p.access==='api')name='API '+name;
  names.set(p.id,name);
  const lower=name.toLowerCase();
  seen.set(lower,(seen.get(lower)||0)+1);
 }
 const repeated=new Map();
 for(const [id,name] of names){
  const lower=name.toLowerCase();
  if(seen.get(lower)>1){
   const n=(repeated.get(lower)||0)+1;
   repeated.set(lower,n);
   names.set(id,name+' '+n);
  }
 }
 return names;
}
function smallBtn(id,label){return '<button type="button" class="btn" id="'+id+'">'+esc(label)+'</button>'}
let session=null;
window.releaseRoom=()=>{
 if(!session)return;
 const old=session;session=null;
 clearInterval(old.poll);old.dispose?.();old.rec?.abort();if(old.speaker)window.speechSynthesis?.cancel();
 dialog.classList.toggle('wide',false);
};
dialog.addEventListener('close',()=>{if(!dialog.open)window.releaseRoom()});
function room(){
 if(state?.version==='0.3.0')return notify('Quit MERIT and restart the updated launcher before using voice.');
 if(!state?.providers?.length)return modelDirectoryEmpty();
 if(innerWidth<=850)nav(false);
 const routes=textRoutes();
 if(!routes.length)return notify('No voice models in this chat. Native agents require a single reviewed turn.');
 const audience=new Set(routes.map(p=>p.id)),spokenNames=voiceNames(routes);
 const id=routes.find(p=>destination.value==='ask:'+p.id)?.id||routes.find(p=>p.access!=='api')?.id||routes[0].id;
 modal('Voice room','<div id="stage"></div><div class="fleet-line"><span id="who"></span>'+
    smallBtn('manage','Models')+'</div>'+
    '<section id="call-tools"><div id="audience" class="fleet-line"></div><label>Message for this turn<textarea id="spoken" rows="2" maxlength="3200" placeholder="Choose a model, type a question or say the model name first."></textarea></label>'+
    '<div class="fleet-line">'+smallBtn('microphone','Speak')+smallBtn('stop-audio','Stop audio')+smallBtn('send-voice','Send turn')+'</div>'+
    '<p id="speech-state" role="status"></p><div id="room-results" aria-live="polite"></div></section>'+
    '<p id="room-note"></p>');
 dialog.classList.toggle('wide',true);
 const s=session={selected:id,targets:new Set([id]),run:rid(),last:''};
 const eligible=k=>audience.has(k)&&textRoutes().some(p=>p.id===k&&p.access!=='agent');
 const list=()=>textRoutes().filter(p=>audience.has(p.id)).map(p=>({...p,voiceName:spokenNames.get(p.id),
   status:s.speaker===p.id?'Speaking':jobs.has(p.id)?'Working':failures.has(p.id)?'Needs review':p.status,
   effort:p.running?.join(', ')||jobs.get(p.id)?.effort||effortFor(p.id)}));
 function choose(k){
  if(s.rec||s.starting||!eligible(k))return;
  s.selected=k;s.targets=new Set([k]);s.last='';paint();
 }
 function paint(){
  if(session!==s)return;
  const people=list(),key=JSON.stringify([people,s.selected]);
  if(key!==s.last){
   s.last=key;s.dispose?.();
   const stage=$('stage');
   stage.replaceChildren(...people.map(p=>{
    const b=document.createElement('button');
    b.type='button';b.setAttribute('aria-pressed',String(p.id===s.selected));
    b.textContent=p.voiceName+' · '+(p.status||'Ready');b.onclick=()=>choose(p.id);
    return b;
   }));
  }
  const p=people.find(person=>person.id===s.selected);
  txt('who',p?p.name+'   /   Say “'+p.voiceName+'”   /   '+lastLine(p):'Choose an available participant.');
  const hint=!s.run&&state.rooms?'The first turn sets the chat’s participants. ':'';
  txt('room-note',hint+'Only checked models receive this text. No microphone audio or prior turns are sent. Replies are saved in the chat and may inform later shared prompts. Online models may use paid credits.');
  const recipients=people.filter(x=>s.targets.has(x.id));
  const paid=recipients.filter(x=>x.access==='api').length;
  if(paid)$('room-note').textContent+=' '+paid+' paid API calls. '+window.MeritHealth.budgetNote(state.budget);
  txt('send-voice','Send to '+recipients.length+(recipients.length===1?' model':' models'));
  $('send-voice').disabled=!!s.rec||!!s.starting||!recipients.length||recipients.length!==s.targets.size||recipients.some(x=>jobs.has(x.id))||!$('spoken').value.trim();
  const html=people.map(x=>'<label class="check"><input type="checkbox" value="'+esc(x.id)+'" '+(s.targets.has(x.id)?'checked ':'')+(s.rec||s.starting?'disabled':'')+'>'+esc(x.name)+' · '+esc(x.effort)+(x.access==='api'?' · API':'')+'</label>').join('');
  if(s.audience!==html){$('audience').innerHTML=html;s.audience=html}
 }
 function stop(){
  if(s.rec){const r=s.rec;s.rec=null;r.abort();txt('microphone','Speak')}
  if(s.speaker){s.speaker=null;window.speechSynthesis?.cancel()}
  paint();
 }
 $('manage').onclick=modelDirectory;
 $('audience').onchange=e=>{
  const box=e.target;if(s.starting||s.rec)return;
  if(!eligible(box.value)){s.targets.clear();s.audience='';paint();return}
  if(box.checked)s.targets.add(box.value);else s.targets.delete(box.value);
  if(s.targets.size&&!s.targets.has(s.selected))s.selected=[...s.targets][0];
  paint();
 };
 $('spoken').oninput=paint;
 $('stop-audio').onclick=stop;
 const Speech=window.SpeechRecognition||window.webkitSpeechRecognition;
 const canSpeak=Speech&&'processLocally' in Speech.prototype;
 $('microphone').disabled=!canSpeak;
 txt('speech-state',canSpeak?'On-device speech only. Say a unique name first, such as “'+spokenNames.get(id)+', check this”. Review before sending.':'On-device recognition is unavailable here. Type a turn or use your device keyboard. Replies can be read aloud with a local voice.');
 $('microphone').onclick=guard(()=>{
  if(s.starting)return;
  if(s.rec){s.rec.stop();return}
  if($('spoken').value.trim())throw Error('Clear or send the existing draft before speaking.');
  stop();
  const r=new Speech();r.processLocally=true;r.continuous=false;r.interimResults=false;r.lang=navigator.language||'en-US';
  r.onresult=e=>{
   if(s.rec!==r||session!==s)return;
   const hit=voiceTarget(e.results[0][0].transcript,list());
   if(!hit){txt('speech-state','No unique recipient. Try one name first, or select a model and type.');return}
   s.selected=hit.id;s.targets=new Set([hit.id]);$('spoken').value=hit.text;
   txt('speech-state','Review the text and recipients. No message has been sent.');paint();
  };
  r.onerror=()=>{if(session===s&&s.rec===r)txt('speech-state','Local speech unavailable. Check microphone permission and the offline language pack, or type instead.')};
  r.onend=()=>{if(session===s&&s.rec===r){s.rec=null;txt('microphone','Speak');paint()}};
  r.start();s.rec=r;txt('microphone','Finish');txt('speech-state','Listening on this device…');paint();
 });
 function say(k,text){
  const synth=window.speechSynthesis,voices=synth?.getVoices().filter(v=>v.localService)||[];
  if(!voices.length)return txt('speech-state','No local voice is available. The reply is saved as text.');
  stop();
  const msg=new SpeechSynthesisUtterance(text);
  msg.voice=voices.find(v=>v.lang===navigator.language)||voices.find(v=>v.lang.startsWith('en'))||voices[0];
  s.speaker=k;s.utterance=msg;paint();
  msg.onend=msg.onerror=()=>{if(session===s&&s.utterance===msg){s.speaker=null;paint()}};
  synth.speak(msg);
 }
 async function turn(k,text,run,revision){
  const job={effort:effortFor(k),id:crypto.randomUUID()};jobs.set(k,job);failures.delete(k);
  const area=document.createElement('article');area.className='call-result';
  const title=document.createElement('b');title.textContent=byID(k).name;
  const answer=document.createElement('p');answer.textContent='Waiting for a reply…';area.append(title,answer);
  $('room-results').prepend(area);paint();updateFleet();
  try{
   const result=await api('consult',{run,provider:k,text,effort:job.effort,request_id:job.id,return_reply:true,
     ...(byID(k).access==='api'?{budget_revision:revision}:{})});
   if(state.receipt_lookup&&(result.request_id!==job.id||result.run!==run||result.provider!==k))throw Error('Wrong receipt');
   const data=await (typeof readChat==='function'?readChat(run,current):api('run?id='+encode(run))).catch(()=>null);
   const fallback=data?.events.find(e=>e.seq===result.seq&&(!e.providerId||e.providerId===k));
   const body=(state.receipt_lookup&&result.answer)||data?.events.filter(x=>x.reply_to===result.seq&&x.providerId===k).map(x=>x.body).join('')||fallback?.body;
   if(!body)throw Error('No saved answer');
   if(session===s){
    answer.textContent=body;
    const play=document.createElement('button');play.type='button';play.textContent='Read aloud';play.className='btn';
    play.onclick=()=>say(k,body);area.append(play);
    if(data&&rid()===run&&(!window.MeritWork||window.MeritWork.latest(data)>=window.MeritWork.latest(current))){current=data;entries()}
   }else notify('A response is saved in your chat.');
  }catch(e){
   failures.add(k);answer.textContent=e.terminal?e.message:'No confirmed response. Check the chat and provider before sending again.';
   if(session!==s)notify(answer.textContent);
  }finally{jobs.delete(k);paint();updateFleet();if(!dialog.open)refresh(true)}
 }
 $('send-voice').onclick=guard(async()=>{
  const text=$('spoken').value.trim(),targets=[...s.targets];
  if(!text||s.starting||s.rec||!targets.length||s.run!==rid()||targets.some(k=>jobs.has(k)||!eligible(k)))return;
  const paid=targets.filter(k=>byID(k).access==='api').length;
  const revision=paid?window.MeritHealth.checkBudget(paid,state.budget?.revision):null;
  s.starting=true;$('spoken').readOnly=true;paint();
  try{
   if(!s.run){
    const title='Voice room · '+[...text].slice(0,70).join('');
    const created=state.rooms?await api('room',{title,mode:'selected',members:targets}):await api('create',{title});
    s.run=created.run;
    if(session!==s)return;
    if(state.rooms){
     const members=created.room?.members;
     if(!members||members.length!==targets.length||targets.some(k=>!members.includes(k)))throw Error('Chat membership changed. Reopen the voice room.');
     state.rooms[s.run]=created.room;
     for(const key of audience)if(!members.includes(key))audience.delete(key);
    }
    await select(s.run);
   }
   if(session!==s)return;
   if(s.run!==rid()||$('spoken').value.trim()!==text||targets.length!==s.targets.size||targets.some(k=>!s.targets.has(k)||!eligible(k)))throw Error('Review the recipients again.');
   $('spoken').value='';s.targets=new Set([s.selected]);
   for(const k of targets)void turn(k,text,s.run,revision);
  }finally{s.starting=false;if(session===s)$('spoken').readOnly=false;paint()}
 });
 s.poll=setInterval(async()=>{
  if(s.checking||document.hidden)return;s.checking=true;
  try{const data=await api('roster');if(session===s){state.providers=data.providers;paint();updateFleet()}}
  catch{if(session===s)txt('who','Activity unavailable. Check the connection.')}
  finally{s.checking=false}
 },2200);
 paint();
}
function modelDirectoryEmpty(){
 menu('No models detected',[cmd('Connect models','plus',connectHelp),cmd('Search library','book',()=>setDest('lookup'))],
 'Connect a chat model to use voice.');
}
bind('voice-open',guard(()=>{if(state)room()}));

function importArchive(){
 modal('Import private history','<p>Choose a ZIP, JSON, JSONL, Hermes snapshot or memory file. For larger exports, use private_import.py as described in the README. Text stays on this PC in a searchable, unencrypted archive. Keep the original exports. Images and tools are skipped.</p>'+
 '<details><summary>Claude sent a manifest?</summary><p>Open the manifest locally to get the conversations ZIP from Claude. Import that ZIP below.</p><label>Claude manifest<input type="file" id="claude-manifest" accept=".json"></label><div id="claude-parts" aria-live="polite"></div></details>'+
 '<label>Source<select id="archive-kind"><option value="auto">Detect format</option><option value="chatgpt">ChatGPT · conversations JSON</option><option value="claude">Claude · conversations JSON</option><option value="gemini">Gemini · Takeout activity JSON</option><option value="codex">Codex · session</option><option value="claude-code">Claude Code · session</option><option value="hermes">Hermes · snapshot</option><option value="hermes-memory">Hermes · MEMORY.md or USER.md</option><option value="json">Conversation JSON</option><option value="jsonl">JSON Lines</option><option value="text">Plain text</option></select></label>'+
 '<label>Up to 64 MiB per file<input type="file" id="history-files" multiple accept=".zip,.json,.jsonl,.zst,.db,.sqlite,.txt,.md"></label>'+
 '<label>Or paste one transcript<textarea id="pasted-history" rows="5"></textarea></label>'+
 '<p>Import selected files only. Check them for private keys and passwords. Detection can miss secrets. Each file is committed separately and identical transcripts are skipped.</p>','Import locally',async()=>{
  const queue=[...$('history-files').files], pasted=$('pasted-history').value.trim();
  if(queue.length&&pasted)throw Error('Choose files or paste text, one method at a time.');
  if(pasted)queue.push(new Blob([pasted]));
  if(!queue.length)throw Error('Choose a file or paste a conversation.');
  const log=[];
  for(const [i,f] of queue.entries()){
   try{
    if(f.size>67108864)throw Error('File exceeds 64 MiB.');
    const source=$('archive-kind').value;
    const payload=pasted?{source,text:pasted}:await new Promise((resolve,reject)=>{
      const r=new FileReader();
      r.onload=()=>resolve({source,name:f.name,encoded:r.result.split(',')[1]});
      r.onerror=()=>reject(Error('Could not read this file.'));
      r.readAsDataURL(f);
    });
    const result=await api('archive/import',payload);
    log.push('File '+(i+1)+' · '+result.conversations+' new chats, '+result.messages+' messages, '+result.duplicates+' duplicates, '+result.skipped+' skipped ('+result.sensitive+' possible secrets).');
   }catch(e){log.push('File '+(i+1)+' · '+e.message)}
  }
  modal('Import report',log.map(x=>'<p>'+esc(x)+'</p>').join(''),'Open archive',()=>archiveView());
 });
 const manifest=$('claude-manifest'),parts=$('claude-parts');
 manifest.onchange=async()=>{
  parts.replaceChildren();
  const file=manifest.files[0];
  if(!file)return;
  try{
   if(file.size>1024*1024)throw Error();
   const doc=JSON.parse(await file.text());
   if(file!==manifest.files[0])return;
   const chats=doc.data_files.filter(i=>i.category==='conversations');
   if(!chats.length||chats.length>100)throw Error();
   const links=chats.map((i,n)=>{
    if(typeof i.export_url!=='string'||!/^https:\/\/claude\.ai\/export\/[a-f0-9-]{36}\/download\/[a-f0-9]{32}$/.test(i.export_url))throw Error();
    const btn=document.createElement('button');
    btn.type='button';btn.textContent='Download conversations from Claude'+(chats.length>1?' · Part '+(n+1):'');
    btn.onclick=()=>window.open(i.export_url,'_blank','noopener,noreferrer');
    return btn;
   });
   parts.replaceChildren(...links);
  }catch{parts.textContent='No supported Claude conversation downloads found.'}
 };
}
async function archiveView(offset=0,scope=""){
 if(innerWidth<=850)nav(false);
 modal('Private archive','<div class="fleet-line">'+smallBtn('import-chat','Import history')+
 '<span>Desktop only</span></div><input type="search" id="hq" maxlength="140" aria-label="Search imported history" placeholder="Find a phrase or keywords" autofocus>'+
 '<select id="archive-stats" aria-label="Filter by source"><option value="">All sources</option></select><div class="dialog-list" id="history-matches"></div><p>Visible to you. Excluded from automatic prompts, the phone bridge and workspace exports. Copying text into a chat moves that copy outside the archive.</p>');
 $('import-chat').onclick=importArchive;
 const stats=$('archive-stats');
 api('archive?summary=1').then(x=>{
  if(!stats.isConnected)return;
  for(const s of x.sources||[])stats.add(new Option(s.source+' · '+s.chats.toLocaleString()+(s.chats===1?' entry · ':' entries · ')+s.messages.toLocaleString()+' messages',s.source));
  stats.value=scope;
 }).catch(()=>{});
 const q=$('hq'),box=$('history-matches');let n=0,timer;
 async function search(){
  const ticket=++n,term=q.value.trim(),rows=(await api('archive?source='+encode(scope)+'&'+(term?'q='+encode(term):'offset='+offset))).matches;
  if(ticket!==n||!q.isConnected)return;
  const found=rows.map(x=>cmd(x.title,'chat',()=>openArchived(x.id,x.pos),x.source+' · '+x.count+' messages'+(x.excerpt?' · '+x.excerpt.slice(0,180):'')));
  if(!term&&offset)found.unshift(cmd('Previous page','arrow',()=>archiveView(offset-500,scope)));
  if(!term&&rows.length===500)found.push(cmd('Older chats','arrow',()=>archiveView(offset+500,scope)));
  box.innerHTML=buttons(found)||'<p>'+(term?'No matching conversation. Try fewer terms.':'Your imported chats will appear here.')+'</p>';actions(box,found);
 }
 stats.onchange=guard(async()=>{scope=stats.value;offset=0;await search()});
 q.oninput=()=>{n++;clearTimeout(timer);timer=setTimeout(guard(search),150)};await search();
}
async function openArchived(id,pos){
 const row=await api('archive?id='+encode(id));
 modal(row.title,'<div class="fleet-line">'+smallBtn('hist-back','All transcripts')+smallBtn('remove-history','Remove')+
 '<span>'+esc(row.source)+' · '+row.messages.length+' messages</span></div><div id="archive-lines" class="dialog-list"></div>'+
 '<p>Copy only the passage you want to share. Paste it into a message and review the recipient.</p>');
 $('hist-back').onclick=guard(()=>archiveView());
 $('remove-history').onclick=()=>modal('Remove from the archive?','<p>'+esc(row.title)+'</p><p>This removes its searchable entries. Copies in other chats, backups and the original export remain. This is not secure erasure.</p>','Remove',async()=>{await api('archive/remove',{id});await archiveView()});
 const box=$('archive-lines');let first=Math.max(0,(pos||1)-3);
 function page(){
  const end=first+24;
  box.innerHTML=(first?smallBtn('earlier','Earlier messages'):'')+row.messages.slice(first,end).map((m,i)=>
   '<article class="call-result '+(first+i+1===pos?'hit':'')+'"><b>'+esc(m.role)+'</b><button type="button" data-clip="'+(first+i)+'">Copy</button><p dir="auto">'+esc(m.text)+'</p></article>').join('')+
   (end<row.messages.length?smallBtn('later','Later messages'):'');
  box.scrollTop=0;box.querySelector('.hit')?.scrollIntoView({block:'nearest'});
 }
 box.onclick=guard(async e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.dataset.clip!==undefined){await copyText(row.messages[+b.dataset.clip].text);b.textContent='Copied';return}
  first=b.id==='earlier'?Math.max(0,first-24):first+24;page();
 });
 page();
}
bind('archive',guard(()=>archiveView()));
window.fleetReady=true;
if(state){updateFleet();resize()}

function phoneInfo(){
 modal('Phone access',state.phone?
 '<p>You are using your PC’s journal and document library through a restricted connection. The imported archive and administration stay on the PC. Models and live status belong to this server process.</p>':
 '<p>Use the private companion to share your saved journal, library and search with your phone. The PC must be awake. Private archive imports and administration remain desktop-only.</p><p>See <b>PHONE.md</b> in the MERIT folder for the Tailscale setup and how to turn access off. Keep the desktop port private.</p><p>For travel without a connection, use MERIT-Travel.html and transfer a workspace export privately. That copy contains readable text, with no live model connection or automatic sync.</p>');
}
