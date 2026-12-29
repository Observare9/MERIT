'use strict';
// No network destination other than the current desktop. No provider calls.
(()=>{
 const quoted=(body,a,b)=>{
   // The browser normalizes CR and CRLF and counts UTF-16 code units.
   // Walk the original string so server offsets count Unicode code points.
   if(!Number.isInteger(a)||!Number.isInteger(b)||a<0||a>=b)throw Error('Highlight the passage you want to keep.');
   let pos=0,start=-1,end=-1,points=0,offset=0;
   for(let i=0;i<body.length;){
     if(pos===a){start=i;offset=points}
     const pair=body[i]==='\r'&&body[i+1]==='\n';
     const width=body.codePointAt(i)>65535?2:1;
     pos+=width;points+=pair?2:1;i+=pair?2:width;
     if(pos>=b){if(pos===b)end=i;break}
   }
   if(start<0||end<0||points-offset>800)throw Error('Select up to 800 characters, keeping whole characters together.');
   const quote=body.slice(start,end);
   if(!quote.trim())throw Error('Choose some text.');
   return {start:offset,quote};
 };
 const route=p=>({
   agy:'Use a private Gemini Gem under Knowledge. Confirm the Google account first.',
   gemini:'Use a private Gemini Gem under Knowledge. Confirm the Google account first.',
   chatgpt:'Add the file as a source in a private ChatGPT project.',
   codex:'Add the file as a source in a private ChatGPT project.',
   openai:'Add the file as a source in a private ChatGPT project.',
   claude:'Add the file to the knowledge in a private Claude project.',
   anthropic:'Add the file to the knowledge in a private Claude project.'
 }[p.provider]||'Give the file only to the intended participant in a private workspace.');
 function open(p,scope,validate){
   const turns=[...new Set(current.events.filter(e=>e.providerId===p.id&&Number.isSafeInteger(e.reply_to)).map(e=>e.reply_to))].sort((a,b)=>b-a);
   if(!turns.length)throw Error('No confirmed turns to select.');
   const options=turns.map(t=>'<option value="'+t+'">Exchange #'+t+'</option>').join('');
   const project=current.room?.project;
   modal('Memory for '+p.name,
     '<section class="mm"><p>Keep exact excerpts from this chat on this desktop. Only text you select goes into the file. Prompts can include other people’s words and attachments.</p>'+
     '<details id="mm-recall"><summary>Search pinned excerpts</summary>'+
     '<p>Search this participant’s current pins with up to 12 words. Results stay on this desktop and never change your export.</p>'+
     '<div class="mm-select"><label>Search terms<input type="search" maxlength="160" autocomplete="off" spellcheck="false" id="mm-query"></label>'+
     '<label>Search in<select id="mm-range"><option value="chat">This chat</option>'+
     (project?'<option value="project">This project</option>':'')+'</select></label></div>'+
     '<div class="mh-actions"><button type="button" class="btn" id="mm-search">Search pins</button>'+
     '<button type="button" class="btn" id="mm-clear">Clear results</button></div>'+
     '<p role="status" id="mm-found"></p><div id="mm-results"></div></details>'+
     '<div class="mm-select"><label>Source<select id="mm-turn">'+options+'</select></label>'+
     '<label>Message<select id="mm-side"><option value="reply">Model reply</option><option value="prompt">Sent prompt</option></select></label></div>'+
     '<label>Highlight up to 800 characters<textarea rows="6" id="mm-source" readonly spellcheck="false"></textarea></label>'+
     '<button class="btn" type="button" id="mm-add">Pin selection locally</button>'+
     '<p id="mm-status" role="status"></p><div id="mm-list"></div>'+
     '<section id="mm-change" hidden><h3>Review local change</h3><pre class="quoted" id="mm-diff"></pre>'+
     '<button type="button" class="btn" id="mm-apply">Confirm change</button> '+
     '<button type="button" class="btn" id="mm-cancel">Cancel</button></section>'+
     '<details id="mm-review"><summary>Preview memory file</summary><pre class="quoted" id="mm-view"></pre></details>'+
     '<details id="mm-connector" hidden><summary>Read-only local connector</summary>'+
     '<p>For a client that supports local MCP, save the file and follow the README. The connector can read only this snapshot. Check the account and project before adding it. The client can retain a copy.</p>'+
     '<p>File SHA-256</p><code id="mm-digest"></code></details>'+
     '<p>'+esc(route(p))+' Check who can see that project. MERIT cannot verify the destination account. Removing a pin here leaves exported copies in place.</p>'+
     '<div class="mh-actions"><button class="btn" type="button" id="mm-copy">Copy memory</button>'+
     '<button class="btn" type="button" id="mm-save">Save memory file</button></div></section>');
   const el=id=>$('mm-'+id);
   const box=el('source'),turn=el('turn'),side=el('side'),status=el('status');
   const query=el('query'),range=el('range');
   let ticket=0,working=false,board=null,source=null;
   function clearMatches(){
     el('found').textContent='';
     el('results').innerHTML='';
   }
   function showMatches(x){
     const count=x.matches.length;
     el('found').textContent=(count?'Showing '+count+' of '+x.total+' matches, ranked by words, phrase and recency.':'No matches in the pins checked.')+
       (x.limited?' Search incomplete. Only 64 chats were checked, starting here and then with the newest chats with pins.':'')+
       (x.unavailable?' Some sources were unavailable and were excluded.':'');
     el('results').innerHTML=x.matches.map(hit=>{
       const label=hit.run===scope.run?'This chat':state.runs.find(r=>r.id===hit.run)?.title||'Project chat';
       return '<article><strong>'+esc(label)+' · #'+hit.turn+' · '+(hit.side==='prompt'?'Prompt':'Reply')+'</strong>'+
         '<p>'+esc(hit.quote)+'</p><small>'+hit.matched+' of '+x.terms+' search terms</small>'+
         '<details><summary>Source details</summary><p>Chat ID '+esc(hit.run)+'</p><p>Characters '+(hit.start+1)+'–'+hit.end+
         '</p><p>Message SHA-256</p><p>'+esc(hit.source_digest)+'</p></details></article>';
     }).join('');
   }
   function dismiss(){
     el('change').hidden=true;el('diff').textContent='';el('apply').onclick=null;
   }
   el('cancel').onclick=dismiss;
   const alive=k=>k===ticket&&dialog.open&&box.isConnected&&el('source')===box;
   function lock(busy){
     working=busy;
     turn.disabled=side.disabled=busy;
     query.disabled=range.disabled=el('search').disabled=el('clear').disabled=busy||!board;
     el('add').disabled=busy||!source||board.pins.length>=12;
     el('save').disabled=el('copy').disabled=busy||!board?.text;
     for(const button of el('list').querySelectorAll('button'))button.disabled=busy;
   }
   function render(x){
     board=x;
     status.textContent=x.blocked?'A source changed. Remove the unavailable pin before exporting.':x.pins.length+' of 12 pinned locally. Nothing sent.';
     el('list').innerHTML=x.pins.map((e,i)=>'<article><strong>#'+e.turn+' · '+(e.side==='prompt'?'Prompt':'Reply')+'</strong>'+
       '<p>'+esc(e.quote??'Source unavailable')+'</p><button type="button" class="btn" data-remove="'+i+'" aria-label="Remove excerpt '+(i+1)+'">Unpin</button>'+
       (e.quote?'<button type="button" class="btn" data-replace="'+i+'">Replace with selection</button>':'')+
       (x.undo?.index===i?'<button type="button" class="btn" data-undo="'+i+'">Undo replacement</button>':'')+'</article>').join('');
     el('view').textContent=x.text;
     el('review').hidden=!x.text;el('review').open=!!x.text;
     el('connector').hidden=!x.text;el('digest').textContent=x.digest;
   }
   async function request(operation='list',params={},exit=''){
     if(working||!alive(ticket))return;
     dismiss();
     clearMatches();
     validate();
     const k=++ticket,t=Number(turn.value),s=side.value;
     const load=operation==='list'&&!exit;
     if(load){box.value='';source=null;status.textContent='Loading confirmed message.'}
     if(operation==='recall')el('found').textContent='Checking pinned sources…';
     lock(true);
     $('form-error').hidden=true;
     try{
       const x=await api('participant-memory',{...scope,operation,revision:board?.revision,...(load?{turn:t,side:s}:{}),...params});
       if(!alive(k))return;
       validate();
       if(scope.epoch!==x.epoch||scope.cursor!==x.cursor||t!==Number(turn.value)||s!==side.value)
         throw Error('Selection changed. Reopen memory.');
       if(operation==='recall'){
         if(x.revision!==board.revision||x.scope!==range.value||params.query!==query.value||
            (params.scope==='project'&&current.room?.project!==project))
           throw Error('Selection changed. Reopen memory.');
         return showMatches(x);
       }
       if(exit){
         if(!x.text||x.revision!==board.revision||x.digest!==board.digest||x.text!==board.text)
           throw Error('Memory changed. Reopen the preview before exporting.');
         if(exit==='copy')return await copyText(x.text);
         const a=document.createElement('a'),url=URL.createObjectURL(new Blob([x.text],{type:'text/plain;charset=utf-8'}));
         a.href=url;a.download='MERIT-memory-'+p.provider+'-'+x.digest.slice(0,12)+'.txt';
         a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);
         status.textContent='Download requested. Upload only to the intended private project.';
         return;
       }
       if(load){source=x;box.value=x.body}
       render(x);
     }catch(e){
       if(alive(k))clearMatches();
       if(alive(k)){status.textContent='Check the chat and reopen memory before continuing.';fail(e);board=null;source=null;el('list').innerHTML='';el('view').textContent='';el('review').hidden=true;el('connector').hidden=true;el('digest').textContent=''}
     }finally{if(alive(k))lock(false)}
   }
   dialog.addEventListener?.('close',()=>{
     ++ticket;
     if(box.isConnected&&el('source')===box){query.value='';clearMatches()}
   },{once:true});
   query.oninput=range.onchange=clearMatches;
   el('clear').onclick=()=>{query.value='';clearMatches();query.focus()};
   const search=guard(()=>{
     if(working||!board)return;
     const words=query.value.normalize('NFKC').match(/[\p{L}\p{N}]+(?:\+\+|#)?/gu)||[];
     if(!words.length||new Set(words.map(word=>word.toLowerCase())).size>12){
       clearMatches();el('found').textContent='Enter one to twelve distinct words.';query.focus();return;
     }
     return request('recall',{query:query.value,scope:range.value,...(range.value==='project'?{project}:{})});
   });
   el('search').onclick=search;
   query.onkeydown=e=>{
     if(e.key==='Enter'&&!e.isComposing){e.preventDefault();return search()}
   };
   turn.onchange=side.onchange=guard(()=>request());
   el('add').onclick=guard(()=>{
     const selection=quoted(source.body,box.selectionStart,box.selectionEnd);
     return request('pin',{turn:Number(turn.value),side:side.value,source_digest:source.source_digest,...selection});
   });
   el('list').onclick=guard(e=>{
     if(working||!board||!source)return;
     const button=e.target.closest('[data-remove]');
     if(button)return request('remove',{index:Number(button.dataset.remove)});
     const edit=e.target.closest('[data-replace],[data-undo]');
     if(!edit)return;
     dismiss();
     const back=edit.dataset.undo!==undefined;
     const index=Number(back?edit.dataset.undo:edit.dataset.replace);
     const before=board.pins[index];
     const after=back?board.undo.pin:{turn:Number(turn.value),side:side.value,...quoted(source.body,box.selectionStart,box.selectionEnd)};
     const source_digest=back?board.undo.source_digest:source.source_digest;
     const describe=p=>'#'+p.turn+' '+p.side+'\n'+p.quote;
     el('diff').textContent='Current excerpt '+describe(before)+'\n\nProposed excerpt '+describe(after)+'\n\nSource SHA-256\n'+source_digest;
     el('change').hidden=false;
     const rev=board.revision;
     el('apply').onclick=guard(()=>{
       if(working||board?.revision!==rev||el('change').hidden)return;
       return request(back?'undo':'replace',{index,source_digest,...(back?{}:after)});
     });
     el('cancel').focus();
   });
   for(const mode of ['copy','save'])el(mode).onclick=guard(()=>request('list',{},mode));
   return request();
 }
 window.MeritMemory=Object.freeze({open,quoted});
})();
