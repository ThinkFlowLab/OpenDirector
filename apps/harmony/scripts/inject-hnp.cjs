const fs=require('node:fs');const path=require('node:path');const crypto=require('node:crypto');const zip=require('./zip.cjs');
const root=path.resolve(__dirname,'..');
const ENTRY='hnp/arm64-v8a/opendirectorruntime.hnp';
const declaration={package:'opendirectorruntime.hnp',type:'private',independentSign:false};
function digest(data){return crypto.createHash('sha256').update(data).digest('hex');}
function parse(text){return JSON.parse(text.toString('utf8').replace(/^\uFEFF/,'').replace(/\0+$/,''));}
function validateHnp(data){
 const entries=zip.readZip(data),configs=entries.filter(e=>e.name==='hnp.json'||e.name.endsWith('/hnp.json'));
 if(configs.length!==1)throw new Error('HNP must contain exactly one hnp.json');
 const cfg=parse(zip.bytes(configs[0]));if(cfg.type!=='hnp-config'||cfg.name!=='opendirectorruntime'||cfg.version!==JSON.parse(fs.readFileSync(path.join(root,'runtime','hnp.json'),'utf8')).version)throw new Error('Unexpected HNP metadata');
 const prefix=configs[0].name.slice(0,-'hnp.json'.length),binary=entries.find(e=>e.name===prefix+'bin/python3.12');if(!binary)throw new Error('HNP executable missing');
 const elf=zip.bytes(binary);if(elf.length<64||elf.readUInt32BE(0)!==0x7f454c46||elf[4]!==2||elf[5]!==1||elf.readUInt16LE(18)!==183||![2,3].includes(elf.readUInt16LE(16)))throw new Error('HNP executable is not AArch64 ELF');

 for(const relative of ['app/media/bin/ffmpeg','app/media/bin/ffprobe','app/media/manifest.json','app/media/fonts/NotoSansCJKsc-Regular.otf','app/runtime_host.py','app/runtime_link.py','app/workbench/index.html','app/vendor/manifest.json','app/certs/cacert.pem','lib/python3.12/encodings/__init__.py','lib/libz.so']){
   if(!entries.some(e=>e.name===prefix+relative))throw new Error('Incomplete Python HNP: '+relative);
 }
 const product=JSON.parse(fs.readFileSync(path.join(root,'product.json'),'utf8'));
 for(const entry of entries){const relative=entry.name.slice(prefix.length);
  if(relative.startsWith('app/project-page/')||relative==='app/runtime_probe.py'||relative==='app/agent_probe.py'||relative==='app/agent_fixture.py'||relative.startsWith('app/media/fixtures/')||relative.startsWith('app/media/codec-fixtures/')||relative.startsWith('app/media/audio-references/')||product.excludeWheelMembers.some(n=>relative==='app/vendor/'+n))throw Error('Development payload in product HNP: '+relative);
 }
 return cfg;
}
function inspect(hapData,hnpData){
 validateHnp(hnpData);const entries=zip.readZip(hapData),moduleEntry=entries.find(e=>e.name==='module.json');if(!moduleEntry)throw new Error('HAP module.json missing');
 const doc=parse(zip.bytes(moduleEntry));if(doc.app?.bundleName!=='com.opendirector.pc'||doc.module?.name!=='entry')throw new Error('Refusing to modify a different application');
 if(doc.module.compressNativeLibs!==true||doc.module.extractNativeLibs!==true)throw new Error('Probe must extract native libraries; refusing an alignment-sensitive HAP');
 return{entries,doc};
}
function verify(hap,hnp){const hapData=fs.readFileSync(hap),hnpData=fs.readFileSync(hnp);const {entries,doc}=inspect(hapData,hnpData);const nested=entries.filter(e=>e.name.startsWith('hnp/')&&!e.name.endsWith('/'));
 if(nested.length!==1||nested[0].name!==ENTRY||digest(zip.bytes(nested[0]))!==digest(hnpData))throw new Error('HAP HNP payload missing or stale');
 if(JSON.stringify(doc.module.hnpPackages)!==JSON.stringify([declaration]))throw new Error('HAP HNP declaration mismatch');
 return{hnpSha256:digest(hnpData),hapSha256:digest(hapData),entry:ENTRY};
}
function inject(hap,hnp){
 if(!hap.endsWith('-unsigned.hap'))throw new Error('Only an unsigned HAP may be modified');
 const data=fs.readFileSync(hap),hnpData=fs.readFileSync(hnp);const {entries,doc}=inspect(data,hnpData);
 doc.module.hnpPackages=[declaration];
 const keep=entries.filter(e=>e.name!=='module.json'&&!e.name.startsWith('hnp/'));
 const output=zip.writeZip([...keep,zip.stored('module.json',Buffer.from(JSON.stringify(doc))),zip.stored(ENTRY,hnpData)]);
 const temporary=hap+'.hnp-tmp';try{fs.writeFileSync(temporary,output);verify(temporary,hnp);fs.copyFileSync(temporary,hap);}finally{if(fs.existsSync(temporary))fs.unlinkSync(temporary);}
 return verify(hap,hnp);
}
function oneHap(dir,signed){
 const suffix=signed?'-signed.hap':'-unsigned.hap';
 const matches=fs.readdirSync(dir).filter(n=>n.endsWith(suffix));
 if(signed&&matches.length===0)throw new Error('No signed HAP was generated. Check the earlier SignHap log, app.products[name=default].signingConfig, and the matching scheme in .sign/sign-config.json5 (DevEco 26.0.1+) or app.signingConfigs. Configure signing for com.opendirector.pc in this project. Output: '+dir);
 if(matches.length!==1)throw new Error('Expected one '+suffix+' in '+dir);
 return path.join(dir,matches[0]);
}
function injectOutput(output,hnp){return inject(oneHap(output,false),hnp);}
function verifyOutput(output,hnp){
 const signed=fs.readdirSync(output).some(file=>file.endsWith('-signed.hap'));
 return {...verify(oneHap(output,signed),hnp),signed};
}
module.exports={inject,verify,validateHnp,oneHap,injectOutput,verifyOutput,ENTRY};
if(require.main===module){try{
 const [mode,target,hnp]=process.argv.slice(2);
 const commands={inject,verify,'inject-output':injectOutput,'verify-output':verifyOutput};
 if(!Object.hasOwn(commands,mode)||!target||!hnp)throw new Error('Usage: node inject-hnp.cjs inject|verify HAP HNP, or inject-output|verify-output OUTPUT_DIR HNP');
 console.log(JSON.stringify(commands[mode](target,hnp),null,2));
}catch(e){console.error(e.message);process.exitCode=1;}}
