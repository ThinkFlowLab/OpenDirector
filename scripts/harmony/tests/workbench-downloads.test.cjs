const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const {randomUUID} = require('node:crypto');
const {stripTypeScriptTypes} = require('node:module');
const vm = require('node:vm');
const source = fs.readFileSync(path.resolve(__dirname, '../../../apps/harmony/entry/src/main/ets/services/WorkbenchDownloads.ets'), 'utf8');
const js = stripTypeScriptTypes(source, {mode: 'transform'})
  .replace(/^import .* from '@kit\..*';$/gm, '')
  .replace(/^export /gm, '');
const origin = 'http://127.0.0.1:32123';
const content = origin + '/api/v1/projects/00000000-0000-4000-8000-000000000001/assets/00000000-0000-4000-8000-000000000002/content?download=true';
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate) {
  const deadline = Date.now() + 3000;
  while (!predicate()) {assert.ok(Date.now() < deadline, 'Timed out waiting for native save'); await delay(2);}
}
async function harness(t, options = {}) {
  const root = await fsp.mkdtemp(path.join(os.tmpdir(), 'opendirector-download-'));
  const filesDir = path.join(root, 'files'); await fsp.mkdir(filesDir);
  if(options.seedBackups) {
    const directory=path.join(filesDir,'workbench-save-backups');await fsp.mkdir(directory);
    await fsp.writeFile(path.join(directory,'00000000-0000-4000-8000-000000000020.backup'),'retained original');
    await fsp.writeFile(path.join(directory,'00000000-0000-4000-8000-000000000021.part'),'incomplete backup');
  }
  if (options.seedCache) {
    const cache = path.join(root, 'workbench-downloads'); await fsp.mkdir(cache);
    await fsp.writeFile(path.join(cache, '00000000-0000-4000-8000-000000000010'), 'abandoned partial');
    await fsp.writeFile(path.join(cache, 'unrelated.txt'), 'keep');
    await fsp.mkdir(path.join(cache, '00000000-0000-4000-8000-000000000011'));
    await fsp.writeFile(path.join(root, 'project-staging.part'), 'keep pending upload');
    await fsp.symlink(path.join(root, 'project-staging.part'),path.join(cache,'00000000-0000-4000-8000-000000000012'));
  }
  const handles = new Map(), destinations = new Map(), notices = [], pickers = [];
  let releaseCopy, didHoldCopy=false, copyCalls = 0, syncFailures = 0;
  t.after(async () => {for (const handle of handles.values()) await handle.close(); await fsp.rm(root, {recursive: true, force: true});});
  const disk = {
    accessSync: p => fs.existsSync(p), mkdirSync: (p, recursive) => fs.mkdirSync(p, {recursive}),
    listFileSync: p => fs.readdirSync(p), lstatSync: p => fs.lstatSync(p),
    listFile: p => fsp.readdir(p), lstat: p => fsp.lstat(p), rename: (a, b) => fsp.rename(a, b),
    unlinkSync: p => fs.unlinkSync(p), stat: p => typeof p === 'number' ? handles.get(p).stat() : fsp.stat(p),
    OpenMode: {READ_WRITE: 'r+'},
    open: async (p, mode) => {const handle = await fsp.open(p, mode); handles.set(handle.fd, handle); destinations.set(handle.fd, p); return {fd: handle.fd};},
    truncate: (fd, n) => handles.get(fd).truncate(n),
    fsync: fd => {if(options.syncFails && destinations.get(fd).endsWith('chosen.txt') && syncFailures++===0)throw new Error('sync error');return handles.get(fd).sync();},
    copyFile: async (src, dest) => {
      if(typeof src==='number') {
        if(options.backupFails)throw new Error('backup disk full');
        return fsp.copyFile(destinations.get(src), dest);
      }
      copyCalls++;
      if(options.restoreFails && src.endsWith('.backup'))throw new Error('restore denied');
      if(options.holdCopy && !didHoldCopy && !src.endsWith('.backup')){didHoldCopy=true;await new Promise(resolve=>{releaseCopy=resolve;});}
      if(options.copyFails && !src.endsWith('.backup')) {
        await fsp.writeFile(destinations.get(dest),'partial overwritten bytes');throw new Error('disk error');
      }
      await fsp.copyFile(src, destinations.get(dest));
    },
    close: async file => {const handle = handles.get(file.fd); handles.delete(file.fd); await handle.close();}
  };
  class Delegate {
    onBeforeDownload(fn) {this.before = fn;}
    onDownloadFinish(fn) {this.finish = fn;}
    onDownloadFailed(fn) {this.fail = fn;}
  }
  let pickerResolve;
  const picker = {DocumentViewPicker: class {
    async save(value) {
      pickers.push(value);
      if (options.holdPicker) return new Promise(resolve => {pickerResolve = resolve;});
      if (options.pickerFails) throw new Error('picker error');
      if (options.cancelPicker) return [];
      const target = path.join(root, 'chosen.txt'); await fsp.writeFile(target, 'old destination bytes that must be truncated'); return [target];
    }
  }};
  const api = vm.runInNewContext(`(function(fs,picker,util,webview){${js};return {WorkbenchDownloads,downloadFileName,localDownload};})`)(disk, picker, {generateRandomUUID: randomUUID}, {WebDownloadDelegate: Delegate});
  let delegate;
  const service = new api.WorkbenchDownloads();
  service.attach({setDownloadDelegate: value => {delegate = value;}}, {cacheDir: root, filesDir}, message => notices.push(message));
  service.setOrigin(origin + '/bootstrap#code=not-recorded');
  t.after(() => service.dispose());
  function item(parameters = {}) {
    const body = Buffer.from(parameters.text ?? '中文正文\nactual bytes'), guid = randomUUID();
    return {
      cancelled: false, started: null, getGuid: () => guid,
      getUrl: () => parameters.url ?? content,
      getSuggestedFileName: () => parameters.name ?? '中文正文.txt',
      getTotalBytes: () => parameters.expected ?? body.length,
      start(p) {this.started = p; fs.writeFileSync(p, body); if (parameters.startFails) throw new Error('start failed');},
      cancel() {this.cancelled = true;}, body
    };
  }
  return {root, notices, pickers, service, delegate, item, handles, api, resolvePicker: value => pickerResolve(value),
    filesDir, copyCalls:()=>copyCalls, releaseCopy:()=>releaseCopy(), copyPending:()=>!!releaseCopy,
    reattach:()=>{const sibling=new api.WorkbenchDownloads();let next;sibling.attach({setDownloadDelegate:v=>{next=v;}},{cacheDir:root,filesDir},v=>notices.push(v));sibling.setOrigin(origin+'/bootstrap');t.after(()=>sibling.dispose());return {service:sibling,delegate:next};},
    cacheFiles: () => fs.existsSync(path.join(root, 'workbench-downloads')) ? fs.readdirSync(path.join(root, 'workbench-downloads')) : []};
}

