import assert from "node:assert/strict";
import test from "node:test";
import { installRequestHold, type RequestRouteHandler } from "../../browser/support/requestHold.mjs";

test("request holds reuse interception, release once and pass unrelated traffic", async () => {
  const registrations: unknown[][] = [];
  let handle: RequestRouteHandler<{ id: string }> = async () => { assert.fail("Route was not installed"); };
  const context = {
    async route(pattern: string | RegExp, handler: typeof handle) {
      registrations.push([pattern, handler]);
      handle = handler;
    },
  };
  const arm = await installRequestHold(context, /confirmation$/);
  const passed: string[] = [];
  const route = (id: string) => ({
    request: () => ({ id }),
    fallback: async () => { passed.push("fallback:" + id); },
    continue: async () => { passed.push("continue:" + id); },
  });
  for (const id of ["first", "second"]) {
    const held = arm(request => request.id === id);
    assert.throws(() => arm(() => true), /already pending/);
    await handle(route("unrelated"));
    const pending = handle(route(id));
    await held.started;
    assert.ok(!passed.includes("continue:" + id));
    await handle(route("another"));
    held.release();
    held.release();
    await pending;
    await handle(route(id));
  }
  assert.equal(registrations.length, 1);
  assert.equal(registrations[0].length, 2);
  assert.deepEqual(passed, [
    "fallback:unrelated", "fallback:another", "continue:first", "fallback:first",
    "fallback:unrelated", "fallback:another", "continue:second", "fallback:second",
  ]);
});
