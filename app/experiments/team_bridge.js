'use strict';
const fs=require('node:fs'),vm=require('node:vm'),readline=require('node:readline');
const lines=readline.createInterface({input:process.stdin,terminal:false})[Symbol.asyncIterator]();
async function api(path,p){console.log(JSON.stringify([path,p]));return JSON.parse((await lines.next()).value)}
async function main(){
 const {people,run,state}=await api('fixture');
 const $elements={},noop=()=>{},$=id=>$elements[id]??={addEventListener:noop,checked:false,value:''};
 const fixture={window:{},state:null,bind:noop,$,rid:()=>run,roomProviders:()=>people,loading:1,
 current:{room:{members:people.map(p=>p.id),mode:'selected',unavailable:[]},events:[]},
 historyOn:false,libraryOn:false,responding:false,attached:[],activeSkill:'',message:{value:'design'},destination:{value:'team'},esc:String,encode:String,
 dialog:{close:noop},crypto:{randomUUID:()=>require('node:crypto').randomUUID()},resize:noop,drawAttached:noop,render:noop,
 drafts:new Map(),notify:()=>{},refresh:noop,byID:k=>people.find(p=>p.id===k),effortFor:()=> 'default',
 tab:'all',modal:(title,html,label,fn)=>{fixture.start=fn;fixture.html=html;fixture.dialog.open=true},api};
 vm.runInNewContext(fs.readFileSync('web/team.js','utf8'),fixture);
 fixture.state={desktop:true,isolated_text:state.isolated_text,isolated_team:state.isolated_team,epoch:state.epoch,receipt_lookup:true};
 const talk=fixture.window.MeritTalk;
 if(!talk.handles('design'))throw Error('Team routing not reached');
 await talk.send('design',true);
 if(!fixture.html?.includes('Isolate both clients'))throw Error('No checkbox');
 $('limit').value='3';$('limit').onchange();
 $('isolate-team').checked=true;$('isolate-team').onchange();$('share-route').checked=true;
 await fixture.start();
 await api('done');
}
main().then(()=>process.exit(0)).catch(e=>{console.error(e);process.exit(1)})
