'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const noop=()=>{},win={},people=['plan','local','agent','api'].map((access,i)=>({access,id:String(i),model:String(i),provider:['chatgpt','ollama','agy','openai'][i]}));
const html=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const page={window:win,bind:noop,resize:noop,state:null,byID:k=>people.find(p=>p.id===k),
 rid:()=>'one',roomProviders:()=>people,effortFor:()=>'default',esc:html,formattedAnswer:html,
 attached:[],libraryOn:false,activeSkill:'',current:{room:{members:['0','1','2','3']}}};
vm.runInNewContext(fs.readFileSync('web/team.js','utf8'),page);
page.state={desktop:true,phone:false};
const c=win.MeritChat;
page.historyOn=true;
assert.ok(c.allowed('ask:0'));assert.ok(c.allowed('ask:1'));
for(const key of ['team','ask:2','ask:3','ask:9'])assert.ok(!c.allowed(key));
c.grant('ask:2');assert.ok(c.allowed('ask:2'));
for(const [key,value] of Object.entries({rid:()=>'different',current:{room:{members:['0']}},effortFor:()=>'high',attached:[{id:1}],historyOn:false,libraryOn:true,activeSkill:'research',state:{desktop:true,phone:true}})){
 const old=page[key];page[key]=value;assert.ok(!c.allowed('ask:2'),key);page[key]=old;
}
c.clear();assert.ok(!c.allowed('ask:2'));
people.push({id:'4',provider:'hermes',access:'agent'});
for(const id of ['3','4']){c.grant('ask:'+id);assert.ok(!c.allowed('ask:'+id))}
page.attached=[{id:1}];assert.ok(!c.allowed('ask:0'));page.attached=[];
page.libraryOn=true;assert.ok(!c.allowed('ask:1'));page.libraryOn=false;
page.$=()=>({checked:true});c.applyPreference();assert.ok(!c.allowed('ask:1'));assert.ok(!c.automatic(['0','1']));
page.$=()=>({checked:false});c.applyPreference();assert.ok(c.automatic(['0','1']));assert.ok(!c.automatic(['0','2']));
const brief=(seq,body,providerId='0')=>({seq,body,client:'Brief',providerId});
const answer=(seq,body,providerId='0')=>({seq,reply_to:seq,client:'Assistant',body,providerId,actual:'model '+providerId});
const q='MERIT task · "check"\n\nQuestion';
const review=win.MeritTeam.relay('check','Check the proposed answer',{request:q,draft:'a\nb'});
const revise=win.MeritTeam.relay('check','Resolve concrete issues',{request:q,draft:'a\nb',critique:'ISSUES\nb'});
const thread='call-1234567890abcdef';
const data=[brief(1,q),answer(2,'a\nb'),{...brief(3,review.slice(0,20),'1'),thread},{...brief(4,review.slice(20),'1'),thread},answer(5,'ISSUES\nb','1'),brief(6,revise),answer(7,'a\nc'),{seq:8,client:'Receipt',body:'Response #7 · {"input":10,"output":6,"seconds":1}'}];
const ix=c.collect(data),lead=ix.turns.get(2);
assert.equal(lead.review.seq,5);assert.equal(lead.revision.seq,7);
assert.equal(lead.body,'a\nb');assert.equal(lead.review.prompt.body,review);
assert.ok(c.usage(ix).includes('Tokens unavailable'));
assert.ok(!c.collect([brief(1,q),answer(2,'other'),...data.slice(2)]).turns.get(2).review);
const diff=c.changes(lead.body,lead.revision.body);
assert.equal(diff.filter(([k])=>k!=='added').map(x=>x[1]).join('\n'),lead.body);
assert.equal(diff.filter(([k])=>k!=='removed').map(x=>x[1]).join('\n'),lead.revision.body);
assert.equal(c.changes('x\n'.repeat(500),'y\n'.repeat(500)),null);
const fence=String.fromCharCode(96).repeat(3);
const code=body=>fence+'merit-chart\n'+body+'\n'+fence;
assert.ok(c.renderText(code('{"title":"<img>","rows":[["a",10]]}')).includes('<meter'));
assert.equal(c.readChart('{"title":"bad","rows":[["a",-1]]}'),null);
for(const text of ['![x](https://example.com/track)','<script>oops</script>',code('{"title":"<img>","rows":[["a",10]]}'),'![x](data:image/svg+xml;base64,abcd)']){
 assert.doesNotMatch(c.renderText(text),/<img|<script/);
}
assert.match(c.renderText('![test](data:image/png;base64,aGVsbG8=)'),/<img/);
const absent=c.collect([
 {seq:1,client:'Brief',body:'old',thread},
 {seq:2,client:'Claude',body:'first ',reply_to:3},
 {seq:3,client:'Claude',body:'second',reply_to:3,actual:'offline model'},
 {seq:4,client:'Receipt',thread,body:'Response #3 · {"seconds":2}'}]);
