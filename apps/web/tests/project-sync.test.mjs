import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {resolve} from 'node:path';
import {build} from 'vite';

const result = await build({configFile: false, logLevel: 'silent', build: {write: false, minify: false,
  lib: {entry: resolve(import.meta.dirname, '../src/client/index.ts'), formats: ['es']}}});
const output = (Array.isArray(result) ? result[0] : result).output.find(chunk => chunk.type === 'chunk');
const client = await import('data:text/javascript;base64,' + Buffer.from(output.code).toString('base64'));
const fixture = JSON.parse(await readFile(resolve(import.meta.dirname, '../../../packages/contracts/examples/complete-project.example.json'), 'utf8'));
const projectId = fixture.project.id;
const otherId = '00000000-0000-4000-8000-000000009999';
const stateAt = (cursor, identity = projectId) => {
  const state = structuredClone(fixture);
  state.project.id = identity; state.project.revision = Math.max(1, cursor); state.project.name = `版本 ${cursor}`;
  state.changeCursor = cursor;
  for (const value of Object.values(state)) if (Array.isArray(value)) for (const record of value) record.projectId = identity;
  return state;
};
function batch(after, cursor, head = cursor) {
  return {contractVersion: 1, projectId, after, cursor, headCursor: head, floorCursor: 0, status: 'ok', reason: null,
    changes: Array.from({length: cursor - after}, (_, index) => ({contractVersion: 1, projectId, cursor: after + index + 1,
      operationId: `00000000-0000-4000-8000-${String(after + index + 1).padStart(12, '0')}`,
      committedAt: '2026-11-07T00:00:00Z', changes: [{objectType: 'project', id: projectId, action: 'updated', revision: after + index + 1}]}))};
}
const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(predicate) {
  const deadline = Date.now() + 3000;
  while (!predicate()) {assert.ok(Date.now() < deadline, 'Timed out waiting for sync'); await delay(2)}
}
class Mailbox {
  queue = []; wake = null;
  push(value) {this.queue.push(value); this.wake?.()}
  async *read(signal) {
    while (!signal.aborted) {
      if (!this.queue.length) {
        await new Promise(resolve => {
          const finish = () => {this.wake = null; signal.removeEventListener('abort', finish); resolve()};
          this.wake = finish;
          signal.addEventListener('abort', finish, {once: true});
          if (signal.aborted) finish();
        });
      }
      if (signal.aborted) return;
      const next = this.queue.shift();
      if (next instanceof Error) throw next;
      if (next === null) return;
      yield next;
    }
  }
}
function harness(snapshot) {
  const streams = [];
  const sync = new client.ProjectSyncClient({snapshot, watch(identity, after, signal) {
    const mailbox = new Mailbox(); streams.push({identity, after, mailbox}); return mailbox.read(signal);
  }}, 2);
  return {sync, streams};
}

test('public project queries validate identity, continuous cursors and authenticated requests', async () => {
  const previous = globalThis.fetch;
  try {
    client.clearSession();
    let wrong = false;
    globalThis.fetch = async (url, options) => {
      if (url === '/api/v1/session') return Response.json({contractVersion: 1, instanceId: projectId, csrfToken: 'x'.repeat(43)});
      assert.equal(url, '/api/v1/query');
      assert.equal(options.credentials, 'same-origin');
      assert.equal(options.headers.get('X-OpenDirector-CSRF'), 'x'.repeat(43));
      const query = JSON.parse(options.body);
      if (query.query === 'project.snapshot') return Response.json({contractVersion: 1, projectId: wrong ? otherId : projectId, state: stateAt(2)});
      return Response.json(batch(query.payload.after, 2));
    };
    assert.equal((await client.readProject(projectId)).changeCursor, 2);
    assert.equal((await client.readChanges(projectId, 1)).cursor, 2);
    wrong = true;
    await assert.rejects(client.readProject(projectId), /身份不匹配/);
    assert.throws(() => client.validateBatch({...batch(1, 2), changes: []}, projectId, 1), /不连续/);
    assert.throws(() => client.validateBatch({...batch(1, 2), projectId: otherId}, projectId, 1), /不匹配/);
  } finally {globalThis.fetch = previous; client.clearSession()}
});

