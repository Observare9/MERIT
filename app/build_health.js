'use strict';
const fs=require('node:fs');
const {stripTypeScriptTypes}=require('node:module');
const source=fs.readFileSync('web/health.ts','utf8').replace(/\r\n/g,'\n');
const js="'use strict';\n// Generated from web/health.ts with node build_health.js\n"+
  stripTypeScriptTypes(source).replace(/[ \t]+$/gm,'').replace(/\n{3,}/g,'\n\n').trim()+'\n';
if(process.argv.includes('--check')){
 if(js!==fs.readFileSync('web/health.js','utf8').replace(/\r\n/g,'\n'))throw Error('Rebuild web/health.js');
}else fs.writeFileSync('web/health.js',js);
