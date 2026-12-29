'use strict';
// Keep the frame mounted when docking. Only Reader snapshots can be shared.
// A controller gets one link, never the live frame, address bar or credentials.
(() => {
 const $=key=>document.getElementById('mb-'+key);
 const config=()=>typeof state==='undefined'?null:state;
 const room=()=>typeof rid==='function'?rid()||'':'';
 const scope=()=>JSON.stringify([room(),config()?.instance,config()?.epoch]);
 const service=()=>!!(room()&&config()?.browse&&config().desktop&&!config().phone);
 const live=()=>window.MeritLiveSurface;
 const screenView=()=>window.MeritScreenView;
 const blank=()=>({version:0,page:null,events:[],eligible:[],canBack:false,canForward:false,
   stopped:false,controller:null,remaining:0,busy:false});
 let mounted=false,visible=false,mode='reader',active='',run='',instance,view=blank();
 const cancelled=()=>Object.assign(Error('Browser changed. Action cancelled.'),{cancelled:true});
 let request=null,grant=null,timer,session=0,loading='',drawer='',surface=null,initial='',address='',displayed=null;
 const valid=()=>visible&&active===scope();
 const reading=()=>valid()&&mode==='reader'&&service();
 const locked=()=>!!(loading||view.busy||view.stopped||view.controller);
 const escaped=text=>String(text??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
 const readerStyle=':root{color-scheme:light dark}body{font:15px/1.68 system-ui,sans-serif;margin:0 auto;padding:20px clamp(16px,5vw,52px) 36px;max-width:68ch;overflow-wrap:anywhere}h1{font-size:1.42em;line-height:1.25;letter-spacing:-.025em;margin:0 0 .8em}p{margin:0 0 1em;white-space:pre-wrap}small{opacity:.75}::selection{background:#addaff;color:#101419}';
 function documentText(page){
  // Escape all provider fields as text, never embed a remote document in Reader.
  return '<!doctype html><html><head><meta charset="utf-8">'+
   '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; base-uri \'none\'; form-action \'none\'; style-src \'sha256-FVFWQRoGRSSHiaMbtkJw6xwBg2fgP2YbfmYiRe3Q4Nk=\'">'+
   '<style>'+readerStyle+'</style></head><body><h1>'+escaped(page.title||page.url)+'</h1><p>'+
   escaped(page.text)+'</p>'+(page.truncated?'<small>Page shortened for Reader.</small>':'')+'</body></html>';
 }
 function https(input){
  const raw=input.trim();
  if(!raw||raw.length>4096||/[\x00-\x20\x7f\\]/.test(raw))return null;
  try{
   const normalized=/^https:\/\//i.test(raw)?raw:'https://'+raw;
   const addr=new URL(normalized);
   if(!/^https:\/\/[^\s/@:]+(?::443)?(?:[/?#]|$)/i.test(normalized)||
    addr.username||addr.password||addr.port||!addr.hostname.includes('.')||addr.hostname.endsWith('.')||
    /^[.\d]+$/.test(addr.hostname)||/\.(?:localhost|localdomain|local|internal|lan|home|onion|arpa|private|test|invalid)$/.test(addr.hostname))return null;
   return addr.href;
  }catch{return null}
 }
 function label(id){
  const provider=typeof roomProviders==='function'?roomProviders().find(p=>p.id===id):null;
  return provider&&(window.MeritPicker?.display(provider)||provider.name||provider.provider)||id;
 }
 function page(){
  if(!reading()||!view.page)return null;
  const {title,url,text,links,truncated}=view.page;
  return {title,url,text,truncated:!!truncated,links:links.map(({title,url})=>({title,url}))};
 }
 function status(){
  const data=reading()?view:blank();
  return {run:valid()?run:'',mode,visible:valid(),version:data.version,snapshot:data.snapshot,
   canBack:data.canBack,canForward:data.canForward,stopped:data.stopped,
   controller:data.controller,remaining:data.remaining,busy:!!(loading||data.busy),
   events:data.events.map(({label,actor,version})=>({label,actor,version})),eligible:[...data.eligible]};
 }
 function clearRequest(){
  request?.abort();
  request=null;
  loading='';
  clearTimeout(timer);
 }
 function warn(message){
  $('error').textContent=message||'';
  $('error').hidden=!message;
 }
 function schedule(){
  clearTimeout(timer);
  if(reading()&&(view.page||view.stopped||view.busy))
   timer=setTimeout(poll,view.controller||view.busy?950:4000);
 }
 function poll(){
  if(!reading()||request)return;
  if(document.hidden){schedule();return}
  command('status').catch(()=>{});
 }
 function accept(result,action){
  const {token,...record}=result;
  if(!Number.isSafeInteger(record.version)||!Array.isArray(record.events)||!Array.isArray(record.eligible))
   throw Error('Unexpected Reader response. Reopen the panel.');
  if(token&&(action==='claim'||action==='delegate'))
   grant={actor:record.controller,version:record.version,token};
  if(grant&&(grant.version!==record.version||grant.actor!==record.controller))grant=null;
  const changed=record.version!==view.version;
  view=record;
  if(changed&&action!=='status')drawer='';
  if(changed)$('proposal').replaceChildren();
  if(changed&&action==='status'&&drawer==='links')drawer='';
 }
 async function command(action,fields={}){
  if(!reading())throw Error('Open Reader in this chat first.');
  const interrupt=action==='release'||action==='stop';
  if((loading||view.busy)&&!interrupt&&action!=='status')throw Error('A page is loading.');
  if(interrupt)grant=null;
  clearRequest();
  const pending=request=new AbortController();
  const mine=()=>request===pending&&reading();
  if(action!=='status'){
   warn('');
   loading=action;
   draw();
  }
  try{
   const result=await api('browse',{run,action,version:view.version,...fields},pending.signal);
   if(!mine())throw cancelled();
   accept(result,action);
   if(action==='open'&&view.page)$('address').value=view.page.url;
   if(action==='status'&&$('error').dataset.offline){warn('');delete $('error').dataset.offline}
  }catch(err){
   if(!mine())throw cancelled();
   // The service advances the room revision even on a failed fetch.
   if(action!=='status'){
    try{
     const current=await api('browse',{run,action:'status'},pending.signal);
     if(mine())accept(current,'status');
    }catch{/* Preserve the original error. */}
   }else $('error').dataset.offline='true';
   if(!mine())throw cancelled();
   if(action==='open'&&view.page)$('address').value=view.page.url;
   warn(err.message);
   throw err;
  }finally{
   if(mine()){
    request=null;
    loading='';
    draw();
    schedule();
   }
  }
  return status();
 }
 async function claim(member,expectedVersion,isolated){
  if(!page()||locked()||expectedVersion!==view.version||!view.eligible.length)
   throw Error('Review the current page before approving a link.');
  if(isolated&&(!isolated.snapshot||isolated.snapshot!==view.snapshot))
   throw Error('Page changed. Review the links again.');
  return command('claim',{member,...(isolated?{isolated_client:isolated.client||'codex',goal:isolated.goal,
   epoch:isolated.epoch,snapshot:isolated.snapshot,...(isolated.via?{via:isolated.via}:{})}:{})});
 }
 function authority(member){
  if(!reading()||!grant||!member||grant.actor!==member||grant.version!==view.version||
   view.controller!==member||view.remaining<=0||view.busy||loading)
   throw Error('Approval changed. Select a participant again.');
 }
 async function delegate(member,child){
  authority(member);
  return command('delegate',{child});
 }
 async function chooseLink(member,goal,native_consent,epoch,reviewers=[],isolated=false,via=null,client='codex'){
  authority(member);
  const approval=grant;
  const result=await api('browser-choice',{run,actor:member,goal,native_consent,epoch,reviewers,
   token:approval.token,version:approval.version,...(isolated?{isolated_client:client,...(via?{via}:{})}:{})});
  if(approval!==grant)throw Error('Approval changed. Select a participant again.');
  authority(member);
  return result;
 }
 async function follow(member,index){
  authority(member);
  if(!view.eligible.includes(index))throw Error('Select an approved link on the current page.');
  const token=grant.token;
  grant=null;
  return command('follow',{index,actor:member,token});
 }
 async function release(){return command('release')}
 function leaveSurface(){
  surface?.close();
  surface=null;
  initial='';
  displayed=null;
  drawer='';
  $('viewport').replaceChildren();
  $('proposal').replaceChildren();
 }
 function dock(side){
  document.body.classList.toggle('mb-side',side);
  const name=side?'Return to chat':'Open side panel';
  $('dock').title=name;
  $('dock').setAttribute('aria-label',name);
  $('dock').setAttribute('aria-pressed',String(side));
 }
 function hide(switched=false){
  if(!visible)return;
  // Switching rooms retains the previous snapshot but cancels its grant.
  if(run&&config()?.browse&&config().instance===instance&&config().desktop&&!config().phone){
   const action=switched?(view.busy||loading?'stop':'release'):'close';
   if(!switched||view.controller||grant||loading||view.busy)
    api('browse',{run,action,version:view.version}).catch(()=>{if(typeof notify==='function')notify('Could not confirm Reader stopped. Check its activity.')});
  }
  clearRequest();
  session++;
  grant=null;
  active=run=address='';
  view=blank();
  mode='reader';
  visible=false;
  leaveSurface();
  $('drawer').replaceChildren();
  delete $('drawer').dataset.key;
  $('address').value='';
  $('external').removeAttribute('href');
  $('note').textContent=$('note').title='';
  warn('');
  $('panel').hidden=true;
  $('open').setAttribute('aria-expanded','false');
  dock(false);
  if(!switched)$('open').focus();
 }
 function show(){
  active=scope();
  instance=config()?.instance;
  run=room();
  visible=true;
  warn('');
  $('panel').hidden=false;
  $('open').setAttribute('aria-expanded','true');
  draw();
  $('address').focus();
  poll();
 }
 function choose(next){
  if(locked())throw Error('Stop or release Reader before switching views.');
  clearRequest();
  leaveSurface();
  mode=next;
  address='';
  warn('');
 }
 const examples=[
  ['Overview','A window into a greenhouse','A temperature sensor sends a reading every minute. What should happen when that signal disappears? Explore the sample log or see how to check the connection.'],
  ['Readings','A gap in the record','09:00    22.1 °C     48% RH\n09:01    22.2 °C     49% RH\n09:02    No reading\n09:03    22.2 °C     48% RH'],
  ['Checks','Checking the connection','Compare the last sensor timestamp with the last collector update. If the collector is still reporting, check the sensor connection. If both stopped, start at the collector.']
 ];
 let history=[],cursor=-1;
 function sample(index){
  if(mode!=='sample'){
   choose('sample');
   history=[];
   cursor=-1;
   $('address').value='';
  }
  if(index!==undefined&&index!==history[cursor]){
   history.splice(++cursor,Infinity,index);
   if(history.length>32){history.shift();cursor--}
  }
  const selected=history[cursor],article=examples[selected];
  $('viewport').innerHTML='<article class="mb-example"><div class="mb-tabs">'+examples.map(([name],i)=>
   '<button type="button" data-example="'+i+'" aria-pressed="'+(i===selected)+'">'+name+'</button>').join('')+
   '</div><h2>'+article[1]+'</h2><p>'+article[2]+'</p><button type="button" data-example="'+((selected+1)%3)+'">'+
   examples[(selected+1)%3][0]+' →</button></article>';
  draw();
 }
 function startLive(event){
  const href=live()?.url(https($('address').value));
  if(!href)throw Error('Use a listed site for Live, or open this address in Reader.');
  choose('live');
  try{
   surface=live().open($('viewport'),href,event);
   initial=href;
  }catch(err){mode='reader';draw();throw err}
  draw();
 }
 function startPreview(event){
  if(mode==='screen')return;
  choose('screen');
  $('address').value='';
  try{
   surface=screenView().open($('viewport'),event,message=>{
    if(!valid()||mode!=='screen')return;
    choose('reader');
    draw();
    schedule();
    if(message)warn(message);
   });
  }catch(err){mode='reader';draw();throw err}
  draw();
 }
 function openReader(){
  const href=https($('address').value);
  if(!href)throw Error('Enter a public HTTPS address.');
  if(!service())throw Error(unavailable());
  if(locked())throw Error('Stop or release Reader before navigating.');
  if(mode!=='reader')choose('reader');
  draw();
  return command('open',{url:href});
 }
 function unavailable(){
  if(!config()?.browse)return 'For Reader, choose Quit MERIT, then reopen MERIT.exe.';
  if(config().phone||!config().desktop)return 'Open MERIT on the desktop for Reader.';
  return 'Start a chat to use Reader.';
 }
 function linkButton(title,id){
  const button=document.createElement('button');
  button.type='button';
  button.textContent=title;
  button.dataset.link=id;
  button.disabled=locked();
  return button;
 }
 function drawDrawer(){
  const tray=$('drawer');
  tray.hidden=!drawer;
  for(const item of ['links','activity'])$(item).setAttribute('aria-expanded',String(drawer===item));
  if(!drawer)return;
  const key=[drawer,view.version,locked(),drawer==='activity'?JSON.stringify(view.events):''].join('/');
  if(tray.dataset.key===key)return;
  tray.dataset.key=key;
  tray.replaceChildren();
  if(drawer==='links'){
   view.page.links.forEach(({title,url},index)=>{
    const button=linkButton(title||url,index);
    const source=document.createElement('small');
    source.textContent=url;
    button.append(source);
    tray.append(button);
   });
  }else{
   for(const item of [...view.events].reverse()){
    const line=document.createElement('div');
    line.textContent=label(item.actor)+' · '+item.label;
    tray.append(line);
   }
  }
  tray.scrollTop=0;
 }
 function drawPage(){
  const current=view.page;
  if(current){
   if(displayed&&displayed.url===current.url&&displayed.text===current.text&&
      displayed.title===current.title&&displayed.truncated===current.truncated)return;
   displayed=current;
   const frame=document.createElement('iframe');
   frame.title='Reader · '+(current.title||current.url);
   frame.className='mb-document';
   frame.setAttribute('sandbox','');
   frame.setAttribute('referrerpolicy','no-referrer');
   frame.srcdoc=documentText(current);
   $('viewport').replaceChildren(frame);
  }else{
   const sites=live()?.supported()?config().live_origins.map(site=>live().url(site)).filter(Boolean):[];
   const html='<div class="mb-welcome"><strong>Browser</strong><span>'+
    (service()?'Open a public HTTPS page.':unavailable())+'</span>'+
    (sites.length?'<div class="mb-sites">'+sites.map((site,i)=>'<button type="button" title="Open in Live" data-site="'+i+'">'+
      escaped(new URL(site).hostname)+'</button>').join('')+'</div>':'')+
   '<button type="button" id="mb-sample">Try a sample</button></div>';
   if(displayed!==html){$('viewport').innerHTML=html;displayed=html}
  }
 }
 function drawAddress(){
  const href=https($('address').value),allowed=!!live()?.url(href);
  $('live').hidden=!live()?.supported();
  $('live').disabled=!allowed||locked();
  $('live').title=allowed?'Open this address in Live':'Choose an approved site to open Live';
  $('external').hidden=!href;
  if(href)$('external').href=href;
  else $('external').removeAttribute('href');
  $('submit').disabled=!service()||locked()||!href;
 }
 function draw(){
  if(!valid())return;
  const isLive=mode==='live',isSample=mode==='sample',isScreen=mode==='screen',reader=mode==='reader';
  const current=reader&&view.page,href=isLive?initial:current?.url||'';
  if(address!==href){
   if(document.activeElement!==$('address')||$('address').value===address)$('address').value=href;
   address=href;
  }
  $('address').placeholder=isScreen?'Local preview':isSample?'Sample · enter a URL':'Enter a public URL';
  $('address').disabled=isScreen;
  $('address').setAttribute('aria-label',isLive?'Initial live address':'Website address');
  $('back').disabled=isSample?cursor<=0:!reader||!view.canBack||locked();
  $('forward').disabled=isSample?cursor>=history.length-1:!reader||!view.canForward||locked();
  $('reload').disabled=isScreen||reader&&(!current||locked());
  $('reload').title=isLive?'Reload initial page':'Reload page';
  $('reader').setAttribute('aria-pressed',String(reader));
  $('live').setAttribute('aria-pressed',String(isLive));
  $('screen').hidden=!screenView()?.supported();
  $('screen').setAttribute('aria-pressed',String(isScreen));
  $('screen').disabled=locked();
  $('end-screen').hidden=!isScreen;
  drawAddress();
  if(reader)drawPage();
  const reason=loading||view.busy;
  const last=view.events.at(-1);
  const note=isLive?'Initial address · Site blank or blocked? '+(service()?'Switch to Reader.':'Open externally.'):
   isScreen?'Local only':isSample?'Sample · Offline':view.stopped?(view.delivery_uncertain?'Stopped here. Model delivery uncertain.':'Stopped'):
   view.controller?label(view.controller)+(reason?' · Reading…':' · One link approved'):
   reason?'Loading…':last?label(last.actor)+' · '+last.label:'';
  const caption=$('note');
  if(caption.textContent!==note)caption.textContent=note;
  caption.title=note;
  $('count').textContent=view.controller?view.remaining+'s':'';
  $('panel').classList.toggle('mb-busy',!!reason);
  $('activity').hidden=!reader||!view.events.length;
  $('links').hidden=!current?.links?.length;
  $('links').textContent='Links '+(current?.links?.length||'');
  $('attach').hidden=!current||!window.MeritPage?.attach;
  $('attach').disabled=locked();
  $('ask').hidden=!current||!window.MeritPage?.navigate||!view.eligible.length;
  $('ask').disabled=locked();
  $('release').hidden=!view.controller||!!reason;
  $('stop').hidden=!reader||(!reason&&!view.controller&&!current&&!view.stopped);
  $('stop').textContent=view.stopped?'Resume':'Stop';
  drawDrawer();
 }
 function handle(event){
  const target=event.target.closest('button');
  if(!target)return;
  if(target.dataset.example!=null)return sample(Number(target.dataset.example));
  if(target.dataset.link!=null)return command('follow',{index:Number(target.dataset.link)});
  if(target.dataset.site!=null){
   $('address').value=config().live_origins.map(s=>live().url(s)).filter(Boolean)[Number(target.dataset.site)];
   return startLive(event);
  }
  const id=target.id.slice(3);
  switch(id){
   case 'sample':return sample(0);
   case 'dock':return dock(!document.body.classList.contains('mb-side'));
   case 'close':return hide();
   case 'live':return startLive(event);
   case 'screen':return startPreview(event);
   case 'end-screen':choose('reader');draw();schedule();return;
   case 'reader':
    if(mode==='reader')return;
    if(mode==='live'&&service())return openReader();
    choose('reader');draw();poll();return;
   case 'links':case 'activity':drawer=drawer===id?'':id;drawDrawer();return;
   case 'release':return release();
   case 'stop':return command(view.stopped?'reset':'stop');
   case 'attach':if(page())return window.MeritPage.attach(page());return;
   case 'ask':if(page())return window.MeritPage.navigate();return;
   case 'reload':if(mode==='screen')return;
    if(surface)return surface.reload(event);
    if(mode==='sample')return sample();
    return command('reload');
   case 'back':case 'forward':
    if(mode==='sample'){cursor+=id==='back'?-1:1;return sample()}
    return command(id);
  }
 }
 async function attempt(callback){
  const current=session;
  try{await callback()}catch(err){if(valid()&&current===session&&!err.cancelled)warn(err.message)}
 }
 function icon(path){return '<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><path d="'+path+'"/></svg>'}
 function tool(id,title,path){
  return '<button id="mb-'+id+'" type="button" title="'+title+'" aria-label="'+title+'">'+icon(path)+'</button>';
 }
 function mount(){
  const attach=document.getElementById('attach'),area=document.getElementById('compose-area');
  if(!area?.prepend||!attach?.after||!document.createElement)return;
  const trigger=document.createElement('button');
  trigger.id='mb-open';
  trigger.type='button';
  trigger.title='Browser';
  trigger.className='icon-btn';
  trigger.setAttribute('aria-label','Browser');
  trigger.setAttribute('aria-expanded','false');
  trigger.setAttribute('aria-controls','mb-panel');
  trigger.innerHTML=icon('M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M2 12h20M12 2a16 16 0 0 0 0 20 16 16 0 0 0 0-20');
  attach.after(trigger);
  const box=document.createElement('section');
  box.id='mb-panel';
  box.setAttribute('aria-label','Browser');
  box.hidden=true;
  box.innerHTML='<form id="mb-bar" autocomplete="off">'+
   tool('back','Back','M15 5l-7 7 7 7')+tool('forward','Forward','M9 5l7 7-7 7')+
   tool('reload','Reload page','M20 9A8.5 8.5 0 1 0 20 15M20 3v6h-6')+
   '<div class="mb-location"><input id="mb-address" type="text" inputmode="url" spellcheck="false" autocapitalize="off" maxlength="4096" aria-label="Website address">'+
   '<button type="submit" id="mb-submit" aria-label="Open in Reader" title="Open in Reader">'+icon('M5 12h14m-6-6 6 6-6 6')+'</button></div>'+
   '<a id="mb-external" hidden aria-label="Open address in a new tab" title="Open address in a new tab" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">'+icon('M14 4h6v6m0-6L10 14m0-9H5v14h14v-5')+'</a>'+
   tool('dock','Open side panel','M3 4h18v16H3zM13 4v16')+tool('close','Close browser','M5 5l14 14M5 19 19 5')+'</form>'+
   '<div id="mb-strip"><button type="button" id="mb-reader" title="Signed-out text from public pages">Reader</button><button type="button" id="mb-live">Live</button>'+
   '<button type="button" id="mb-screen">Screen</button><button type="button" id="mb-end-screen">Stop preview</button>'+
   '<span role="status" id="mb-note"></span><span id="mb-count"></span><button type="button" id="mb-release">Release</button><button type="button" id="mb-stop">Stop</button></div>'+
   '<div role="alert" id="mb-error" hidden></div><div id="mb-stage"><div id="mb-viewport"></div><div id="mb-drawer" hidden></div></div>'+
   '<div id="mb-proposal"></div><div id="mb-actions"><button type="button" id="mb-links" aria-controls="mb-drawer">Links</button>'+
   '<button type="button" id="mb-activity" aria-controls="mb-drawer">Activity</button><span class="grow"></span>'+
   '<button type="button" id="mb-ask">Ask to navigate</button><button type="button" id="mb-attach">Use in chat</button></div>';
  area.prepend(box);
  mounted=true;
  trigger.addEventListener('click',()=>visible?hide():show());
  box.addEventListener('click',event=>attempt(()=>handle(event)));
  box.addEventListener('keydown',event=>{
   if(event.key==='Escape'){
    event.stopPropagation();
    if(drawer){drawer='';drawDrawer()}else hide();
   }
  });
  $('bar').addEventListener('submit',event=>{event.preventDefault();return attempt(openReader)});
  $('address').addEventListener('input',drawAddress);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)poll()});
  window.addEventListener('pagehide',()=>hide(true));
 }
 function sync(){
  if(typeof document==='undefined'||!document.getElementById)return;
  if(!mounted)mount();
  if(!visible)return;
  if(!valid()||mode==='live'&&!live()?.url(initial)||mode==='screen'&&!screenView()?.supported()||
     !service()&&(view.page||grant||request))return hide(true);
  draw();
 }
 window.MeritBrowse=Object.freeze({sync,page,status,claim,delegate,choose:chooseLink,follow,release});
 sync();
})();