test('SSE decoder handles split UTF-8, CRLF, comments and incomplete EOF', async () => {
  const bytes = new TextEncoder().encode(': keepalive\r\n\r\nevent: changes\r\nid: 2\r\ndata: {"文本":"中文"}\r\n\r\nevent: changes\ndata: incomplete');
  const stream = new ReadableStream({start(controller) {
    for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
    controller.close();
  }});
  const messages = [];
  for await (const item of client.readSse(stream)) messages.push(item);
  assert.deepEqual(messages, [{event: 'changes', id: '2', data: '{"文本":"中文"}'}]);
});

test('real browser watch discards duplicate complete notifications and verifies event identity', async () => {
  const previous = globalThis.fetch;
  try {
    client.clearSession();
    let invalid = false;
    globalThis.fetch = async url => {
      if (url === '/api/v1/session') return Response.json({contractVersion: 1, instanceId: projectId, csrfToken: 'x'.repeat(43)});
      const frame = value => `event: changes\nid: ${invalid ? 90 : value.cursor}\ndata: ${JSON.stringify(value)}\n\n`;
      return new Response(frame(batch(1, 2)) + frame(batch(1, 2)) + frame(batch(2, 3)), {headers: {'Content-Type': 'text/event-stream'}});
    };
    const seen = [];
    for await (const value of client.watchProject(projectId, 1)) seen.push(value.cursor);
    assert.deepEqual(seen, [2, 3]);
    invalid = true;
    await assert.rejects(async () => {for await (const _ of client.watchProject(projectId, 1)) {}}, /不匹配/);
  } finally {globalThis.fetch = previous; client.clearSession()}
});

test('local subscriptions work despite offline flags and events, and still obey caller cancellation', async () => {
  const previousFetch = globalThis.fetch;
  const previousWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
  const previousNavigator = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  const controller = new AbortController();
  let stream, requestSignal;
  const subscription = client.watchProject(projectId, 1, controller.signal);
  try {
    client.clearSession();
    Object.defineProperty(globalThis, 'window', {configurable: true, value: new EventTarget()});
    Object.defineProperty(globalThis, 'navigator', {configurable: true, value: {onLine: false}});
    globalThis.fetch = async (url, options) => {
      options.signal?.throwIfAborted();
      if (url === '/api/v1/session') return Response.json({contractVersion: 1, instanceId: projectId, csrfToken: 'x'.repeat(43)});
      requestSignal = options.signal;
      return new Response(new ReadableStream({start(value) {
        stream = value;
        requestSignal.addEventListener('abort', () => stream.error(requestSignal.reason), {once: true});
      }}), {headers: {'Content-Type': 'text/event-stream'}});
    };
    const send = value => stream.enqueue(new TextEncoder().encode(`event: changes\nid: ${value.cursor}\ndata: ${JSON.stringify(value)}\n\n`));
    const first = subscription.next();
    await until(() => !!stream);
    send(batch(1, 2));
    assert.equal((await first).value.cursor, 2);
    window.dispatchEvent(new Event('offline'));
    assert.equal(requestSignal.aborted, false);
    const next = subscription.next();
    send(batch(2, 3));
    assert.equal((await next).value.cursor, 3);
    const stopped = subscription.next();
    controller.abort();
    await assert.rejects(stopped, {name: 'AbortError'});
  } finally {
    controller.abort();
    await subscription.return();
    globalThis.fetch = previousFetch;
    if (previousWindow) Object.defineProperty(globalThis, 'window', previousWindow); else delete globalThis.window;
    if (previousNavigator) Object.defineProperty(globalThis, 'navigator', previousNavigator); else delete globalThis.navigator;
    client.clearSession();
  }
});

test('SSE heartbeats extend the watchdog and a stalled local connection is still cancelled', async t => {
  const previous = globalThis.fetch;
  let stream, requestSignal;
  const subscription = client.watchProject(projectId, 1);
  try {
    client.clearSession();
    globalThis.fetch = async (url, options) => {
      if (url === '/api/v1/session') return Response.json({contractVersion: 1, instanceId: projectId, csrfToken: 'x'.repeat(43)});
      requestSignal = options.signal;
      return new Response(new ReadableStream({start(value) {
        stream = value;
        requestSignal.addEventListener('abort', () => stream.error(requestSignal.reason), {once: true});
      }}), {headers: {'Content-Type': 'text/event-stream'}});
    };
    t.mock.timers.enable({apis: ['setTimeout']});
    const pending = subscription.next();
    // Drain the session/fetch microtasks before advancing the connection clock.
    for (let i = 0; i < 10; i++) await Promise.resolve();
    assert.ok(stream);
    t.mock.timers.tick(19000);
    stream.enqueue(new TextEncoder().encode(': keepalive\n\n'));
    for (let i = 0; i < 10; i++) await Promise.resolve();
    t.mock.timers.tick(19000);
    assert.equal(requestSignal.aborted, false);
    const rejected = assert.rejects(pending, {name: 'AbortError'});
    t.mock.timers.tick(1000);
    await rejected;
    assert.equal(requestSignal.aborted, true);
  } finally {
    await subscription.return();
    t.mock.timers.reset();
    globalThis.fetch = previous;
    client.clearSession();
  }
});

