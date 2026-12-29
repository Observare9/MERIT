'use strict';
// Exercise picker contracts without a browser, external providers or a journal.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const providers=[
 ['chatgpt','gpt-6.3-astra','plan'],['claude','claude-opus-5-6','plan'],
 ['agy','default','agent'],['codex','default','agent'],['ollama','<local>','local'],
 ['openai','gpt-6.3-astra','api'],['other','Cloud','api'],
 ['agy','gemini-4-neon','agent'],['hermes','default','agent']
].map(([provider,model,access])=>({provider,model,access,id:provider+':'+model,name:provider+' · '+model,
 efforts:provider==='hermes'?['default']:['default','low','high']}));
const [gpt,claude,agy,codex,ollama,api]=providers;
const elements={};
const button=()=>({dataset:{},setAttribute(k,v){this[k]=v},firstElementChild:{},focus(){}});
const add=el=>{elements[el.id]=el};
const state={providers,rooms:{},runs:[],projects:[]};
const destination={
  value:'ask:'+gpt.id, before:add,
  options:[...providers.map(p=>'ask:'+p.id),'pair','hermes','note','team','lookup','brief'].map(value=>({value}))
};
const inputs=()=>elements['mp-people'].inputs;
const efforts=new Map();
const mock={
  effortFor:id=>efforts.get(id)||'default',
  saveEffort:(id,value)=>efforts.set(id,value),
  state,current:null,responding:false,busy:false,document:{createElement:button},
  $:k=>elements[k],window:{},rid:()=>mock.current?.run.id,guard:f=>f,destination,
  esc:value=>String(value).replaceAll('<','&lt;').replaceAll('>','&gt;'),
  icon:()=>'',innerWidth:1200,message:{value:'',focus(){}},resize(){},
  dialog:{close(){}},exitTo:f=>f,cmd:(label,ic,run)=>({label,run}),
  menu:(name,items)=>{mock.menuItems=items.filter(Boolean)},
  modal:(title,html,action,submit)=>{
    mock.html=html;
    mock.submit=submit;
    for (const k of Object.keys(elements))if(k.startsWith('mp-')&&!['mp-trigger','mp-projects','mp-effort'].includes(k))delete elements[k];
    for (const [,id] of html.matchAll(/ id="([^"]+)"/g))elements[id]=button();
    const box=elements['mp-people']||elements['mp-levels']||elements['mp-list'];
    if(box){
      box.inputs=Array.from(html.matchAll(/data-member="(\d+)"( checked)?/g),
        ([,member,checked])=>({dataset:{member},checked:!!checked,disabled:false}));
      box.rows=Array.from(html.matchAll(/data-index="(\d+)"/g),([,index])=>({dataset:{index},hidden:false}));
      box.levels=Array.from(html.matchAll(/data-effort="(\d+)"[^>]*>[\s\S]*?value="([^"]+)" selected/g),
         ([,effort,value])=>({dataset:{effort},value}));
      box.querySelectorAll=select=>({'details':[],'[data-index]':box.rows,'[data-effort]':box.levels,
           'input[data-member]':box.inputs}[select]||[]);
    }
  },
  api:async(path,payload)=>{
    if(path==='state')return state;
    assert.equal(path,'room');
    mock.created=JSON.parse(JSON.stringify(payload));
    return {run:'created'};
  },
  select:async id=>{mock.current={run:{id}};mock.message.value=''},
  setDest:v=>destination.value=v
};
elements.submit=button();elements.search={after:add};
vm.runInNewContext(fs.readFileSync('web/picker.js','utf8'),mock);
const ui=mock.window.MeritPicker;
async function test(){
  for(const family of ['opus','sonnet','haiku','fable']){
    assert.equal(ui.display({provider:'claude',model:family}),'Claude '+family[0].toUpperCase()+family.slice(1)+' (alias)');
  }
  assert.equal(destination.hidden,true);
  assert.equal(elements['mp-trigger'].firstElementChild.textContent,'GPT-6.3 Astra');
  ui.open();
  for(const s of ['ChatGPT','Claude','Gemini','Antigravity','Codex','Harness Link','Hermes','Vagabonds','Actions','Metered API'])assert.ok(mock.html.includes(s),s);
  assert.ok(!mock.html.includes('<local>'));
  const search=elements['mp-query'],list=elements['mp-list'];
  search.value='neon 4';search.oninput();
  assert.deepEqual(list.rows.filter(row=>!row.hidden).map(row=>row.dataset.index),['7']);
  search.value='missing';search.oninput();assert.equal(elements['mp-empty'].hidden,false);
  search.value='';search.oninput();assert.equal(list.rows.filter(row=>!row.hidden).length,providers.length);
  const click=dataset=>elements['mp-chooser'].onclick({target:{closest:()=>({dataset})}});
  click({choice:'7'});assert.equal(destination.value,'ask:agy:gemini-4-neon');
  click({choice:'1'});
  assert.equal(destination.value,'ask:'+claude.id);
  ui.sync();elements['mp-effort'].onclick();
  assert.equal(elements['mp-levels'].levels.length,1);
  elements['mp-levels'].levels[0].value='high';mock.submit();
  assert.equal(efforts.get(claude.id),'high');
  ui.sync();assert.equal(elements['mp-effort'].dataset.level,'High');
  ui.efforts();elements['mp-levels'].levels[0].value='unknown';
  assert.throws(()=>mock.submit(),/supported/);
  destination.value='ask:'+api.id;
  ui.sync();assert.match(elements['mp-trigger'].firstElementChild.textContent,/API/);
  ui.open();click({pick:'create'});
  assert.ok(inputs().every(x=>!x.checked),'Never preselect a metered provider.');
  assert.ok(elements.submit.disabled);
  for(const x of inputs())x.checked=['1','2'].includes(x.dataset.member);
  elements['mp-people'].levels.find(x=>x.dataset.effort==='0').value='high';
  elements['mp-people'].levels.find(x=>x.dataset.effort==='2').value='low';
  elements['mp-people'].onchange();
  assert.ok(!elements.submit.disabled);
  elements['mp-glass'].onclick();
  assert.ok(inputs().every(x=>x.checked&&x.disabled));
  elements['mp-glass'].onclick();
  elements['mp-select'].onclick();
  assert.deepEqual(inputs().filter(x=>x.checked).map(x=>x.dataset.member),['1','2']);
  await mock.submit({chatTitle:'  Existing subscriptions  '});
  assert.deepEqual(mock.created,{mode:'selected',members:[claude.id,agy.id],title:'Existing subscriptions'});
  assert.equal(efforts.has(gpt.id),false);assert.equal(efforts.get(agy.id),'low');
  state.rooms.created={mode:'selected',members:[agy.id,claude.id],unavailable:['<old>']};
  ui.open();
  assert.ok(mock.html.includes('Antigravity'));
  assert.ok(mock.html.includes('Claude Opus 5.6'));
  assert.ok(mock.html.includes('&lt;old&gt;'));
  assert.doesNotMatch(mock.html,/ChatGPT|Vagabonds|Codex/);
  assert.deepEqual(Array.from(ui.members(),p=>p.id),[claude.id,agy.id]);
  const stale=state.rooms.created.members;
  state.rooms.created.members=[agy.id];
  assert.throws(()=>click({choice:'0'}),/no longer available/);
  state.rooms.created.members=stale;
  let assignments=0;
  mock.window.MeritTeam={assign(){assignments++}};
  destination.value='team';ui.sync();ui.efforts();
  assert.equal(elements['mp-levels'].levels.length,2);
  assert.doesNotMatch(mock.html,/ChatGPT|Vagabonds|Codex/);
  elements['mp-levels'].levels[0].value='default';elements['mp-assign'].onclick();
  assert.equal(assignments,1);
  assert.equal(efforts.get(claude.id),'default');
  state.rooms.created.mode='archive';ui.open();
  assert.equal(ui.members().length,0);
  assert.ok(!mock.html.includes('data-choice'));
  ui.start();elements['mp-glass'].onclick();await mock.submit({chatTitle:''});
  assert.deepEqual(mock.created,{mode:'glass',members:providers.map(p=>p.id),title:'New chat'});
  ui.projects();mock.menuItems[0].run();
  inputs()[0].checked=true;
  await mock.submit({projectName:'Workshop'});
  assert.deepEqual(mock.created,{mode:'selected',members:[gpt.id],project_name:'Workshop',title:'Workshop'});
  state.projects=[{id:'team1',name:'Workshop',mode:'selected',members:[codex.id,ollama.id]}];
  state.runs=[{id:'created',title:'A',created:'2026-01-01'}];state.rooms.created.project='team1';mock.date=()=> 'Jan';
  ui.projects();mock.menuItems[1].run();assert.equal(mock.menuItems[1].label,'A');
  ui.openProject();assert.equal(mock.menuItems[0].label,'New chat in project');
  mock.menuItems[0].run();await mock.submit({chatTitle:'B'});
  assert.deepEqual(mock.created,{project:'team1',title:'B'});
  state.projects[0].members=[];
  ui.projects();mock.menuItems[1].run();assert.equal(mock.menuItems[0].label,'A');
  console.log('Passed model and version search, audience, effort, role shortcut, metered choice, Glass House and project checks.');
}
test().catch(e=>{console.error(e);process.exitCode=1});
