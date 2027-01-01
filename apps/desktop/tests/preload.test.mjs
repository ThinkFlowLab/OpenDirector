import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

test('preload exposes the desktop restart bridge on desktop:restart', async () => {
  const source = readFileSync(new URL('../src/preload.cjs', import.meta.url), 'utf8');
  const invokes = [];
  let exposed;
  const ipcRenderer = {
    invoke: (...args) => {
      invokes.push(args);
      return Promise.resolve('cancelled');
    },
    send() {},
    on() {},
    removeListener() {},
  };
  vm.runInNewContext(source, {
    require: name => {
      assert.equal(name, 'electron');
      return {
        contextBridge: {
          exposeInMainWorld: (key, value) => {
            assert.equal(key, 'opendirectorDesktop');
            exposed = value;
          },
        },
        ipcRenderer,
      };
    },
    document: { documentElement: { dataset: {} } },
    window: { addEventListener() {} },
    localStorage: { getItem: () => null },
    MutationObserver: class {
      observe() {}
    },
    process: { platform: 'win32' },
  });
  assert.equal(typeof exposed.restart, 'function');
  assert.equal(await exposed.restart(), 'cancelled');
  assert.deepEqual(invokes, [['desktop:restart']]);
});