test('real completed bytes reach the selected file, are truncated correctly, and cache/FDs are released', async t => {
  const h = await harness(t), item = h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(() => h.notices.includes('文件已保存。'));
  assert.deepEqual(await fsp.readFile(path.join(h.root, 'chosen.txt')), item.body);
  assert.equal(h.pickers[0].newFileNames[0], '中文正文.txt');
  assert.equal(h.handles.size, 0);assert.deepEqual(h.cacheFiles(), []);
});

test('an empty text file is saved as exactly zero bytes', async t => {
  const h = await harness(t), item = h.item({text: ''});h.delegate.before(item);h.delegate.finish(item);
  await until(() => h.notices.includes('文件已保存。'));
  assert.equal((await fsp.stat(path.join(h.root, 'chosen.txt'))).size, 0);
});

test('cancelled system save leaves no destination or cached copy', async t => {
  const h = await harness(t, {cancelPicker: true}), item = h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(() => h.notices.includes('已取消保存文件。'));
  assert.equal(fs.existsSync(path.join(h.root, 'chosen.txt')), false);assert.deepEqual(h.cacheFiles(), []);
});

for (const failure of ['pickerFails', 'copyFails']) test(`${failure} reports failure, never success, and closes files`, async t => {
  const h = await harness(t, {[failure]: true}), item = h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(() => h.notices.some(value => value.startsWith('文件未能保存')));
  await until(() => h.cacheFiles().length === 0);
  assert.equal(h.handles.size, 0);assert.ok(!h.notices.includes('文件已保存。'));
});

