import test from 'node:test';
import assert from 'node:assert/strict';
import { createQuitController, RESTART_RESULTS } from '../src/restart.mjs';

function fixture(overrides = {}) {
  const events = [];
  let controller;
  let beforeQuit = [];
  const state = {
    quitting: false,
    dialogResponse: 1,
    hostState: { agents: 0, generations: 0, tools: 0 },
    inspectError: null,
    stopResult: true,
    stopError: null,
    relaunchError: null,
    trusted: true,
    dialogOptions: [],
    ...overrides,
  };
  const host = {
    async inspect() {
      events.push('inspect');
      if (state.inspectError) throw state.inspectError;
      return state.hostState;
    },
    async stop() {
      events.push('stop');
      if (state.stopError) throw state.stopError;
      return state.stopResult;
    },
  };
  const migration = { destroy() { events.push('migration'); } };
  const app = {
    quit() {
      events.push('quit');
      if (!controller) return;
      const promise = controller.beforeQuit({ preventDefault() { events.push('prevent'); } });
      beforeQuit.push(promise);
    },
    relaunch() {
      events.push('relaunch');
      if (state.relaunchError) throw state.relaunchError;
    },
  };
  controller = createQuitController({
    app,
    dialog: {
      showMessageBox: async (...args) => {
        events.push('dialog');
        state.dialogOptions.push(args.at(-1));
        return { response: state.dialogResponse };
      },
    },
    getHost: () => host,
    getMigration: () => migration,
    destroyMainWindow: () => events.push('window'),
    text: () => ({ running: 'running', cancel: 'cancel', quit: 'quit', unfinishedImports: 'unfinished imports' }),
    isExporting: () => false,
    isQuitting: () => state.quitting,
    setQuitting: value => {
      state.quitting = value;
      events.push(`quitting:${value}`);
    },
    isTrusted: event => event?.trusted === true,
    onError: () => events.push('error'),
  });
  async function settle() {
    while (beforeQuit.length) await Promise.all(beforeQuit.splice(0));
  }
  return { controller, events, state, settle };
}

const trusted = { trusted: true };

test('desktop restart rejects untrusted senders without quitting', async () => {
  const h = fixture();
  assert.equal(await h.controller.restart({ trusted: false }), RESTART_RESULTS.FAILED);
  assert.deepEqual(h.events, []);
  assert.equal(h.state.quitting, false);
});

test('desktop restart stops the Host before relaunching and quitting', async () => {
  const h = fixture();
  const result = h.controller.restart(trusted);
  await h.settle();
  assert.equal(await result, RESTART_RESULTS.RESTARTED);

  const stop = h.events.indexOf('stop');
  const migration = h.events.indexOf('migration');
  const relaunch = h.events.indexOf('relaunch');
  const quit = h.events.lastIndexOf('quit');
  assert.ok(stop >= 0 && migration >= 0 && relaunch >= 0 && quit >= 0);
  assert.ok(stop < relaunch, h.events.join(','));
  assert.ok(migration < relaunch, h.events.join(','));
  assert.ok(relaunch < quit, h.events.join(','));
  assert.equal(h.events.filter(event => event === 'stop').length, 1);
  assert.equal(h.events.filter(event => event === 'relaunch').length, 1);
  assert.equal(h.events.filter(event => event === 'quit').length, 2);
  assert.equal(h.state.quitting, true);
});

test('cancelling the active-work confirmation keeps the app running and allows a later restart', async () => {
  const h = fixture({ hostState: { agents: 1, generations: 0, tools: 0 }, dialogResponse: 0 });
  const cancelled = h.controller.restart(trusted);
  await h.settle();
  assert.equal(await cancelled, RESTART_RESULTS.CANCELLED);
  assert.equal(h.events.includes('stop'), false, h.events.join(','));
  assert.equal(h.events.includes('relaunch'), false, h.events.join(','));
  assert.equal(h.events.includes('migration'), false, h.events.join(','));
  assert.equal(h.events.includes('window'), false, h.events.join(','));
  assert.equal(h.state.quitting, false);

  h.state.dialogResponse = 1;
  const retried = h.controller.restart(trusted);
  await h.settle();
  assert.equal(await retried, RESTART_RESULTS.RESTARTED);
  assert.equal(h.events.filter(event => event === 'stop').length, 1);
  assert.equal(h.events.filter(event => event === 'relaunch').length, 1);
});