test('sync reads the snapshot cursor before subscribing and deduplicates after a snapshot jump', async () => {
  let reads = 0;
  const {sync, streams} = harness(async () => stateAt(++reads === 1 ? 1 : 4));
  try {
    sync.start(projectId);
    await until(() => streams.length === 1);
    assert.equal(streams[0].after, 1);
    streams[0].mailbox.push(batch(1, 2, 4));
    await until(() => sync.getState().snapshot?.changeCursor === 4);
    streams[0].mailbox.push(batch(1, 2, 4));
    streams[0].mailbox.push(batch(2, 4));
    await delay(10);
    assert.equal(reads, 2);
    assert.equal(sync.getState().status, 'connected');
    assert.throws(() => {sync.getState().snapshot.project.name = '偷偷覆盖'}, TypeError);
  } finally {await sync.stop()}
});

test('disconnection resumes the last confirmed cursor without submitting a command', async () => {
  let cursor = 1;
  const {sync, streams} = harness(async () => stateAt(cursor));
  try {
    sync.start(projectId); await until(() => streams.length === 1);
    cursor = 2; streams[0].mailbox.push(batch(1, 2));
    await until(() => sync.getState().snapshot?.changeCursor === 2);
    streams[0].mailbox.push(new Error('断线'));
    await until(() => streams.length === 2);
    assert.equal(streams[1].after, 2);
    cursor = 3; streams[1].mailbox.push(batch(2, 3));
    await until(() => sync.getState().snapshot?.changeCursor === 3);
    assert.equal(sync.getState().status, 'connected');
  } finally {await sync.stop()}
});

test('truncation re-reads the authoritative snapshot and subscribes from its new cursor', async () => {
  let reads = 0;
  const statuses = [];
  const {sync, streams} = harness(async () => stateAt(++reads === 1 ? 1 : 5));
  const unsubscribe = sync.subscribe(() => statuses.push(sync.getState().status));
  try {
    sync.start(projectId); await until(() => streams.length === 1);
    streams[0].mailbox.push({...batch(1, 1), cursor: 5, headCursor: 5, floorCursor: 3,
      status: 'resync_required', reason: 'history_truncated'});
    await until(() => streams.length === 2);
    assert.equal(streams[1].after, 5);
    assert.equal(reads, 2); assert.ok(statuses.includes('resyncing'));
  } finally {unsubscribe(); await sync.stop()}
});

test('an explicit cursor-ahead reset can replace a stale cache without accepting late ordinary reads', async () => {
  let reads = 0;
  const {sync, streams} = harness(async () => stateAt(++reads === 1 ? 9 : 2));
  try {
    sync.start(projectId); await until(() => streams.length === 1);
    streams[0].mailbox.push({...batch(9, 9), cursor: 2, headCursor: 2,
      status: 'resync_required', reason: 'cursor_ahead'});
    await until(() => streams.length === 2);
    assert.equal(streams[1].after, 2);
    assert.equal(sync.getState().snapshot.changeCursor, 2);
  } finally {await sync.stop()}
});

test('concurrent refreshes coalesce and old-project responses cannot overwrite newer selected state', async () => {
  const pending = [];
  let initial = true;
  const {sync, streams} = harness(async identity => initial ? (initial = false, stateAt(1, identity)) :
    new Promise(resolve => pending.push(resolve)));
  try {
    sync.start(projectId); await until(() => streams.length === 1);
    const first = sync.refresh(), second = sync.refresh();
    assert.equal(pending.length,1);pending[0](stateAt(3)); await Promise.all([first,second]);
    assert.equal(sync.getState().snapshot.changeCursor, 3);
    const old = sync.refresh();
    sync.start(otherId);
    pending[2](stateAt(4, otherId));
    await until(() => streams.length === 2);
    pending[1](stateAt(5)); await old;
    assert.equal(sync.getState().snapshot.project.id, otherId);
    assert.equal(sync.getState().snapshot.changeCursor, 4);
  } finally {await sync.stop()}
});