test('incomplete download and failed transfer never open the save picker', async t => {
  const h = await harness(t), incomplete = h.item({expected: 999});h.delegate.before(incomplete);h.delegate.finish(incomplete);
  await until(() => h.notices.some(value => value.startsWith('文件未能保存')));
  const failed = h.item();h.delegate.before(failed);h.delegate.fail(failed);
  assert.equal(h.pickers.length, 0);assert.ok(!h.notices.includes('文件已保存。'));assert.deepEqual(h.cacheFiles(), []);
});

test('a start failure cancels the request and removes its partial cache', async t => {
  const h = await harness(t), item = h.item({startFails: true});h.delegate.before(item);
  assert.ok(item.cancelled);assert.deepEqual(h.cacheFiles(), []);assert.equal(h.pickers.length, 0);
});

test('foreign and unexpected URLs are rejected while authenticated asset/ZIP URLs are accepted', async t => {
  const h = await harness(t);
  for (const value of [content.replace('32123', '32124'), content.replace('127.0.0.1', 'example.com'), origin + '/api/v1/session', content + '&extra=1']) {
    const item = h.item({url: value});h.delegate.before(item);assert.ok(item.cancelled);assert.equal(item.started, null);
  }
  assert.equal(h.api.localDownload(content, origin), true);
  assert.equal(h.api.localDownload(origin + '/api/v1/projects/00000000-0000-4000-8000-000000000001/assets/archive/abc_def-123', origin), true);
  assert.equal(h.api.localDownload(content, origin + '/'), false);
});

test('duplicate completion events launch one picker and save one file', async t => {
  const h = await harness(t), item = h.item();h.delegate.before(item);h.delegate.finish(item);h.delegate.finish(item);
  await until(() => h.notices.includes('文件已保存。'));h.delegate.finish(item);
  assert.equal(h.pickers.length, 1);assert.equal(h.notices.filter(v => v === '文件已保存。').length, 1);
});

test('versioned skill ZIP uses the same save path and rejects non-export routes', async t => {
  const h = await harness(t);
  const skill = origin + '/api/v1/skills/00000000-0000-4000-8000-000000000003/versions/2/download';
  for (const url of [skill.replace('/2/', '/0/'), skill + '?extra=1', skill.replace('/download', '/get'), skill.replace('32123', '32124')]) {
    assert.equal(h.api.localDownload(url, origin), false);
  }
  const item = h.item({url: skill});h.delegate.before(item);h.delegate.finish(item);
  await until(() => h.notices.includes('文件已保存。'));
  assert.equal(h.pickers.length, 1);assert.deepEqual(h.cacheFiles(), []);
});

test('shutdown while the picker is pending prevents a late save', async t => {
  const h = await harness(t, {holdPicker: true}), item = h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(() => h.pickers.length === 1);h.service.dispose();h.resolvePicker([path.join(h.root, 'late.txt')]);
  await until(() => h.cacheFiles().length === 0);
  assert.equal(fs.existsSync(path.join(h.root, 'late.txt')), false);assert.ok(!h.notices.includes('文件已保存。'));
});

test('changing the host origin cancels in-flight downloads and releases their cache', async t => {
  const h = await harness(t), item = h.item();h.delegate.before(item);h.service.setOrigin('http://127.0.0.1:32124/bootstrap');
  assert.ok(item.cancelled);assert.deepEqual(h.cacheFiles(), []);h.delegate.finish(item);assert.equal(h.pickers.length, 0);
});

test('a late download callback after shutdown is cancelled without touching the destroyed UI', async t => {
  const h = await harness(t), item = h.item();h.service.dispose();h.delegate.before(item);
  assert.ok(item.cancelled);assert.equal(item.started, null);assert.equal(h.notices.length, 0);
});

test('a completed download with unknown length still saves the exact received bytes', async t => {
  const h = await harness(t), item = h.item({expected: -1});h.delegate.before(item);h.delegate.finish(item);
  await until(() => h.notices.includes('文件已保存。'));
  assert.deepEqual(await fsp.readFile(path.join(h.root, 'chosen.txt')), item.body);
});

