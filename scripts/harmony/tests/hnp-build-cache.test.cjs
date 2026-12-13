const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {spawnSync}=require('node:child_process');
const {test}=require('node:test');
const root=path.resolve(__dirname,'../../..');
const zip=require(path.join(root,'apps/harmony/scripts/zip.cjs'));

function fixture(){
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'opendirector-hnp-build-cache-'));
 fs.mkdirSync(path.join(dir,'scripts'));fs.mkdirSync(path.join(dir,'runtime'));fs.mkdirSync(path.join(dir,'output'));
 const source=fs.readFileSync(path.join(root,'apps/harmony/scripts/inject-hnp.cjs'),'utf8');
 const script=path.join(dir,'scripts/inject-hnp.cjs');fs.writeFileSync(script,source);
 fs.copyFileSync(path.join(root,'apps/harmony/scripts/zip.cjs'),path.join(dir,'scripts/zip.cjs'));
 for(const relative of ['product.json','runtime/hnp.json'])fs.copyFileSync(path.join(root,'apps/harmony',relative),path.join(dir,relative));
 const elf=Buffer.alloc(64);Buffer.from([127,69,76,70,2,1]).copy(elf);elf.writeUInt16LE(3,16);elf.writeUInt16LE(183,18);
 const files=new Map([
  ['hnp.json',fs.readFileSync(path.join(dir,'runtime/hnp.json'))],['bin/python3.12',elf],
  ...['app/media/bin/ffmpeg','app/media/bin/ffprobe','app/media/manifest.json','app/media/fonts/NotoSansCJKsc-Regular.otf',
      'app/runtime_host.py','app/runtime_link.py','app/workbench/index.html','app/vendor/manifest.json','app/certs/cacert.pem',
      'lib/python3.12/encodings/__init__.py','lib/libz.so'].map(name=>[name,Buffer.from('fixture')])]);
 const hnp=path.join(dir,'runtime.hnp');
 function writeHnp(){fs.writeFileSync(hnp,zip.writeZip([...files].map(([name,data])=>zip.stored(name,data))));}
 writeHnp();
 const unsigned=path.join(dir,'output/entry-default-unsigned.hap');
 fs.writeFileSync(unsigned,zip.writeZip([zip.stored('module.json',Buffer.from(JSON.stringify({app:{bundleName:'com.opendirector.pc'},
  module:{name:'entry',compressNativeLibs:true,extractNativeLibs:true}})))]));
 function run(mode){return spawnSync(process.execPath,[script,mode,path.dirname(unsigned),hnp],{encoding:'utf8'});}
 function dispose(){delete require.cache[script];fs.rmSync(dir,{recursive:true,force:true});}
 return {dir,source,script,files,hnp,unsigned,writeHnp,run,dispose};
}

test('a warm CommonJS cache reproduces the old page requirement; fresh build actions use the updated file',()=>{
 const f=fixture();try{
  const old=f.source.replace("'app/workbench/index.html'","'app/project-page/media-check.html'");assert.notEqual(old,f.source);
  fs.writeFileSync(f.script,old);const cached=require(f.script);
  assert.throws(()=>cached.validateHnp(fs.readFileSync(f.hnp)),/Incomplete Python HNP: app\/project-page\/media-check.html/);
  fs.writeFileSync(f.script,f.source);
  assert.equal(require(f.script),cached);
  assert.throws(()=>require(f.script).validateHnp(fs.readFileSync(f.hnp)),/app\/project-page\/media-check.html/);
  const injected=f.run('inject-output');assert.equal(injected.status,0,injected.stderr);assert.ok(JSON.parse(injected.stdout).hnpSha256);
  const verified=f.run('verify-output');assert.equal(verified.status,0,verified.stderr);assert.equal(JSON.parse(verified.stdout).signed,false);
  // Repeated actions remain independent of the still-warm stale exports.
  assert.equal(f.run('inject-output').status,0);assert.equal(f.run('verify-output').status,0);
 }finally{f.dispose();}
});

test('fresh actions still reject missing workbench assets and stage payloads without altering the HAP',()=>{
 const f=fixture();try{
  const original=fs.readFileSync(f.unsigned);f.files.delete('app/workbench/index.html');f.writeHnp();
  let r=f.run('inject-output');assert.notEqual(r.status,0);assert.match(r.stderr,/Incomplete Python HNP: app\/workbench\/index.html/);
  assert.deepEqual(fs.readFileSync(f.unsigned),original);
  f.files.set('app/workbench/index.html',Buffer.from('workbench'));f.files.set('app/project-page/media-check.html',Buffer.from('stage'));f.writeHnp();
  r=f.run('inject-output');assert.notEqual(r.status,0);assert.match(r.stderr,/Development payload in product HNP/);
  assert.deepEqual(fs.readFileSync(f.unsigned),original);
 }finally{f.dispose();}
});

test('output verification chooses the signed HAP and never falls back to a valid unsigned one',()=>{
 const f=fixture();try{
  assert.equal(f.run('inject-output').status,0);
  const signed=f.unsigned.replace('-unsigned.hap','-signed.hap');fs.copyFileSync(f.unsigned,signed);
  let r=f.run('verify-output');assert.equal(r.status,0,r.stderr);assert.equal(JSON.parse(r.stdout).signed,true);
  fs.writeFileSync(signed,Buffer.from('invalid signed artifact'));
  r=f.run('verify-output');assert.notEqual(r.status,0);
  assert.equal(fs.readFileSync(signed,'utf8'),'invalid signed artifact');
 }finally{f.dispose();}
});
