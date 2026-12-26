import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

// #791: an open canvas change stream keeps the Host alive until Uvicorn's
// 15 s graceful-shutdown timeout. Every path that stops the Host while quitting
// must abort the proxied subscription first, without relying on `closed`.
const source = await readFile(new URL('../src/main.mjs', import.meta.url), 'utf8');

function block(start, end) {
  const from = source.indexOf(start);
  assert.notEqual(from, -1, `missing ${start}`);
  const to = source.indexOf(end, from);
  assert.notEqual(to, -1, `missing ${end}`);
  return source.slice(from, to);
}

test('the proxied canvas subscription is reachable from the quit handlers', () => {
  assert.match(source, /^let projectSubscription;$/m);
  assert.match(source, /function abortProjectSubscription\(\) \{\s*projectSubscription\?\.abort\(\);/);
  assert.match(source, /options\.signal = AbortSignal\.any\(\[options\.signal, projectSubscription\.signal\]\);/);
});

test('confirmed quit aborts the canvas subscription before the Host stops', () => {
  const quit = block("app.on('before-quit'", '\n});');
  const confirmed = quit.indexOf('quitting = true;');
  const abort = quit.indexOf('abortProjectSubscription();');
  const stop = quit.indexOf('await host?.stop();');
  assert.ok(confirmed !== -1 && abort !== -1 && stop !== -1);
  assert.ok(confirmed < abort && abort < stop, 'abort must follow the quit confirmation and precede host.stop()');
  // Cancelling the quit dialog must keep the canvas stream open.
  const cancel = quit.indexOf('if (response !== 1) return;');
  assert.ok(cancel !== -1 && cancel < abort);
});

test('smoke shutdown and fatal Host failure abort the canvas subscription before stopping', () => {
  const smoke = block("if (process.argv.includes('--smoke'))", "function applyBackdrop");
  const stops = [...smoke.matchAll(/await host\.stop\(\)/g)].map(match => match.index);
  assert.equal(stops.length, 2);
  for (const stop of stops) {
    const before = smoke.slice(Math.max(0, stop - 260), stop);
    assert.match(before, /abortProjectSubscription\(\);/, 'smoke stop path must abort the subscription first');
  }
  const fatal = block('async function fatal(error)', "app.on('window-all-closed'");
  assert.ok(fatal.indexOf('abortProjectSubscription();') !== -1);
  assert.ok(fatal.indexOf('abortProjectSubscription();') < fatal.indexOf('await host?.stop();'));
});
