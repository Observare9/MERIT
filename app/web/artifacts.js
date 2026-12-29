'use strict';
// Only saved answer text enters this module. Model output is never fetched
// or executed. Downloads require a format choice and use fixed filenames.
(() => {
 const xml=s=>s.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]/g,'\ufffd')
   .replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
 const office='application/vnd.openxmlformats-officedocument.';
 const rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
 const relationships=(type,path)=>'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+
  '<Relationship Id="rId1" Type="'+rel+'/'+type+'" Target="'+path+'"/></Relationships>';

 // A small uncompressed ZIP writer for fixed, locally generated XML parts.
 // No external targets, formula nodes, user-supplied filenames or embedded objects.
 function packageFile(kind,parts){
  const bytes=new TextEncoder(),data=[],directory=[];
  const doc=kind==='word',main=doc?'word/document.xml':'xl/workbook.xml';
  const type=doc?'wordprocessingml.document':'spreadsheetml.sheet';
  const types='<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'+
   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'+
   '<Default Extension="xml" ContentType="application/xml"/>'+
   '<Override PartName="/'+main+'" ContentType="'+office+type+'.main+xml"/>'+
   (doc?'':'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="'+office+'spreadsheetml.worksheet+xml"/>')+'</Types>';
  const entries=Object.entries({'[Content_Types].xml':types,'_rels/.rels':relationships('officeDocument',main),...parts});
  let offset=0,size=0;
  for(const [path,body] of entries){
   const name=bytes.encode(path),payload=bytes.encode(body);
   let crc=-1;
   for(const b of payload){
    crc^=b;
    for(let bit=0;bit<8;bit++)crc=(crc>>>1)^((crc&1)?0xedb88320:0);
   }
   const record=new DataView(new ArrayBuffer(30));
   record.setUint32(0,0x04034b50,true);
   record.setUint16(4,20,true);
   record.setUint16(12,33,true); // January 1, 1980
   record.setUint32(14,~crc,true);
   record.setUint32(18,payload.length,true);
   record.setUint32(22,payload.length,true);
   record.setUint16(26,name.length,true);
   const index=new DataView(new ArrayBuffer(46));
   index.setUint32(0,0x02014b50,true);
   index.setUint16(4,20,true);
   new Uint8Array(index.buffer,6,26).set(new Uint8Array(record.buffer,4));
   index.setUint32(42,offset,true);
   directory.push(index,name);
   data.push(record,name,payload);
   offset+=30+name.length+payload.length;
   size+=46+name.length;
  }
  const end=new DataView(new ArrayBuffer(22));
  end.setUint32(0,0x06054b50,true);
  end.setUint16(8,entries.length,true);
  end.setUint16(10,entries.length,true);
  end.setUint32(12,size,true);
  end.setUint32(16,offset,true);
  return new Blob([...data,...directory,end],{type:office+type});
 }

 function word(text){
  let code=false;
  const lines=text.replace(/\r\n?/g,'\n').split('\n');
  const body=[];
  for(let pos=0;pos<lines.length;pos++){
   const line=lines[pos];
   if(/^\s*\x60{3}/.test(line)){code=!code;continue}
   if(!code&&!line.trim())continue;
   const rows=!code&&markdownTable(lines,pos);
   if(rows&&rows[0].length<=8){
    const width=Math.floor(8640/rows[0].length);
    const grid='<w:gridCol w:w="'+width+'"/>'.repeat(rows[0].length);
    const cells=rows.map((row,i)=>'<w:tr>'+(i===0?'<w:trPr><w:tblHeader/></w:trPr>':'')+
     row.map(cell=>'<w:tc><w:tcPr><w:tcW w:w="'+width+'" w:type="dxa"/><w:shd w:fill="'+
      (i===0?'DDE8F2':i%2?'F5F7FA':'FFFFFF')+'"/></w:tcPr><w:p><w:r>'+
      (i===0?'<w:rPr><w:b/></w:rPr>':'')+'<w:t xml:space="preserve">'+xml(cell)+'</w:t></w:r></w:p></w:tc>').join('')+'</w:tr>');
    body.push('<w:tbl><w:tblPr><w:tblW w:w="8640" w:type="dxa"/></w:tblPr><w:tblGrid>'+grid+'</w:tblGrid>'+cells.join('')+'</w:tbl><w:p/>');
    pos+=rows.length;continue;
   }
   const heading=!code&&line.match(/^(#{1,6})\s+(.+)$/);
   const value=code?line:heading?heading[2]:line.replace(/^\s*[-*+]\s+/,'• ');
   const size=heading?[36,30,26,24,24,24][heading[1].length-1]:code?19:22;
   const font=code?'Consolas':'Calibri';
   const para=heading?'<w:keepNext/><w:spacing w:before="180" w:after="120"/><w:outlineLvl w:val="'+(heading[1].length-1)+'"/>':
    code?'<w:shd w:fill="F0F3F6"/><w:spacing w:after="0"/>':'<w:spacing w:after="120" w:line="288" w:lineRule="auto"/>';
   const runs=(code?[value]:value.split(/(\*\*[^*]+\*\*)/g)).map(s=>{
    const bold=!code&&s.length>4&&s.startsWith('**')&&s.endsWith('**');
    const content=xml(bold?s.slice(2,-2):s).replaceAll('\t','</w:t><w:tab/><w:t xml:space="preserve">');
    return '<w:r><w:rPr><w:rFonts w:ascii="'+font+'" w:hAnsi="'+font+'"/>'+
     (heading||bold?'<w:b/>':'')+'<w:sz w:val="'+size+'"/></w:rPr><w:t xml:space="preserve">'+content+'</w:t></w:r>';
   }).join('');
   body.push('<w:p><w:pPr>'+para+'</w:pPr>'+runs+'</w:p>');
  }
  return packageFile('word',{'word/document.xml':'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'+
   '<w:body>'+body.join('')+'<w:sectPr><w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080" w:header="540" w:footer="540" w:gutter="0"/></w:sectPr></w:body></w:document>'});
 }

 function sheet(rows){
  const ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main';
  // Literal strings preserve leading zeros, dates and untrusted formula-like values.
  const values=rows.map((row,i)=>'<row r="'+(i+1)+'">'+row.map(cell=>{
   const literal=xml(cell).replace(/_x[0-9a-f]{4}_/gi,s=>'_x005F_'+s.slice(1));
   return '<c t="inlineStr"><is><t xml:space="preserve">'+literal+'</t></is></c>';
  }).join('')+'</row>').join('');
  const widths=rows[0].map((_,j)=>{
   let width=12;
   for(const row of rows)width=Math.min(55,Math.max(width,row[j].length+3));
   return '<col min="'+(j+1)+'" max="'+(j+1)+'" width="'+width+'" customWidth="1"/>';
  }).join('');
  return packageFile('sheet',{
   'xl/workbook.xml':'<workbook xmlns="'+ns+'" xmlns:r="'+rel+'"><sheets><sheet name="Answer" sheetId="1" r:id="rId1"/></sheets></workbook>',
   'xl/_rels/workbook.xml.rels':relationships('worksheet','worksheets/sheet1.xml'),
   'xl/worksheets/sheet1.xml':'<worksheet xmlns="'+ns+'"><cols>'+widths+'</cols><sheetData>'+values+'</sheetData></worksheet>'
  });
 }

 // A partial or ragged table is left intact in the text formats.
 function table(rows){
  const width=rows[0]?.length;
  return rows.length>=2&&width>=2&&width<=128&&width*rows.length<=16384&&
   rows.every(row=>row.length===width&&row.every(c=>c.length<=32767))?rows:null;
 }
 function markdownTable(lines,pos){
  if(!lines[pos+1]?.includes('|')||!lines[pos].includes('|'))return null;
  const cells=line=>line.trim().replace(/^\||\|$/g,'').split(/(?<!\\)\|/).map(v=>v.trim().replaceAll('\\|','|'));
  const rule=cells(lines[pos+1]);
  if(rule.length<2||!rule.every(v=>/^:?-+:?$/.test(v)))return null;
  const rows=[cells(lines[pos])];
  if(rows[0].length!==rule.length)return null;
  for(let i=pos+2;i<lines.length&&lines[i].includes('|');i++){
   const row=cells(lines[i]);
   if(row.length!==rule.length||row.every(v=>/^:?-+:?$/.test(v)))return null;
   rows.push(row);
  }
  return table(rows);
 }
 function delimited(text,sep){
  const rows=[];
  let row=[],cell='',quoted=false,closed=false;
  for(let i=0;i<text.length;i++){
   const c=text[i];
   if(quoted){
    if(c!=='"')cell+=c;
    else if(text[i+1]==='"'){cell+='"';i++}
    else{quoted=false;closed=true}
   }else if(c===sep||c==='\n'){
    row.push(cell);cell='';closed=false;
    if(c==='\n'){rows.push(row);row=[]}
   }else if(closed)return null;
   else if(c==='"'){
    if(cell)return null;
    quoted=true;
   }else cell+=c;
  }
  if(quoted)return null;
  if(row.length||closed||cell)rows.push([...row,cell]);
  return table(rows);
 }
 function resultFiles(text){
  const files=[];
  const add=(label,ext,make)=>{
   if(files.length>=8)return;
   const n=files.filter(f=>f.ext===ext).length+1;
   files.push({label:label+(n>1?' '+n:''),ext,name:'MERIT-answer'+(n>1?'-'+n:'')+'.'+ext,make});
  };
  const asJson=value=>{
   try{JSON.parse(value)}catch{return}
   add('JSON','json',()=>new Blob([value],{type:'application/json'}));
  };
  const asTable=rows=>{if(rows)add('Excel workbook','xlsx',()=>sheet(rows))};
  const normalized=text.replace(/\r\n?/g,'\n');
  if(/^\s*[\[{]/.test(normalized))asJson(text);
  const lines=normalized.split('\n');
  for(let i=0;i<lines.length&&files.length<8;i++){
   if(/^\s*\x60{3}/.test(lines[i])){
    const lang=lines[i].trim().slice(3).trim().toLowerCase();
    const start=i;
    while(++i<lines.length&&!/^\s*\x60{3}\s*$/.test(lines[i])){}
    const value=lines.slice(start+1,i).join('\n');
    lines.fill('',start,i+1);
    if(i===lines.length)break;
    if(lang==='json')asJson(value+'\n');
    if(lang==='csv'||lang==='tsv')asTable(delimited(value,lang==='csv'?',':'\t'));
    continue;
   }
   const rows=markdownTable(lines,i);
   if(rows){asTable(rows);i+=rows.length}
  }
  const prose=lines.join('\n');
  for(const match of prose.matchAll(/\]\(data:([a-z]+\/[a-z0-9-]+);base64,([A-Za-z0-9+/]+={0,2})\)/g)){
   if(files.length>=8)break;
   const [,type,raw]=match;
   if(raw.length%4||raw.length<12)continue;
   let bytes;
   try{bytes=atob(raw)}catch{continue}
   // Only offer known media signatures. Never generate active HTML or SVG downloads.
   const media={
    'image/png':['PNG image','png',bytes.startsWith('\x89PNG\r\n\x1a\n')],
    'image/jpeg':['JPEG image','jpg',bytes.startsWith('\xff\xd8\xff')],
    'image/webp':['WebP image','webp',bytes.startsWith('RIFF')&&bytes.slice(8,12)==='WEBP'],
    'image/gif':['GIF image','gif',/^GIF8[79]a/.test(bytes)],
    'audio/wav':['WAV audio','wav',bytes.startsWith('RIFF')&&bytes.slice(8,12)==='WAVE'],
    'video/mp4':['MP4 video','mp4',bytes.slice(4,8)==='ftyp'&&/^(isom|iso[2-9]|mp4[12]|avc1)$/.test(bytes.slice(8,12))],
    'video/webm':['WebM video','webm',bytes.startsWith('\x1a\x45\xdf\xa3')&&bytes.slice(0,128).includes('webm')]
   }[type];
   if(media?.[2])add(media[0],media[1],()=>new Blob([Uint8Array.from(bytes,c=>c.charCodeAt(0))],{type}));
  }
  return files;
 }
 function open(text){
  if(typeof text!=='string'||!text.trim()||text.length>65536)throw Error('Choose a complete answer of up to 65,536 characters.');
  const files=[
   ...resultFiles(text),
   {label:'Word document',name:'MERIT-answer.docx',make:()=>word(text)},
   {label:'Markdown',name:'MERIT-answer.md',make:()=>new Blob([text],{type:'text/markdown;charset=utf-8'})},
   {label:'Plain text',name:'MERIT-answer.txt',make:()=>new Blob([text],{type:'text/plain;charset=utf-8'})}
  ];
  menu('Save answer',files.map(file=>cmd(file.label,'save',()=>{
   const url=URL.createObjectURL(file.make());
   try{
    const a=document.createElement('a');a.href=url;a.download=file.name;a.click();
    dialog.close();
   }finally{setTimeout(()=>URL.revokeObjectURL(url),15000)}
  },file.name)));
 }
 function button(seq,revised=false){
  if(!Number.isSafeInteger(seq)||seq<1)return '';
  return '<button type="button" class="link talk-copy" data-save-answer="'+seq+'"'+(revised?' data-revised':'')+'>Save answer</button>';
 }
 window.MeritArtifacts=Object.freeze({button,open});
})();