assert.equal(absent.turns.get(3).body,'first second');
assert.equal(absent.links.get(1).seq,3);
assert.ok(c.usage(absent).includes('offline model'));
assert.ok(!c.usage(absent).includes('without a confirmed reply'));
const noReply=c.collect([{seq:1,client:'Brief',body:'canary',thread,call:{state:'uncertain',provider:'2'}},
 {seq:2,client:'Receipt',thread,body:'Timed out <img>'}]);
assert.match(c.usage(noReply),/without a confirmed reply/);
assert.doesNotMatch(c.usage(noReply),/canary|<img>/);
const doc=fs.readFileSync('web/index.html','utf8');
assert.doesNotMatch(doc,/world-toggle|studio\.|world\./);
console.log('Chat passed. Scoped grants, multipart review, changes, usage and inert content.');

// Measure transcript preparation only. DOM layout and paint need a browser.
{
 const nodes={},make=()=>({hidden:true,querySelectorAll:()=>[],replaceChildren:noop,dataset:{}});
 page.$=id=>id==='m-handoff'?null:(nodes[id]??=make());
 let formats=0;
 Object.assign(page,{innerWidth:1180,tab:'all',icon:()=>'',date:()=>'',messageBody:e=>html(e.body),formattedAnswer:t=>{formats++;return html(t)}});
 page.current={room:{members:['0','1']}};
 const sample={...brief(1,'Decision review. <unsafe>'),thread,call:{state:'saved',seq:2,provider:'0'}};
 c.render([sample,answer(2,'review')]);
 assert.doesNotMatch(nodes.timeline.innerHTML,/Exact prompt/);
 c.render([{...sample,call:{...sample.call,review_stage:'Peer critiques'}},answer(2,'review')]);
 assert.match(nodes.timeline.innerHTML,/Peer critiques.*Exact prompt.*&lt;unsafe&gt;/);
 assert.doesNotMatch(nodes.timeline.innerHTML,/<unsafe>/);
 c.render([{...sample,call:{...sample.call,review_stage:'Final votes',audit_only:true}},
           {...answer(2,'late'),audit_only:true}]);
 assert.match(nodes.timeline.innerHTML,/Late reply · Audit only/);
 assert.doesNotMatch(nodes.timeline.innerHTML,/data-(check|attach|pin)=/);
 const rows=Array.from({length:500},(_,i)=>i%2?answer(i+1,'Response '+i+' sample '.repeat(45)):brief(i+1,'Request '+i));
 c.render(rows);
 const initial=formats,elapsed=[];
 for(let i=0;i<100;i++){
   rows.push(i%2?answer(501+i,'Added reply '+i):brief(501+i,'Request '+i));
   const start=performance.now();c.render(rows);
   elapsed.push(performance.now()-start);
 }
 assert.equal(formats-initial,50,'Only new answers need formatting');
 const p95=elapsed.sort((a,b)=>a-b)[94];
 assert.match(nodes.timeline.innerHTML,/Added reply 99/);
 console.log('500-event transcript + 100 updates. Rendering p95 '+p95.toFixed(2)+'ms, answer format calls '+(formats-initial)+'. No browser layout.');

 // A receipt can arrive before the corresponding prompt has been reassembled.
 // A nearby complete review must never supply the scope of a different reply.
 const draft='Long text with a quoted CLEAN. '.repeat(500);
 let percent;
 const packet=win.MeritTeam.relay('check','Check the proposed answer',
   {request:q,draft},n=>{percent=n});
 const first={...brief(10,packet.slice(0,3800),'1'),thread,call:{seq:30,state:'saved'}};
 const rest={...brief(11,packet.slice(3800),'1'),thread};
 const result=answer(30,'CLEAN','1');
 const prior=[brief(8,q),answer(9,draft)];
 const other=[brief(20,q),answer(21,'a\nb'),
   {...brief(22,review,'1'),thread:'call-aaaaaaaaaaaaaaaa',call:{seq:23,state:'saved'}},
   answer(23,'CLEAN','1')];
 const show=(events)=>{
   c.render(events);
   return nodes.timeline.innerHTML.split('id="entry-30"').at(-1).split('</article>')[0];
 };
 const incomplete=show([first,result]);
 assert.match(incomplete,/Review coverage unknown/);
 assert.doesNotMatch(incomplete,/No issues reported|<details|>CLEAN</);
 const label=percent+'% of draft shared';
 assert.ok(show([first,rest,result]).includes(label));
 assert.ok(show([...prior,first,rest,...other,result]).includes(label));
 assert.match(nodes.timeline.innerHTML,/No issues reported/);
 assert.ok(show(JSON.parse(JSON.stringify([...prior,first,rest,...other,result]))).includes(label));
 assert.match(show([...prior,first,{...rest,body:rest.body.slice(100)},result]),/Review coverage unknown/);
 assert.doesNotMatch(show([...other,result]),/No issues reported/);
 // Only the unchanged packet may be reused. Recheck the draft association
 // every time, even when a prompt's first fragment is identical.
 const originalJSON=page.JSON;
 let parses=0;
 page.JSON={stringify:JSON.stringify,parse:value=>{parses++;return JSON.parse(value)}};
 const fresh={...first};
 const input=[fresh,rest,result];
 for(let i=0;i<25;i++)assert.equal(c.collect(input).turns.get(30).coverage,percent);
 assert.equal(parses,1);
 const broken={...rest,body:rest.body.slice(100)};
 assert.equal(c.collect([fresh,broken,result]).turns.get(30).scopeUnknown,true);
 assert.equal(parses,2);
 if(originalJSON===undefined)delete page.JSON;else page.JSON=originalJSON;
 console.log('Review scope survived delayed fragments, interleaved answers, and reload.');
}