test('suggested names cannot escape the picker and preserve an extension within a UTF-8-safe length', async t => {
  const h = await harness(t);
  assert.equal(h.api.downloadFileName('../a\\b\u0000.txt'), '.._a_b_.txt');
  assert.equal(h.api.downloadFileName('..'), 'OpenDirector-file');
  const name = h.api.downloadFileName('中文'.repeat(100) + '.png');
  assert.ok(Buffer.byteLength(name) <= 255);assert.ok(name.endsWith('.png'));
  const emoji = h.api.downloadFileName('中' + '😀'.repeat(100) + '.png');
  assert.equal(Buffer.from(emoji).toString(), emoji);assert.ok(emoji.endsWith('.png'));
});

test('a partially failed overwrite restores the previous destination bytes', async t => {
  const h=await harness(t,{copyFails:true}),item=h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(()=>h.notices.some(v=>v.startsWith('文件未能保存')));
  assert.equal((await fsp.readFile(path.join(h.root,'chosen.txt'))).toString(),'old destination bytes that must be truncated');
  await until(()=>h.handles.size===0);assert.deepEqual(h.cacheFiles(),[]);
});

test('failure to make the overwrite backup leaves the old destination intact', async t => {
  const h=await harness(t,{backupFails:true}),item=h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(()=>h.notices.some(v=>v.startsWith('文件未能保存')));
  assert.equal((await fsp.readFile(path.join(h.root,'chosen.txt'))).toString(),'old destination bytes that must be truncated');
  assert.equal(h.copyCalls(),0);await until(()=>h.handles.size===0);
});

test('a failed sync restores original bytes instead of claiming a successful export', async t => {
  const h=await harness(t,{syncFails:true}),item=h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(()=>h.notices.some(v=>v.startsWith('文件未能保存')));
  assert.equal((await fsp.readFile(path.join(h.root,'chosen.txt'))).toString(),'old destination bytes that must be truncated');
  assert.ok(!h.notices.includes('文件已保存。'));await until(()=>h.handles.size===0);
});

test('origin replacement during an active copy rolls back the old save without a stale notice', async t => {
  const h=await harness(t,{holdCopy:true}),item=h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(h.copyPending);const before=h.notices.length;
  h.service.setOrigin('http://127.0.0.1:32124/bootstrap');h.releaseCopy();
  await until(()=>h.handles.size===0&&h.cacheFiles().length===0);
  assert.equal((await fsp.readFile(path.join(h.root,'chosen.txt'))).toString(),'old destination bytes that must be truncated');
  assert.equal(h.notices.length,before);
});

test('a duplicate start event keeps the original download and produces one save', async t => {
  const h=await harness(t),item=h.item();h.delegate.before(item);const first=item.started;h.delegate.before(item);h.delegate.finish(item);
  await until(()=>h.notices.includes('文件已保存。'));assert.equal(item.started,first);assert.equal(h.pickers.length,1);
  assert.deepEqual(h.cacheFiles(),[]);
});

test('attach cleans abandoned owned cache files while retaining unrelated files and directories', async t => {
  const h=await harness(t,{seedCache:true});
  await until(()=>!h.cacheFiles().includes('00000000-0000-4000-8000-000000000010'));
  assert.deepEqual(h.cacheFiles().sort(),['00000000-0000-4000-8000-000000000011','00000000-0000-4000-8000-000000000012','unrelated.txt']);
  assert.equal(await fsp.readFile(path.join(h.root,'project-staging.part'),'utf8'),'keep pending upload');
});

test('a failed rollback retains the verified original backup outside disposable download cache', async t => {
  const h=await harness(t,{copyFails:true,restoreFails:true}),item=h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(()=>h.notices.some(v=>v.includes('备份')));await until(()=>h.handles.size===0);
  const directory=path.join(h.filesDir,'workbench-save-backups');const backups=(await fsp.readdir(directory)).filter(v=>v.endsWith('.backup'));
  assert.equal(backups.length,1);assert.equal(await fsp.readFile(path.join(directory,backups[0]),'utf8'),'old destination bytes that must be truncated');
  assert.ok(!h.notices.includes('文件已保存。'));assert.deepEqual(h.cacheFiles(),[]);
});

