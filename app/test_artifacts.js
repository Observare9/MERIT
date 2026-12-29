'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),zlib=require('node:zlib');
let list=[],saved=null,blob=null,released=0,closed=0;
const f={
 window:{},TextEncoder,Blob,atob,
 menu:(title,items)=>{assert.equal(title,'Save answer');list=items},
 cmd:(label,icon,run,name)=>({label,run,name}),
 dialog:{close:()=>closed++},
 document:{createElement(tag){
  assert.equal(tag,'a');return {click(){assert.equal(this.href,'blob:local');saved=this.download}};
 }},
 URL:{createObjectURL:b=>{blob=b;return 'blob:local'},revokeObjectURL:url=>{assert.equal(url,'blob:local');released++}},
 setTimeout:fn=>fn()
};
vm.runInNewContext(fs.readFileSync('web/artifacts.js','utf8'),f);
const {button,open}=f.window.MeritArtifacts;
function options(text){
 const count=closed;
 saved=blob=null;open(text);
 assert.equal(closed,count);assert.equal(saved,null);assert.equal(blob,null);
 return Array.from(list,it=>it.name);
}
async function save(name,mime){
 const i=list.find(it=>it.name===name);
 assert.ok(i,name);
 const prev=closed;
 i.run();
 assert.equal(released,prev+1);assert.equal(closed,released);assert.equal(saved,name);
 assert.equal(blob.type,mime);
 return Buffer.from(await blob.arrayBuffer());
}
// Check directory offsets and checksums independently from the writer.
function files(buffer){
 const end=buffer.length-22,parts=new Map();
 assert.equal(buffer.readUInt32LE(end),0x06054b50);
 let cursor=buffer.readUInt32LE(end+16);
 assert.equal(cursor+buffer.readUInt32LE(end+12),end);
 for(let n=buffer.readUInt16LE(end+10);n>0;n--){
  assert.equal(buffer.readUInt32LE(cursor),0x02014b50);
  const pos=buffer.readUInt32LE(cursor+42),len=buffer.readUInt16LE(cursor+28);
  assert.equal(buffer.readUInt32LE(pos),0x04034b50);
  const name=buffer.toString('utf8',cursor+46,cursor+46+len);
  assert.equal(buffer.toString('utf8',pos+30,pos+30+len),name);
  const start=pos+30+len,payload=buffer.subarray(start,start+buffer.readUInt32LE(cursor+24));
  if(zlib.crc32)assert.equal(zlib.crc32(payload),buffer.readUInt32LE(cursor+16));
  parts.set(name,payload.toString('utf8'));
  cursor+=46+len;
 }
 assert.equal(cursor,end);
 assert.ok(parts.has('[Content_Types].xml'));
 assert.ok(parts.has('_rels/.rels'));
 return parts;
}
(async()=>{
 assert.equal(button('1" onclick="'), '');assert.equal(button(-1),'');
 assert.match(button(53,true),/data-save-answer="53" data-revised/);
 assert.doesNotMatch(button(1),/data-revised/);
 assert.throws(()=>open(''),/complete answer/);
 assert.throws(()=>open('x'.repeat(65537)),/65,536/);
 const base=['MERIT-answer.docx','MERIT-answer.md','MERIT-answer.txt'];
 const sample='# Sensor report\n\n**Pump** <w:evil/> & ⚙\n- café\n\x60\x60\x60js\nalert("hi")\n\x60\x60\x60\n[link](file:///private)';
 assert.deepEqual(options(sample),base);
 const raw=await save(base[2],'text/plain;charset=utf-8');assert.equal(raw.toString(),sample);
 const md=await save(base[1],'text/markdown;charset=utf-8');assert.deepEqual(md,raw);
 const type='application/vnd.openxmlformats-officedocument.';
 const doc=files(await save(base[0],type+'wordprocessingml.document'));
 assert.equal(doc.size,3);assert.match(doc.get('word/document.xml'),/Pump.*&lt;w:evil\/&gt; &amp; ⚙/s);
 assert.match(doc.get('word/document.xml'),/w:outlineLvl/);
 assert.doesNotMatch(doc.get('_rels/.rels'),/private/);
 const report='|Code|Reading|\n|---|:---:|\n|003|=SUM(A1:A2)|\n|PLC|A\\|B|\n\n'+
  '\x60\x60\x60csv\nid,value\n1,"comma, \n""quote"""\n\x60\x60\x60\n'+
  '\x60\x60\x60json\n{"a":9007199254740993}\n\x60\x60\x60';
 const names=options(report);
 assert.equal(names.length,6);
 const workbook=async suffix=>{
  const x=files(await save('MERIT-answer'+suffix+'.xlsx',type+'spreadsheetml.sheet'));
  assert.equal(x.size,5);
  assert.match(x.get('xl/workbook.xml'),/name="Answer"/);
  return x.get('xl/worksheets/sheet1.xml');
 };
 assert.match(await workbook('-2'),/comma, \n"quote"/);
 const grid=await workbook('');
 assert.match(grid,/003/);assert.match(grid,/inlineStr.*=SUM\(A1:A2\)/);assert.match(grid,/A\|B/);
 assert.doesNotMatch(grid,/<f>|<formula/);
 const formatted=files(await save(base[0],type+'wordprocessingml.document'));
 assert.match(formatted.get('word/document.xml'),/<w:tbl>.*<w:tblHeader\/>.*A\|B.*<\/w:tbl>/s);
 assert.equal((await save('MERIT-answer.json','application/json')).toString().trim(),'{"a":9007199254740993}');
 assert.deepEqual(options('|a|b|\n|--|--|\n|1|2|3|'),base);
 assert.deepEqual(options('\x60\x60\x60csv\na,b\n"c,d\n\x60\x60\x60'),base);
 assert.deepEqual(options('{"a":bad}'),base);
 const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aZkAAAAASUVORK5CYII=';
 assert.deepEqual(options('![../../image.exe](data:image/png;base64,'+png+')'),['MERIT-answer.png',...base]);
 assert.deepEqual(await save('MERIT-answer.png','image/png'),Buffer.from(png,'base64'));
 for(const mime of ['text/html','image/svg+xml','video/mp4','audio/wav','image/jpeg','application/pdf'])
  assert.deepEqual(options('[download](data:'+mime+';base64,'+png+')'),base);
 assert.deepEqual(options('[network](https://example.invalid/video.mp4) [path](../report.docx)'),base);
 assert.deepEqual(options('\x60\x60\x60\n![x](data:image/png;base64,'+png+')\n\x60\x60\x60'),base);
 assert.deepEqual(options('\x60\x60\x60csv\na,b\n1,2'),base);
 for(const [type,header,ext] of [['video/mp4','\0\0\0\x14ftypisom','mp4'],['video/webm','\x1a\x45\xdf\xa3webm00','webm'],['audio/wav','RIFFxxxxWAVE','wav']]){
  const data=Buffer.from(header,'latin1');
  const name='MERIT-answer.'+ext;
  assert.deepEqual(options('[file](data:'+type+';base64,'+data.toString('base64')+')'),[name,...base]);
  assert.deepEqual(await save(name,type),data);
 }
 assert.equal(options(('![png](data:image/png;base64,'+png+')').repeat(20)).length,11);
 console.log('Answer downloads passed. Inert local Word and Excel, text, JSON, embedded media, click-only downloads and bounded saves.');
})().catch(e=>{console.error(e);process.exitCode=1});
