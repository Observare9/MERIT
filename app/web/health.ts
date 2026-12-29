// Standalone desktop view. Protocol types are erased at build time.
type Timing = { count:number, p50:number|null, p95:number|null }
type HealthData = {
 metrics:{seconds:number, window:number, requests:number, queue:Timing, dispatch:Timing,
          counts:{saved:number,replayed:number,limited:number,rejected:number,failed:number,uncertain:number},
          tokens:number, reported:number},
 backup:{copies:number,latest:string|null,daily:boolean,job:string,operation?:string,
         checked?:string,pending?:number,legacy?:number|null,events?:number,linked?:number,
         paused?:boolean,age_seconds?:number|null},
 limits:boolean[]
}
type Operation = 'status'|'backup'|'drill'|'enable'|'disable'
type Budget={enabled:boolean,revision:string,ceiling:number,per_call:number,used:number,left:number}
declare const state:{budget:Budget}
declare const modal:(name:string,html:string,button?:string,submit?:()=>Promise<void>)=>void
declare function api(path:'operations',data:object):Promise<HealthData>
declare function api(path:'budget',data:object):Promise<Budget>
declare function notify(msg:string):void
declare function guard(fn:()=>Promise<void>):()=>Promise<void>
declare const dialog:HTMLDialogElement
declare const esc:(s:unknown)=>string
declare const $:(id:string)=>HTMLElement
interface Window { MeritHealth: {open:()=>void, describe:(x:HealthData)=>string,
  editBudget:()=>void,budgetNote:(p:Budget)=>string,checkBudget:(calls:number,revision?:string)=>string} }