test('startup preserves completed recovery backups and removes only abandoned backup fragments',async t=>{
  const h=await harness(t,{seedBackups:true});
  const directory=path.join(h.filesDir,'workbench-save-backups');
  assert.deepEqual(await fsp.readdir(directory),['00000000-0000-4000-8000-000000000020.backup']);
  assert.equal(await fsp.readFile(path.join(directory,'00000000-0000-4000-8000-000000000020.backup'),'utf8'),'retained original');
  assert.ok(h.notices.some(v=>v.includes('备份')));assert.equal(h.pickers.length,0);
});

test('two completed exports cannot interleave destination writes or launch concurrent save pickers',async t=>{
  const h=await harness(t,{holdCopy:true}),first=h.item({text:'first file'}),second=h.item({text:'second file'});
  h.delegate.before(first);h.delegate.before(second);h.delegate.finish(first);h.delegate.finish(second);
  await until(h.copyPending);assert.equal(h.pickers.length,1);
  h.releaseCopy();await until(()=>h.notices.filter(v=>v==='文件已保存。').length===2);
  assert.equal(await fsp.readFile(path.join(h.root,'chosen.txt'),'utf8'),'second file');
  assert.equal(h.handles.size,0);assert.deepEqual(h.cacheFiles(),[]);
  assert.deepEqual(await fsp.readdir(path.join(h.filesDir,'workbench-save-backups')),[]);
});

test('reattaching a page leaves an active copy and its rollback backup alone',async t=>{
  const h=await harness(t,{holdCopy:true}),item=h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(h.copyPending);h.reattach();
  assert.ok(fs.existsSync(item.started));assert.ok(!h.notices.some(v=>v.includes('上次保存')));
  h.releaseCopy();await until(()=>h.notices.includes('文件已保存。'));
  assert.equal(h.handles.size,0);assert.deepEqual(h.cacheFiles(),[]);
});

test('shutdown during active copying restores old bytes and releases the old destination',async t=>{
  const h=await harness(t,{holdCopy:true}),item=h.item();h.delegate.before(item);h.delegate.finish(item);
  await until(h.copyPending);h.service.dispose();h.releaseCopy();
  await until(()=>h.handles.size===0&&h.cacheFiles().length===0);
  assert.equal(await fsp.readFile(path.join(h.root,'chosen.txt'),'utf8'),'old destination bytes that must be truncated');
  assert.ok(!h.notices.includes('文件已保存。'));
});

test('an abandoned picker cannot block saving from a replacement page',async t=>{
  const h=await harness(t,{holdPicker:true}),first=h.item();h.delegate.before(first);h.delegate.finish(first);
  await until(()=>h.pickers.length===1);h.service.dispose();
  const sibling=h.reattach(),second=h.item({text:'replacement page'});sibling.delegate.before(second);sibling.delegate.finish(second);
  await until(()=>h.pickers.length===2);
  const target=path.join(h.root,'chosen.txt');await fsp.writeFile(target,'');h.resolvePicker([target]);
  await until(()=>h.notices.includes('文件已保存。'));
  assert.equal(await fsp.readFile(target,'utf8'),'replacement page');assert.equal(h.handles.size,0);assert.deepEqual(h.cacheFiles(),[]);
});

test('temporary render downloads accept only the same host and exact scoped attachment route',()=>{
 const ctx=vm.createContext({});const allow=vm.runInContext(`(()=>{${js};return localDownload;})()`,ctx);
 const path='/api/v1/projects/00000000-0000-4000-8000-000000000001/render-downloads/00000000-0000-4000-8000-000000000002/'+'a'.repeat(43);
 assert.equal(allow(origin+path,origin),true);assert.equal(allow('http://127.0.0.1:32124'+path,origin),false);
 for(const suffix of ['?file=/private','/extra','?download=true'])assert.equal(allow(origin+path+suffix,origin),false);
 assert.equal(allow(origin+path.replace('a'.repeat(43),'short'),origin),false);
});
