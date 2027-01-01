import assert from "node:assert/strict";
import test from "node:test";
import { createRouteGuard, teardownRouteGuard } from "../../browser/support/projectListRouteGuard.ts";

type MockRoute = {
  fetch: () => Promise<unknown>;
  fulfill: (options: unknown) => Promise<void>;
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

test("route guard suppresses request context disposal after intentional stop", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  guard.stop();
  fetch.reject(new Error("route.fetch: Request context disposed."));
  await pending;
  assert.deepEqual(await guard.settled(), []);
});

test("route guard and teardown expose unrelated Storage.getCookies protocol errors after stop", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  guard.stop();
  await assert.rejects(
    teardownRouteGuard({
      page: { unroute: async () => {} },
      pattern: /\/api\/creation\/projects(\?.*)?$/,
      guard,
      close: async () => {
        fetch.reject(new Error("Protocol error (Storage.getCookies): Invalid parameters"));
      },
    }),
    /Invalid parameters/,
  );
  const failures = await guard.settled();
  assert.equal(failures.length, 1);
  assert.match((failures[0] as Error).message, /Protocol error \(Storage\.getCookies\): Invalid parameters/);
});

test("route guard suppresses missing browser context errors after stop", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  guard.stop();
  fetch.reject(new Error("Failed to find browser context"));
  await pending;
  assert.deepEqual(await guard.settled(), []);
});

test("route guard suppresses closed target errors from fulfillment after stop", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response });
  });
  const pending = guard.handler({
    fetch: () => fetch.promise,
    fulfill: async () => {
      throw new Error("Target page, context or browser has been closed");
    },
  });
  assert.ok(pending);
  guard.stop();
  fetch.resolve({});
  await pending;
  assert.deepEqual(await guard.settled(), []);
});

test("route guard exposes disposal errors that occur before teardown starts", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  fetch.reject(new Error("route.fetch: Request context disposed."));
  await pending;
  const failures = await guard.settled();
  assert.equal(failures.length, 1);
  assert.match((failures[0] as Error).message, /Request context disposed/);
});

test("route guard exposes ordinary route failures before teardown starts", async () => {
  const guard = createRouteGuard<MockRoute>(async () => {
    throw new Error("route.fetch: backend unavailable");
  });
  const pending = guard.handler({ fetch: async () => ({}), fulfill: async () => {} });
  assert.ok(pending);
  await pending;
  const failures = await guard.settled();
  assert.equal(failures.length, 1);
  assert.match((failures[0] as Error).message, /backend unavailable/);
});

test("route guard exposes ordinary failures that finish after stop", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  guard.stop();
  const settled = guard.settled();
  fetch.reject(new Error("route.fetch: JSON parse failed"));
  const failures = await settled;
  assert.equal(failures.length, 1);
  assert.match((failures[0] as Error).message, /JSON parse failed/);
});

test("route guard drops new route calls after stop", async () => {
  let calls = 0;
  const guard = createRouteGuard<MockRoute>(async () => {
    calls += 1;
  });
  guard.stop();
  assert.equal(guard.handler({ fetch: async () => ({}), fulfill: async () => {} }), undefined);
  await guard.settled();
  assert.equal(calls, 0);
});

test("teardown stops and unroutes before closing and suppresses expected disposal", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  const pattern = /\/api\/creation\/projects(\?.*)?$/;
  const calls: string[] = [];
  await teardownRouteGuard({
    page: {
      unroute: async (actualPattern, handler) => {
        assert.equal(actualPattern, pattern);
        assert.equal(handler, guard.handler);
        assert.equal(guard.isStopped(), true);
        calls.push("unroute");
      },
    },
    pattern,
    guard,
    close: async () => {
      calls.push("close");
      fetch.reject(new Error("Protocol error (Storage.getCookies): Failed to find browser context"));
    },
  });
  assert.deepEqual(calls, ["unroute", "close"]);
});

test("teardown reports delayed ordinary route failures after cleanup", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  const calls: string[] = [];
  await assert.rejects(
    teardownRouteGuard({
      page: { unroute: async () => { calls.push("unroute"); } },
      pattern: /\/api\/creation\/projects(\?.*)?$/,
      guard,
      close: async () => {
        calls.push("close");
        fetch.reject(new Error("route.fetch: delayed backend failure"));
      },
    }),
    /delayed backend failure/,
  );
  assert.deepEqual(calls, ["unroute", "close"]);
});

test("teardown continues closing and reports unroute errors", async () => {
  const guard = createRouteGuard<MockRoute>(async () => {});
  let closed = false;
  await assert.rejects(
    teardownRouteGuard({
      page: { unroute: async () => { throw new Error("unroute failed"); } },
      pattern: /\/api\/creation\/projects(\?.*)?$/,
      guard,
      close: async () => { closed = true; },
    }),
    /unroute failed/,
  );
  assert.equal(closed, true);
});

test("teardown preserves close and guard failures together", async () => {
  const fetch = deferred<unknown>();
  const guard = createRouteGuard<MockRoute>(async (route) => {
    await route.fetch();
  });
  const pending = guard.handler({ fetch: () => fetch.promise, fulfill: async () => {} });
  assert.ok(pending);
  await assert.rejects(
    teardownRouteGuard({
      page: { unroute: async () => {} },
      pattern: /\/api\/creation\/projects(\?.*)?$/,
      guard,
      close: async () => {
        fetch.reject(new Error("route.fetch: delayed backend failure"));
        throw new Error("close failed");
      },
    }),
    (error: unknown) => {
      assert.ok(error instanceof AggregateError);
      const messages = error.errors.map((item: Error) => item.message);
      assert.deepEqual(messages, ["close failed", "route.fetch: delayed backend failure"]);
      return true;
    },
  );
});