test('unfinished linked-media imports trigger the quit confirmation with their detail', async () => {
  const h = fixture({ hostState: { agents: 0, generations: 0, tools: 0, imports: 2 }, dialogResponse: 0 });
  const result = h.controller.restart(trusted);
  await h.settle();
  assert.equal(await result, RESTART_RESULTS.CANCELLED);
  assert.equal(h.state.dialogOptions.length, 1);
  assert.equal(h.state.dialogOptions[0].detail, 'unfinished imports');
  assert.equal(h.events.includes('stop'), false);
  assert.equal(h.events.includes('relaunch'), false);
});

test('unconfirmed or failed Host shutdown returns failed without relaunch and can be retried', async () => {
  for (const failure of ['false', 'throw']) {
    const h = fixture();
    if (failure === 'false') h.state.stopResult = false;
    else h.state.stopError = new Error('stop failed');
    const result = h.controller.restart(trusted);
    await h.settle();
    assert.equal(await result, RESTART_RESULTS.FAILED, failure);
    assert.equal(h.events.includes('relaunch'), false, h.events.join(','));
    assert.equal(h.events.includes('migration'), false, h.events.join(','));
    assert.equal(h.events.includes('window'), false, h.events.join(','));
    assert.equal(h.events.filter(event => event === 'quit').length, 1);
    assert.equal(h.state.quitting, false);

    h.state.stopResult = true;
    h.state.stopError = null;
    const retried = h.controller.restart(trusted);
    await h.settle();
    assert.equal(await retried, RESTART_RESULTS.RESTARTED, failure);
    assert.equal(h.events.filter(event => event === 'relaunch').length, 1);
  }
});

test('a relaunch error returns failed without reporting success or quitting', async () => {
  const h = fixture({ relaunchError: new Error('relaunch failed') });
  const result = h.controller.restart(trusted);
  await h.settle();
  assert.equal(await result, RESTART_RESULTS.FAILED);
  assert.equal(h.events.filter(event => event === 'relaunch').length, 1);
  assert.equal(h.events.filter(event => event === 'quit').length, 1);
  assert.equal(h.state.quitting, false);

  h.state.relaunchError = null;
  const retried = h.controller.restart(trusted);
  await h.settle();
  assert.equal(await retried, RESTART_RESULTS.RESTARTED);
  assert.equal(h.events.filter(event => event === 'relaunch').length, 2);
  assert.equal(h.events.filter(event => event === 'stop').length, 2);
});

test('repeated restart requests share one pending operation and one relaunch', async () => {
  const h = fixture();
  const first = h.controller.restart(trusted);
  const second = h.controller.restart(trusted);
  await h.settle();
  assert.equal(await first, RESTART_RESULTS.RESTARTED);
  assert.equal(await second, RESTART_RESULTS.RESTARTED);
  assert.equal(h.events.filter(event => event === 'stop').length, 1);
  assert.equal(h.events.filter(event => event === 'relaunch').length, 1);
  assert.equal(h.events.filter(event => event === 'quit').length, 2);
});

test('normal quit without a restart stops the Host and quits without relaunching', async () => {
  const h = fixture();
  const quit = h.controller.beforeQuit({ preventDefault() {} });
  await Promise.all([quit, h.settle()]);
  assert.equal(h.events.includes('stop'), true);
  assert.equal(h.events.includes('relaunch'), false);
  assert.equal(h.state.quitting, true);
});