async function testParticipantPreview(){
 const elements={fields:{firstElementChild:{isConnected:true}}};
 let pick,submit,visible,changed=false,count=2;
 const copied=[], requests=[];
 Object.assign(page,{
  $:id=>elements[id]??={isConnected:true},
  state:{desktop:true,epoch:'e1'},current:{epoch:'e1',snapshot_seq:8,events:data},
  dialog:{open:true},cmd:(_,icon,run)=>run,menu:(_,choices)=>{pick=choices[0]},
  modal:(_,html,label,run)=>{submit=run;visible=html},guard:f=>f,
  copyText:async text=>copied.push(text),
  api:async(path,p)=>{
   assert.equal(path,'handoff');assert.equal(p.provider,'0');assert.equal(p.run,'one');
   requests.push(p.selection);
   return {epoch:'e1',cursor:8,last:7,count,text:changed?'changed':p.selection+'<quoted>'};
  }
 });
 win.MeritTeam.handoffs();await pick();
 assert.deepEqual(requests,['latest']);
 assert.ok(visible.includes('latest&lt;quoted&gt;'));
 assert.equal(copied.length,0);
 await elements['switch-handoff'].onclick();
 assert.ok(visible.includes('all&lt;quoted&gt;'));
 assert.ok(visible.includes('2 confirmed exchanges'));
 await submit();
 assert.deepEqual(requests,['latest','all','all']);
 assert.deepEqual(copied,['all<quoted>']);
 changed=true;
 await assert.rejects(submit(),/Preview changed/);
 page.current.snapshot_seq++;
 await assert.rejects(submit(),/chat changed/);
 assert.equal(copied.length,1);

 // Exercise native session labels without starting a client or copying anything.
 page.roomProviders=()=>[{...people[0],provider:'codex'}];
 const native={providerId:'0',actual:'fixture',nativeSaved:true,thread:'a'.repeat(32)};
 page.current.events=[...data,{...native,reply_to:7,seq:8},{...native,reply_to:2,seq:'<turn>'}];
 page.current.snapshot_seq=8;
 count='<count>';
 changed=false;
 win.MeritTeam.handoffs();await pick();
 assert.ok(visible.includes('Turn #8')&&visible.includes('codex resume '+native.thread));
 assert.ok(!visible.includes('&lt;turn&gt;')&&!visible.includes('<turn>'));
 await elements['switch-handoff'].onclick();
 assert.ok(visible.includes('Turn #&lt;turn&gt;')&&!visible.includes('<turn>'));
 assert.ok(visible.includes('&lt;count&gt; confirmed exchanges')&&!visible.includes('<count>'));
 assert.equal(copied.length,1);
 console.log('Participant preview passed. Latest, all, escaping, explicit copy and stale review checks.');
}
testParticipantPreview().catch(e=>{console.error(e);process.exitCode=1});

