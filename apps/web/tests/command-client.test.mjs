import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';

// Bundle the actual browser client with its actual offline validator, then mock only transport.
const result = await build({configFile: false, logLevel: 'silent', build: {write: false, minify: false,
  lib: {entry: resolve(import.meta.dirname, '../src/client/local.ts'), formats: ['es']}}});
const output = (Array.isArray(result) ? result[0] : result).output.find(chunk => chunk.type === 'chunk');
const client = await import('data:text/javascript;base64,' + Buffer.from(output.code).toString('base64'));
const request = {contractVersion: 1, projectId: null, operationId: '00000000-0000-4000-8000-000000000001',
  command: 'project.create', expectedVersions: [], payload: {name: 'Browser test'}};
const projectId = '00000000-0000-4000-8000-000000000002';
const receipt = {contractVersion: 1, projectId, operationId: request.operationId, command: request.command,
  outcome: 'applied', changeCursor: 1, changes: [{objectType: 'project', id: projectId, action: 'created', revision: 1}],
  jobIds: [], location: null, error: null};

function setFetch(handler) {
  client.clearSession();
  globalThis.fetch = (url, options) => url === '/api/v1/session' ? Promise.resolve(Response.json({
    contractVersion: 1, instanceId: projectId, csrfToken: 'x'.repeat(43)})) : handler(url, options);
}

test('browser client retains the original request on uncertain delivery and does not resubmit', async () => {
  const previous = globalThis.fetch;
  try {
    for (const failure of ['disconnect', 'server', 'malformed', 'wrong_identity']) {
      let count = 0;
      setFetch(async () => {
        count++;
        if (failure === 'disconnect') throw new TypeError('Connection lost');
        if (failure === 'server') return new Response('{}', {status: 503});
        if (failure === 'malformed') return new Response('{bad');
        return Response.json({...receipt, operationId: projectId});
      });
      await assert.rejects(client.submitCommand(request), error =>
        error instanceof client.ReceiptUnknownError && error.request.operationId === request.operationId &&
        error.recovery === 'query_operation');
      assert.equal(count, 1);
    }
    const mutable = structuredClone(request);
    let loseResponse;
    let signalReady;
    const ready = new Promise(resolve => {signalReady = resolve});
    setFetch(() => new Promise((_resolve, reject) => {loseResponse = reject; signalReady()}));
    const pending = client.submitCommand(mutable);
    mutable.payload.name = 'Later editing';
    await ready;
    loseResponse(new TypeError('Lost response'));
    await assert.rejects(pending, error => error.request.payload.name === request.payload.name);
  } finally { globalThis.fetch = previous; }
});

test('browser client validates receipts and operation queries and keeps structured rejection codes', async () => {
  const previous = globalThis.fetch;
  try {
    setFetch(async () => Response.json(receipt));
    assert.deepEqual(await client.submitCommand(request), receipt);
    const query = {contractVersion: 1, projectId: null, query: 'operation.get', payload: {operationId: request.operationId}};
    setFetch(async () => Response.json({contractVersion: 1, projectId, operationId: request.operationId, status: 'found', receipt}));
    assert.deepEqual((await client.getOperation(query)).receipt, receipt);
    setFetch(async () => Response.json({contractVersion: 1, projectId, operationId: projectId, status: 'found', receipt}));
    await assert.rejects(client.getOperation(query), /身份不匹配/);
    setFetch(async () => Response.json({contractVersion: 1, code: 'OPERATION_ID_REUSED', message: 'Changed request',
      capability: null, path: ''}, {status: 409}));
    await assert.rejects(client.submitCommand(request), error => error instanceof client.SubmissionError && error.code === 'OPERATION_ID_REUSED');
  } finally { globalThis.fetch = previous; }
});

test('browser client stages binary content and builds identity-checked content URLs', async () => {
  const previous = globalThis.fetch;
  try {
    const upload = {contractVersion: 1, projectId, importToken: request.operationId, kind: 'text',
      fingerprint: 'sha256:' + '0'.repeat(64), metadata: {mimeType: 'text/plain', sizeBytes: 3, encoding: 'utf-8', format: 'plain'},
      createdAt: '2026-11-07T00:00:00Z'};
    setFetch(async (url, options) => {
      assert.ok(url.endsWith('/uploads?kind=text'));
      assert.equal(options.body.size, 3);
      return Response.json(upload);
    });
    assert.deepEqual(await client.uploadFile(projectId, 'text', new Blob(['abc'])), upload);
    assert.equal(client.assetContentUrl(projectId, request.operationId), `/api/v1/projects/${projectId}/assets/${request.operationId}/content`);
    assert.throws(() => client.assetContentUrl(projectId, '../outside'));
    setFetch(async () => Response.json({...upload, projectId: request.operationId}));
    await assert.rejects(client.uploadFile(projectId, 'text', new Blob(['abc'])), /身份不匹配/);
  } finally {globalThis.fetch = previous;}
});

test('validated receipts are acknowledged; a failed acknowledgement keeps the known outcome', async () => {
  const previous=globalThis.fetch;
  try {
    const acknowledged=[];
    setFetch(async(url,options)=>{
      if(url.endsWith('/acknowledge')){
        acknowledged.push(JSON.parse(options.body));
        throw new TypeError('Acknowledgement response lost');
      }
      return Response.json(receipt);
    });
    assert.deepEqual(await client.submitCommand(request),receipt);
    assert.deepEqual(acknowledged,[{contractVersion:1,projectId,operationId:request.operationId}]);
    setFetch(async url=>{
      if(url.endsWith('/acknowledge'))throw new Error('Invalid response must not be acknowledged');
      return Response.json({...receipt,operationId:projectId});
    });
    await assert.rejects(client.submitCommand(request),client.ReceiptUnknownError);
  } finally {globalThis.fetch=previous;client.clearSession();}
});

test('browser mutations include session cookies and CSRF, and support graphical host exit', async () => {
  const previous = globalThis.fetch;
  try {
    setFetch(async (url, options) => {
      assert.equal(options.credentials, 'same-origin');
      assert.equal(options.headers.get('X-OpenDirector-CSRF'), 'x'.repeat(43));
      return Response.json(url.endsWith('/stop') ? {contractVersion: 1, state: 'stopping'} : receipt);
    });
    await client.submitCommand(request);
    assert.equal((await client.stopHost()).state, 'stopping');
  } finally {globalThis.fetch = previous; client.clearSession();}
});

test('missing browser session prevents submission before any mutation is sent', async () => {
  const previous = globalThis.fetch;
  try {
    client.clearSession();
    globalThis.fetch = async url => {
      assert.equal(url, '/api/v1/session');
      return new Response('{}', {status: 401});
    };
    await assert.rejects(client.submitCommand(request), /启动入口/);
  } finally {globalThis.fetch = previous; client.clearSession();}
});
