const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const root=path.resolve(__dirname,'..'),payload=path.join(root,'runtime','payload');
const zip=require('./zip.cjs');
function sha(data){return crypto.createHash('sha256').update(data).digest('hex');}
function checkWheelMember(entry){
 if((entry.attrs>>>16&0o170000)===0o120000)throw Error('Symlink wheel entry: '+entry.name);
 const parts=entry.name.split('/'),data=parts.findIndex(part=>part.endsWith('.data'));
 // Retain packaged script resources unchanged under vendor/<dist>.data/scripts.
 // They are not spread into bin or placed on PATH; other spread schemes need
 // an explicit installer and remain rejected.
 if(data>=0&&(data!==0||parts[1]!=='scripts'))throw Error('Unsupported wheel spread scheme: '+entry.name);
}
function verifyCertificates(){
 const directory=path.join(root,'python','certs'),source=JSON.parse(fs.readFileSync(path.join(directory,'source.json'),'utf8'));
 for(const item of source.files){
  if(!['cacert.pem','LICENSE'].includes(item.bundled_path))throw Error('Invalid certificate inventory');
  const data=fs.readFileSync(path.join(directory,item.bundled_path));
  const blob=crypto.createHash('sha1').update(Buffer.from('blob '+data.length+'\0')).update(data).digest('hex');
  if(sha(data)!==item.sha256||blob!==item.git_blob_sha)throw Error('Certificate checksum mismatch: '+item.bundled_path);
 }
 if(!source.files.some(item=>item.bundled_path==='cacert.pem'))throw Error('CA inventory missing');
}
function verifyPayload(){
 verifyCertificates();
 const manifest=JSON.parse(fs.readFileSync(path.join(root,'runtime','payload-manifest.json'),'utf8'));
 const names=new Set();let total=0;
 for(const item of manifest.files){
  if(!item.path||item.path.includes('\\')||item.path.startsWith('/')||item.path.includes(':')||item.path.split('/').some(x=>!x||x==='..'||x==='.')||names.has(item.path))throw Error('Invalid runtime inventory path');
  names.add(item.path);const source=path.join(payload,...item.path.split('/'));
  if(!fs.lstatSync(source).isFile())throw Error('Runtime payload must use regular files: '+item.path);
  const data=fs.readFileSync(source);if(data.length!==item.size||sha(data)!==item.sha256)throw Error('Runtime payload checksum mismatch: '+item.path);
  total+=data.length;
 }
 const queue=[''];while(queue.length){const relative=queue.pop();for(const item of fs.readdirSync(path.join(payload,relative),{withFileTypes:true})){
  const next=relative?relative+'/'+item.name:item.name;
  if(item.isDirectory())queue.push(next);else if(!item.isFile()||!names.has(next))throw Error('Unexpected runtime payload entry: '+next);
 }}
 for(const required of ['bin/python3.12','lib/python3.12/encodings/__init__.py','lib/python3.12/LICENSE.txt'])if(!names.has(required))throw Error('Missing runtime file: '+required);
 const elf=fs.readFileSync(path.join(payload,'bin','python3.12'));
 if(elf.length<64||elf.readUInt32BE(0)!==0x7f454c46||elf[4]!==2||elf[5]!==1||elf.readUInt16LE(18)!==183)throw Error('Expected AArch64 ELF runtime');
 return {manifest,files:names.size,bytes:total};
}
function prepare(stage){
 const verified=verifyPayload();
 const expected=path.join(root,'.hnp-work','opendirectorruntime');if(path.resolve(stage)!==expected)throw Error('Refusing unexpected staging directory');
 // Recreate only this generated directory; never touch source or signing directories.
 fs.rmSync(expected,{recursive:true,force:true});fs.mkdirSync(expected,{recursive:true});
 for(const item of verified.manifest.files){const destination=path.join(expected,...item.path.split('/'));fs.mkdirSync(path.dirname(destination),{recursive:true});fs.copyFileSync(path.join(payload,...item.path.split('/')),destination);}
 const product=JSON.parse(fs.readFileSync(path.join(root,'product.json'),'utf8'));
 if(product.profile!=='workbench')throw Error('Expected workbench product profile');
 fs.mkdirSync(path.join(expected,'app'),{recursive:true});for(const name of product.pythonFiles)fs.copyFileSync(path.join(root,'python',name),path.join(expected,'app',name));
 const page=JSON.parse(fs.readFileSync(path.join(root,'workbench-manifest.json'),'utf8'));
 for(const item of page.artifacts){
  if(!item.path||item.path.startsWith('/')||item.path.includes('\\')||item.path.split('/').some(p=>!p||p==='..'||p==='.')||item.path.includes(':'))throw Error('Invalid workbench path');
  const source=path.join(root,'python','workbench',item.path),data=fs.readFileSync(source);
  if(!fs.lstatSync(source).isFile()||data.length!==item.size||sha(data)!==item.sha256)throw Error('Workbench checksum mismatch: '+item.path);
  const target=path.join(expected,'app','workbench',item.path);fs.mkdirSync(path.dirname(target),{recursive:true});fs.writeFileSync(target,data);
 }
 const media=JSON.parse(fs.readFileSync(path.join(root,'media','product-manifest.json'),'utf8'));
 for(const item of media.files){
  if(!item.path||item.path.startsWith('/')||item.path.includes('\\')||item.path.split('/').some(p=>!p||p==='..'||p==='.')||item.path.includes(':'))throw Error('Invalid media path');
  const source=path.join(root,'media','payload',item.path),data=fs.readFileSync(source);
  if(!fs.lstatSync(source).isFile()||data.length!==item.size||sha(data)!==item.sha256)throw Error('Media checksum mismatch: '+item.path);
  const target=path.join(expected,'app','media',item.path);fs.mkdirSync(path.dirname(target),{recursive:true});fs.writeFileSync(target,data);
 }
 fs.copyFileSync(path.join(root,'media','product-manifest.json'),path.join(expected,'app','media','manifest.json'));
 fs.cpSync(path.join(root,'python','certs'),path.join(expected,'app','certs'),{recursive:true});
 const dependencies=JSON.parse(fs.readFileSync(path.join(root,'dependencies','manifest.json'),'utf8'));
 const vendor=path.join(expected,'app','vendor');fs.mkdirSync(vendor,{recursive:true});
 const extracted=new Set();
 for(const item of [...dependencies.packages,...dependencies.firstParty]){
  if(path.basename(item.filename)!==item.filename||!item.filename.endsWith('.whl'))throw Error('Invalid wheel inventory name');
  const data=fs.readFileSync(path.join(root,'dependencies','wheels',item.filename));
  if(data.length!==item.size||sha(data)!==item.sha256)throw Error('Wheel checksum mismatch: '+item.filename);
  for(const entry of zip.readZip(data)){
   if(entry.name.endsWith('/'))continue;
   checkWheelMember(entry);
   if(product.excludeWheelMembers.includes(entry.name))throw Error('Development module in product wheel: '+entry.name);
   if(extracted.has(entry.name))throw Error('Overlapping wheel file: '+entry.name);
   extracted.add(entry.name);const content=zip.bytes(entry);
   if(content.subarray(0,4).equals(Buffer.from([127,69,76,70]))&&(content.length<64||content[4]!==2||content[5]!==1||content.readUInt16LE(18)!==183))throw Error('Non-AArch64 native dependency: '+entry.name);
   const destination=path.join(vendor,...entry.name.split('/'));fs.mkdirSync(path.dirname(destination),{recursive:true});fs.writeFileSync(destination,content);
  }
 }
 fs.writeFileSync(path.join(vendor,'manifest.json'),JSON.stringify(dependencies,null,2));
 fs.copyFileSync(path.join(root,'runtime','hnp.json'),path.join(expected,'hnp.json'));
 return {files:verified.files,bytes:verified.bytes,dependencies:dependencies.packages.length,firstParty:dependencies.firstParty.length,stage:expected};
}
module.exports={verifyPayload,verifyCertificates,prepare,checkWheelMember};
if(require.main===module){try{console.log(JSON.stringify(process.argv[2]==='--verify'?verifyPayloadSummary():prepare(process.argv[2]),null,2));}catch(e){console.error(e.message);process.exitCode=1;}}
function verifyPayloadSummary(){const {files,bytes}=verifyPayload();return{files,bytes};}