// Exercise the same local importer as desktop and Travel. Office XML markup is
// parsed by the browser's native DOMParser, so these tests stop at that boundary.
async function testLocalImports(){
 const {deflateRawSync,crc32}=require('node:zlib');
 const app=fs.readFileSync('web/app.js','utf8');
 const controls={file:{click:noop,isConnected:true},form:{elements:{title:{value:String()},body:{value:String()}}},'form-error':{},'file-selection':{}};
 let submit,stored,staged;
 const context={Blob,TextDecoder,DecompressionStream,Uint8Array,DataView,dialog:{open:true},state:{epoch:1},
  attached:[],destination:{value:'team'},loading:0,rid:()=>'chat',txt:noop,guard:f=>f,$:id=>controls[id],
  modal:(_title,_fields,_button,fn)=>{submit=fn},api:async(path,data)=>{assert.equal(path,'document');stored=data;return {id:'doc',title:data.title}},
  attach:(id,title)=>{staged={id,title}},notifyInDialog:m=>{throw Error(m)}};
 vm.runInNewContext(app.slice(app.indexOf('const documentTypes='),app.indexOf('function chatMenu()')),context);
 const file=(name,data)=>({name,size:data.length,arrayBuffer:async()=>Uint8Array.from(data).buffer});
 for(const name of ['source.st','captions.vtt','lab.csv','calc.py','summary.MD']){
  assert.equal(await context.documentText(file(name,Buffer.from('A & B'))),'A & B');
 }
 await assert.rejects(context.documentText(file('demo.mp4',[])),/captions/);
 await assert.rejects(context.documentText(file('demo.pdf',[])),/PDF/);
 await assert.rejects(context.documentText(file('demo.txt',[0,87])),/UTF-8/);
 await assert.rejects(context.documentText(file('demo.csv',[255])),/UTF-8/);
 await assert.rejects(context.documentText({name:'a.xlsx',size:8000001}),/8 MB/);
 await assert.rejects(context.documentText(file('demo.pptx',[4,12])),/Office file/);
 const part='word/document.xml';
 function zip(text,method=8,path=part){
  const source=Buffer.from(text),data=method===8?deflateRawSync(source):source;
  const local=Buffer.alloc(30),entry=Buffer.alloc(46),end=Buffer.alloc(22);
  local.writeUInt32LE(0x04034b50,0);entry.writeUInt32LE(0x02014b50,0);end.writeUInt32LE(0x06054b50,0);
  for(const [record,shift] of [[local,0],[entry,2]]){
   record.writeUInt16LE(method,8+shift);record.writeUInt32LE(crc32(source),14+shift);
   record.writeUInt32LE(data.length,18+shift);record.writeUInt32LE(source.length,22+shift);record.writeUInt16LE(path.length,26+shift);
  }
  end.writeUInt16LE(1,8);end.writeUInt16LE(1,10);end.writeUInt32LE(entry.length+path.length,12);
  end.writeUInt32LE(local.length+path.length+data.length,16);
  return Buffer.concat([local,Buffer.from(path),data,entry,Buffer.from(path),end]);
 }
 const xml='<root>Sample</root>';
 for(const method of [0,8])assert.equal(await context.officeParts(zip(xml,method))(part),xml);
 const damaged=zip(xml,0);damaged[30+part.length]^=1;
 await assert.rejects(context.officeParts(damaged)(part),/Office file/);
 await assert.rejects(context.officeParts(zip('<!DOCTYPE example><root/>'))(part),/Office file/);
 await assert.rejects(context.officeParts(zip(xml,8,'../word/document.xml'))(part),/Office file/);
 const bomb=zip('x'.repeat(60000));
 const directory=bomb.readUInt32LE(bomb.length-6);
 bomb.writeUInt32LE(5,directory+24);
 await assert.rejects(context.officeParts(bomb)(part),/Office file/);
 bomb.writeUInt32LE(4*1024*1024+1,directory+24);
 await assert.rejects(context.officeParts(bomb)(part),/smaller selection/);
 context.addDocument(true);
 const {body}=controls.form.elements;
 const a='A'.repeat(1601)+'selected';
 controls.file.files=[file('lab.csv',Buffer.from(a))];await controls.file.onchange();
 assert.equal(body.value,a);assert.equal(stored,undefined);
 body.selectionStart=1601;body.selectionEnd=a.length;
 controls['file-selection'].onclick();assert.equal(body.value,'selected');
 await submit({title:'lab',body:body.value});
 assert.deepEqual(stored,{title:'lab',body:'selected'});assert.deepEqual(staged,{id:'doc',title:'lab'});
 await submit({title:'lab',body:a});assert.equal(stored.body.length,1600);
 context.loading++;await assert.rejects(submit({title:'lab',body:'other'}),/Chat or attachments changed/);
 assert.equal(stored.body.length,1600);
 console.log('Local imports passed. UTF-8, caption and source formats, ZIP bounds, integrity, passage selection and stale attachment checks.');
}
testLocalImports().catch(e=>{console.error(e);process.exitCode=1});