;(() => {
 const time=(n:number|null)=>n===null?'—':n<1000?n.toFixed(1)+' ms':(n/1000).toFixed(2)+' s'
 function describe(x:HealthData){
  const b=x.backup
  if(b.job==='running')return b.operation==='drill'?'Testing a temporary restore…':'Creating and checking a local copy…'
  if(b.job==='failed')return 'Check failed. Keep the previous copy and check disk space and folder access.'
  if(b.job==='legacy'&&b.checked===b.latest&&b.latest){
   const detail=b.legacy==null?'Older reply links could not all be verified.':
    'Verified exchanges ('+b.linked+'). Older exchanges with incomplete links ('+b.legacy+'). Unconfirmed calls ('+b.pending+').'
   return 'SQLite checks passed for '+b.events+' events. '+detail
  }
  if(b.job==='verified'&&b.checked===b.latest&&b.latest)return 'Restore verified for '+b.events+' events. '+b.pending+' calls lacked a final receipt.'
  return b.latest?'Local copy found. Test a restore to verify it.':'No local copy yet.'
 }
 function warnings(b:HealthData['backup']){
  const age=b.age_seconds,items:string[]=[]
  if(!b.latest)items.push('There is no local backup.')
  else if(age==null)items.push('Backup age unknown. Check the file date.')
  else if(age<0)items.push('Backup timestamp ahead of this clock. Check both dates.')
  else if(age>108000)items.push('The newest copy is over 30 hours old. Back up now.')
  if(b.paused)items.push('Daily copies paused. Move older verified copies to private storage to resume.')
  return items.map(item=>'<p role="alert"><strong>'+item+'</strong></p>').join('')
 }
 function render(x:HealthData){
  const {metrics:m,backup:b}=x,c=m.counts
  const timing=(label:string,t:Timing)=>'<tr><th scope="row">'+label+' ('+t.count+')</th><td>'+time(t.p50)+'</td><td>'+time(t.p95)+'</td></tr>'
  const stat=(label:string,n:number)=>'<div><strong>'+n+'</strong><span>'+label+'</span></div>'
  return '<section class="mh"><h3>Server session</h3><p>Last '+m.requests+' completed requests, up to '+m.window+'. Starts over with the server. No chat content is logged here.</p>'+
   '<div class="mh-counts">'+stat('Saved',c.saved)+stat('Replayed',c.replayed)+stat('Unconfirmed',c.uncertain)+stat('Rate limited',c.limited)+stat('Rejected',c.rejected)+stat('Failed',c.failed)+'</div>'+
   '<table><thead><tr><th scope="col">Stage (samples)</th><th scope="col">Median</th><th scope="col">95th %</th></tr></thead><tbody>'+
   timing('Server queue',m.queue)+timing('Model call',m.dispatch)+'</tbody></table>'+
   '<p>'+(m.reported?m.tokens.toLocaleString()+' tokens reported by '+m.reported+' of '+m.dispatch.count+' model calls.':'No complete token counts reported.')+' No cost estimate.</p>'+
   '<p>Direct API limits · 60 seconds '+(x.limits[0]?'configured':'unset')+' · 24 hours '+(x.limits[1]?'configured':'unset')+'. These count requests, not dollars.</p>'+
   '<h3>Local recovery</h3><p role="status">'+esc(describe(x))+'</p>'+warnings(b)+
   (b.age_seconds!=null&&b.age_seconds>=0?'<p>Newest copy age in hours · '+(b.age_seconds/3600).toFixed(1)+'</p>':'')+
   (b.latest?'<p>Newest copy · <code>'+esc(b.latest)+'</code></p>':'')+
   '<p>Full database copies contain private chats. Keep <code>data/backups</code> private. A restore test uses a temporary copy and leaves this workspace unchanged.</p>'+
   '<p>Automatic copies are '+(b.daily?'on':'off')+'. While the desktop service runs, it checks every five minutes and makes one copy per 24 hours. Automatic copies pause at seven. '+b.copies+' saved.</p></section>'
 }
 function open(){
  modal('Health and backups','<div id="mh-body" aria-live="polite">Loading local status…</div>'+
   '<div class="mh-actions"><button type="button" class="btn" data-mh="backup">Back up now</button>'+
   '<button type="button" class="btn" data-mh="drill">Test latest restore</button>'+
   '<button type="button" class="btn" data-mh="enable">Enable daily copies</button>'+
   '<button type="button" class="btn" data-mh="status">Refresh</button></div><p id="mh-error" role="alert"></p>')
  const box=$('mh-body'), controls=Array.from($('fields').querySelectorAll<HTMLButtonElement>('[data-mh]'))
  const live=()=>dialog.open&&box.isConnected&&$('mh-body')===box
  let running=false, timer:ReturnType<typeof setTimeout>|undefined
  async function load(op:Operation){
   if(!live()||running)return
   running=true
   clearTimeout(timer)
   $('mh-error').textContent=''
   controls.forEach(b=>b.setAttribute('aria-disabled','true'))
   try{
    const x=await api('operations',{operation:op})
    if(!live())return
    box.innerHTML=render(x)
    const daily=controls[2]
    daily.dataset.mh=x.backup.daily?'disable':'enable'
    daily.textContent=x.backup.daily?'Disable daily copies':'Enable daily copies'
    for(const b of controls){
     b.disabled=x.backup.job==='running'&&b.dataset.mh!=='status'||b.dataset.mh==='drill'&&!x.backup.latest
    }
    if(x.backup.job==='running')timer=setTimeout(()=>void load('status'),1000)
   }catch{
    if(live()){
     $('mh-error').textContent='Could not confirm status. Refresh before starting another job.'
     controls.forEach(b=>b.disabled=b.dataset.mh!=='status')
    }
   }finally{
    running=false
    if(live())controls.forEach(b=>b.removeAttribute('aria-disabled'))
   }
  }
  for(const button of controls)button.onclick=()=>void load(button.dataset.mh as Operation)
  void load('status')
 }
 const money=(cents:number)=>(cents/100).toFixed(2)
 function budgetNote(p:Budget){
  if(!p?.enabled)return 'Direct paid APIs are off. Set a budget before enabling them.'
  if(p.left<p.per_call)return 'No more paid attempts fit the budget. $'+money(p.left)+' left.'
  if(p.used*5>=p.ceiling*4)return 'At least 80% reserved. $'+money(p.left)+' left at $'+money(p.per_call)+' per attempt.'
  return '$'+money(p.left)+' available for reservations · $'+money(p.per_call)+' per attempt'
 }
 function checkBudget(calls:number,revision?:string){
  const p=state.budget
  if(!p?.enabled||!p.revision)throw Error('Paid APIs are off. Open Settings and choose API budget on the desktop.')
  if(p.revision!==revision)throw Error('The budget changed. Review the proposed calls again.')
  if(p.per_call<=0||p.left<calls*p.per_call)throw Error('This round could use '+calls+' paid calls. Check the remaining API budget or choose fewer calls.')
  return revision
 }
 function editBudget(){
  const p=state.budget
  const input=(id:string)=>$(id) as HTMLInputElement
  async function save(enable:boolean){
   const owner=$('budget-ack')
   const result=await api('budget',{enable,revision:p.revision,ceiling:input('budget-max').value,
     per_call:input('budget-call').value,acknowledge:input('budget-ack').checked})
   state.budget=result
   if(dialog.open&&owner.isConnected)dialog.close()
   notify(result.enabled?'API budget enabled for this server session.':'New direct API calls blocked.')
  }
  modal('API budget','<section class="mh"><h3>'+esc(budgetNote(p))+'</h3>'+
   '<p>Reserved over the past 24 hours · $'+money(p.used)+'. Changing the budget or restarting MERIT keeps these reservations. Restarting the server turns paid access off.</p>'+
   '<p>Each direct API attempt reserves the amount you enter, even if its result is uncertain. Reading a saved reply is free. This limits local reservations. Your provider may charge more. Check its own billing controls.</p>'+
   '<p>Applies to direct OpenAI, Anthropic and Gemini APIs in this workspace. Subscriptions, native tools, Hermes and other apps are separate. You still choose which providers to connect.</p></section>'+
   '<label>Rolling 24-hour budget (USD)<input id="budget-max" inputmode="decimal" required maxlength="10"></label>'+
   '<label>Reserve per attempt (USD)<input id="budget-call" inputmode="decimal" required maxlength="10"></label>'+
   '<p id="budget-total" role="status"></p>'+
   '<label class="check"><input id="budget-ack" type="checkbox" required>I understand these amounts are estimates and want to allow direct paid API calls for this session.</label>'+
   (p.enabled?'<button class="btn" type="button" id="budget-stop">Block new paid calls</button>':''),
   p.enabled?'Update budget':'Enable paid APIs',()=>save(true))
  function preview(){
   input('budget-ack').checked=false
   const convert=(s:string)=>/^[0-9]{1,7}(?:\.[0-9]{1,2})?$/.test(s)?Math.round(100*Number(s)):0
   const cap=convert(input('budget-max').value),each=convert(input('budget-call').value)
   $('budget-total').textContent=cap&&each&&each<=cap?
     'Up to '+Math.floor(Math.max(0,cap-p.used)/each)+' new attempts available now.':'Enter both amounts to see how many attempts fit.'
  }
  for(const [id,cents] of [['budget-max',p.ceiling],['budget-call',p.per_call]] as const){
   input(id).value=cents?money(cents):''
   input(id).oninput=preview
  }
  preview()
  if(p.enabled)$('budget-stop').onclick=guard(()=>save(false))
 }
 window.MeritHealth=Object.freeze({open,describe,editBudget,budgetNote,checkBudget})
})()
