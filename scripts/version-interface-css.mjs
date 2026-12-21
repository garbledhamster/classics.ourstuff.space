import {readFileSync, writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';

const root=new URL('../',import.meta.url);
const htmlPath=new URL('index.html',root),shellPath=new URL('assets/js/classics/study-shell.js',root);
const html=readFileSync(htmlPath,'utf8'),shell=readFileSync(shellPath,'utf8');
const hash=bytes=>createHash('sha256').update(bytes).digest('hex').slice(0,16);
const readerPath=new URL('assets/js/classics/audiobook-reader.js',root);
const reader=readFileSync(readerPath,'utf8');
const catalog='catalog.json?v='+hash(readFileSync(new URL('assets/reader/catalog.json',root)));
const catalogPattern=/(new URL\(')catalog\.json(?:\?[^']*)?(', mediaRoot\))/g;
if([...reader.matchAll(catalogPattern)].length!==1)throw new Error('Expected one Classics catalog resource');
const nextReader=reader.replace(catalogPattern,(_,prefix,suffix)=>prefix+catalog+suffix);
// Refresh the small presentation chain from leaf to entry. Original data,
// auth and application-module request construction remains unchanged.
const versions=[catalog];
let nextShell=shell;
for(const name of ['browse-controls.js','audiobook-reader.js']){
  const localPath='./'+name;
  const importPattern=/(\bfrom\s*['"])(\.\/[\w-]+\.js)(?:\?[^'"]*)?(['"])/g;
  const matches=[...nextShell.matchAll(importPattern)].filter(match=>match[2]===localPath);
  if(matches.length!==1)throw new Error('Expected one presentation import: '+name);
  const bytes=name==='audiobook-reader.js'?nextReader:readFileSync(new URL('assets/js/classics/'+name,root));
  const expected=localPath+'?v='+hash(bytes);
  const [full,prefix,,suffix]=matches[0];
  nextShell=nextShell.replace(full,prefix+expected+suffix);
  versions.push(expected);
}
const entries=[
  ['assets/css/study-workspace.css','href',readFileSync(new URL('assets/css/study-workspace.css',root))],
  ['assets/css/audiobook-reader.css','href',readFileSync(new URL('assets/css/audiobook-reader.css',root))],
  ['assets/js/classics/study-shell.js','src',nextShell],
];
let next=html;
for(const[path,attribute,bytes]of entries){
  const expected=path+'?v='+hash(bytes);
  const escaped=path.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  const pattern=new RegExp(attribute+'="'+escaped+'(?:\\?[^\"]*)?"','g');
  if([...next.matchAll(pattern)].length!==1)throw new Error('Expected one interface resource: '+path);
  next=next.replace(pattern,attribute+'="'+expected+'"');versions.push(expected);
}
if(process.argv.includes('--write')){
  if(nextReader!==reader)writeFileSync(readerPath,nextReader);
  if(nextShell!==shell)writeFileSync(shellPath,nextShell);
  if(next!==html)writeFileSync(htmlPath,next);
  console.log(versions.join('\n'));
}else if(next!==html||nextShell!==shell||nextReader!==reader){
  console.error('Interface presentation changed. Run node scripts/version-interface-css.mjs --write before release.');process.exitCode=1;
}else console.log('Interface presentation versions are current:\n'+versions.join('\n'));