test('persistent local drafts survive synchronization, changed selections and missing targets', async () => {
  const saved = new Map();
  const storage = {getItem: key => saved.get(key) ?? null, setItem: (key, value) => saved.set(key, value), removeItem: key => saved.delete(key)};
  const node = fixture.nodes.find(node => node.kind === 'text');
  const draftStore = new client.TextDraftStore(projectId, otherId, storage);
  const draft = draftStore.save(node.id, '未保存的输入\n保留末尾空格 ', node.currentResultVersionId);
  let cursor = 1;
  const {sync, streams} = harness(async () => stateAt(cursor));
  try {
    sync.start(projectId); await until(() => streams.length === 1);
    cursor = 2; streams[0].mailbox.push(batch(1, 2));
    await until(() => sync.getState().snapshot?.changeCursor === 2);
    assert.deepEqual(draftStore.read(node.id), draft);
    const reopened = new client.TextDraftStore(projectId, otherId, storage);
    assert.deepEqual(reopened.read(node.id), draft);
    assert.equal(reopened.status(node.id, sync.getState().snapshot), 'current');
    const changed = stateAt(3); changed.nodes.find(value => value.id === node.id).currentResultVersionId = otherId;
    assert.equal(reopened.status(node.id, changed), 'changed');
    changed.nodes = changed.nodes.filter(value => value.id !== node.id);
    assert.equal(reopened.status(node.id, changed), 'target_missing');
    assert.deepEqual(reopened.read(node.id), draft);
    assert.equal(new client.TextDraftStore(otherId, projectId, storage).read(node.id), null);
    const rawKey = [...saved.keys()][0]; saved.set(rawKey, '{broken');
    assert.throws(() => reopened.read(node.id)); assert.equal(saved.get(rawKey), '{broken');
  } finally {await sync.stop()}
});

test('expired authentication is terminal and drafts report storage failures', async () => {
  let reads = 0;
  const {sync} = harness(async () => {reads++; throw new client.SubmissionError({contractVersion: 1,
    code: 'UNAUTHORIZED', message: '请重新打开', capability: null, path: ''})});
  try {
    sync.start(projectId); await until(() => sync.getState().status === 'error');
    assert.equal(reads, 1);
    const storage = {getItem: () => null, removeItem() {}, setItem() {throw new Error('磁盘已满')}};
    const drafts = new client.TextDraftStore(projectId, otherId, storage);
    assert.throws(() => drafts.save(fixture.nodes[0].id, '保留输入', null), /磁盘已满/);
  } finally {await sync.stop()}
});

test('content drafts retain format, import facts and selection baselines independently of result identity', () => {
  const saved=new Map();
  const storage={getItem:key=>saved.get(key)??null,setItem:(key,value)=>saved.set(key,value),removeItem:key=>saved.delete(key)};
  const node=fixture.nodes.find(n=>n.kind==='text'),store=new client.TextDraftStore(projectId,otherId,storage);
  const draft=store.saveContent({nodeId:node.id,text:'# 正文\n',format:'markdown',baseResultVersionId:node.currentResultVersionId,
    baseSelectionRevision:node.selectionRevision,importSource:null});
  assert.deepEqual(store.read(node.id),draft);assert.equal(store.status(node.id,fixture),'current');
  const changed=structuredClone(fixture);changed.nodes.find(n=>n.id===node.id).selectionRevision+=2;
  assert.equal(store.status(node.id,changed),'changed');assert.deepEqual(store.read(node.id),draft);
  assert.throws(()=>store.saveContent({...draft,baseSelectionRevision:-1}));
  assert.deepEqual(store.read(node.id),draft);
});

for(const code of ['PROJECT_PURGING','PROJECT_PURGED'])test(`${code} ends synchronization without polling a permanently removed project`,async()=>{
  let reads=0;
  const {sync}=harness(async()=>{reads++;throw new client.SubmissionError({contractVersion:1,code,message:'工程已进入永久删除流程',capability:null,path:''})});
  try{
    sync.start(projectId);await until(()=>sync.getState().status==='error');
    await delay(80);
    assert.equal(reads,1);assert.equal(sync.getState().status,'error');
  }finally{await sync.stop()}
});
