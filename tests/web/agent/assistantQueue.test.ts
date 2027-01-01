import assert from "node:assert/strict";
import test, { after } from "node:test";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import type { build as Build } from "esbuild";
import type { useAssistantChat } from "../../../apps/web/src/features/assistant/useAssistantChat.ts";

type Any = any;
const { build } = createRequire(createRequire(import.meta.url).resolve("vite"))(
  "esbuild",
) as { build: typeof Build };

const storage = () => {
  const items = new Map<string, string>();
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => {
      items.set(key, String(value));
    },
    removeItem: (key: string) => {
      items.delete(key);
    },
    clear: () => {
      items.clear();
    },
    key: (index: number) => [...items.keys()][index] ?? null,
    get length() {
      return items.size;
    },
  };
};

const originals = new Map<string, PropertyDescriptor | undefined>();
function define(name: string, value: unknown) {
  if (!originals.has(name))
    originals.set(name, Object.getOwnPropertyDescriptor(globalThis, name));
  Object.defineProperty(globalThis, name, {
    configurable: true,
    writable: true,
    value,
  });
}

define("localStorage", storage());
define("sessionStorage", storage());
const win: Any = new EventTarget();
const doc: Any = new EventTarget();
Object.assign(win, {
  setTimeout: globalThis.setTimeout.bind(globalThis),
  clearTimeout: globalThis.clearTimeout.bind(globalThis),
  setInterval: globalThis.setInterval.bind(globalThis),
  clearInterval: globalThis.clearInterval.bind(globalThis),
  localStorage: globalThis.localStorage,
  sessionStorage: globalThis.sessionStorage,
  location: new URL("http://localhost/"),
  name: "",
});
Object.assign(doc, { visibilityState: "visible", hidden: false });
win.document = doc;
define("window", win);
define("document", doc);

type Slot = {
  value?: Any;
  deps?: unknown[];
  effect?: () => Any;
  cleanup?: Any;
  pending?: boolean;
  layout?: boolean;
};
let slots: Slot[] = [];
let cursor = 0;
let dirty = false;
let mounted = false;
let hook: typeof useAssistantChat;
let chat: ReturnType<typeof useAssistantChat>;
let projectId = "";
let readOnly = false;
let ended = 0;

const changed = (a?: unknown[], b?: unknown[]) =>
  !a ||
  !b ||
  a.length !== b.length ||
  a.some((item, index) => !Object.is(item, b[index]));

const reactHooks = {
  useState(initial: Any) {
    const index = cursor++;
    const own = slots;
    if (!own[index])
      own[index] = {
        value: typeof initial === "function" ? initial() : initial,
      };
    const slot = own[index]!;
    if (!(slot as Any).set) {
      (slot as Any).set = (next: Any) => {
        const value = typeof next === "function" ? next(slot.value) : next;
        if (!Object.is(value, slot.value)) {
          slot.value = value;
          if (own === slots) dirty = true;
        }
      };
    }
    return [slot.value, (slot as Any).set];
  },
  useRef(initial: Any) {
    const index = cursor++;
    if (!slots[index]) slots[index] = { value: { current: initial } };
    return slots[index]!.value;
  },
  useMemo(factory: () => Any, deps?: unknown[]) {
    const index = cursor++;
    const slot = slots[index];
    if (!slot || changed(slot.deps, deps))
      slots[index] = { value: factory(), deps };
    return slots[index]!.value;
  },
  useCallback(callback: Any, deps?: unknown[]) {
    return reactHooks.useMemo(() => callback, deps);
  },
  effect(effect: () => Any, deps: unknown[] | undefined, layout: boolean) {
    const index = cursor++;
    const slot = slots[index];
    if (!slot || changed(slot.deps, deps)) {
      slots[index] = {
        effect,
        deps,
        pending: true,
        layout,
        cleanup: slot?.cleanup,
      };
    }
  },
  useEffect(effect: () => Any, deps?: unknown[]) {
    reactHooks.effect(effect, deps, false);
  },
  useLayoutEffect(effect: () => Any, deps?: unknown[]) {
    reactHooks.effect(effect, deps, true);
  },
  useSyncExternalStore(
    subscribe: (notify: () => void) => () => void,
    snapshot: () => Any,
  ) {
    reactHooks.effect(
      () =>
        subscribe(() => {
          dirty = true;
        }),
      [subscribe],
      true,
    );
    return snapshot();
  },
};
define("__assistantQueueHooks", reactHooks);
define("__assistantQueueClient", {
  listenAssistantRuns: () => () => {},
  listen: () => () => {},
  snapshot: null,
});

const bundled = await build({
  entryPoints: [
    fileURLToPath(
      new URL(
        "../../../apps/web/src/features/assistant/useAssistantChat.ts",
        import.meta.url,
      ),
    ),
  ],
  bundle: true,
  write: false,
  format: "cjs",
  platform: "node",
  jsx: "automatic",
  define: { "import.meta.env": "{}" },
  logLevel: "silent",
  loader: { ".css": "empty", ".svg": "empty", ".png": "empty" },
  plugins: [
    {
      name: "assistant-test-hooks",
      setup(builder) {
        builder.onResolve({ filter: /^react$/ }, (args) =>
          args.importer.endsWith("/useAssistantChat.ts")
            ? { path: "hooks", namespace: "assistant-test" }
            : undefined,
        );
        builder.onResolve({ filter: /backend\/creationClient/ }, (args) =>
          args.importer.endsWith("/useAssistantChat.ts")
            ? { path: "client", namespace: "assistant-test" }
            : undefined,
        );
        builder.onLoad(
          { filter: /.*/, namespace: "assistant-test" },
          (args) => ({
            contents:
              args.path === "hooks"
                ? [
                    "useState",
                    "useRef",
                    "useMemo",
                    "useCallback",
                    "useEffect",
                    "useLayoutEffect",
                    "useSyncExternalStore",
                  ]
                    .map(
                      (name) =>
                        "export const " +
                        name +
                        " = globalThis.__assistantQueueHooks." +
                        name +
                        ";",
                    )
                    .join("\n")
                : "export const creationClient = () => globalThis.__assistantQueueClient;",
            loader: "js",
          }),
        );
      },
    },
  ],
});

const loadedModule = { exports: {} as Any };
new Function("require", "module", "exports", bundled.outputFiles[0]!.text)(
  createRequire(import.meta.url),
  loadedModule,
  loadedModule.exports,
);
hook = loadedModule.exports.useAssistantChat;

const catalog: Any = {
  models: [],
  generationModels: [],
  loading: false,
  connected: true,
  refreshAvailability: async () => {},
};

function render() {
  cursor = 0;
  dirty = false;
  chat = hook(
    projectId,
    catalog,
    () => {
      ended++;
    },
    ((key: string) => key) as Any,
    true,
    readOnly,
  );
  for (const layout of [true, false]) {
    for (const slot of slots) {
      if (slot.pending && slot.layout === layout) {
        slot.pending = false;
        if (typeof slot.cleanup === "function") slot.cleanup();
        slot.cleanup = slot.effect!();
      }
    }
  }
}

async function settle() {
  for (let i = 0; i < 12; i++) {
    if (mounted && dirty) render();
    await new Promise<void>((resolve) => setImmediate(resolve));
  }
  if (mounted && dirty) render();
}

function unmount() {
  if (!mounted) return;
  mounted = false;
  for (const slot of slots)
    if (typeof slot.cleanup === "function") slot.cleanup();
  slots = [];
}

const message = (
  id: string,
  role: "user" | "assistant",
  text: string,
  status: string,
): Any => ({ id, role, text, status });

function stream() {
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  let closed = false;
  const encoder = new TextEncoder();
  const response = new Response(
    new ReadableStream({
      start(value) {
        controller = value;
      },
      cancel() {
        closed = true;
      },
    }),
    { headers: { "Content-Type": "text/event-stream" } },
  );
  return {
    response,
    emit(event: unknown) {
      if (!closed)
        controller.enqueue(
          encoder.encode("data: " + JSON.stringify(event) + "\n\n"),
        );
    },
    close() {
      if (!closed) {
        closed = true;
        controller.close();
      }
    },
  };
}

function fixture(t: test.TestContext, queued = false) {
  localStorage.clear();
  sessionStorage.clear();
  slots = [];
  projectId = crypto.randomUUID();
  readOnly = false;
  ended = 0;
  const make = (id: string, messages: Any[] = []): Any => ({
    conversationId: id,
    messages,
    draft: "",
    draftContent: null,
    assets: [],
    skills: [],
    thinking: "auto",
    modelSelections: {},
    runtime: "default",
    revision: 1,
  });
  const initial = queued
    ? [
        message("first", "user", "first", "complete"),
        {
          ...message("failed", "assistant", "", "interrupted"),
          error: "turn failed",
        },
        message("queued-a", "user", "second", "queued"),
      ]
    : [];
  const data: Record<string, Any> = {
    "conversation-a": make("conversation-a", initial),
    "conversation-b": make("conversation-b", [
      message("other", "user", "other queued", "queued"),
    ]),
  };
  let active = "conversation-a";
  const calls: {
    method: string;
    path: string;
    body: Any;
    signal?: AbortSignal | null;
  }[] = [];
  const streams: ReturnType<typeof stream>[] = [];
  const f: Any = {
    data,
    calls,
    streams,
    reloadFails: false,
    conflictCode: "assistant_queue_pending",
    get active() {
      return active;
    },
    posts() {
      return calls.filter((call) => call.method === "POST");
    },
    openStream(signal?: AbortSignal | null) {
      const next = stream();
      streams.push(next);
      if (signal)
        signal.addEventListener("abort", () => next.close(), { once: true });
      return next;
    },
  };
  const json = (value: unknown, status = 200) =>
    new Response(JSON.stringify(value), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  t.mock.method(
    globalThis,
    "fetch",
    async (input: Any, options: RequestInit = {}) => {
      const url = new URL(String(input), "http://localhost");
      const method = options.method ?? "GET";
      const prefix = "/api/creation/projects/" + projectId + "/assistant";
      const path = url.pathname.startsWith(prefix)
        ? url.pathname.slice(prefix.length)
        : url.pathname;
      const body =
        typeof options.body === "string" ? JSON.parse(options.body) : undefined;
      calls.push({
        method,
        path: path + url.search,
        body,
        signal: options.signal,
      });
      if (method === "GET" && path === "")
        return json({ ...data[active], activeTurnId: null });
      if (method === "GET" && path === "/conversations")
        return json({
          activeId: active,
          items: Object.keys(data).map((id) => ({ id, title: id })),
        });
      if (method === "GET" && path === "/runtimes")
        return json([
          {
            id: "default",
            label: "Default",
            available: true,
            status: "ready",
            modelSource: "cli",
          },
        ]);
      if (method === "GET" && path.startsWith("/runtimes/"))
        return json({
          id: "default",
          label: "Default",
          available: true,
          status: "ready",
          modelSource: "cli",
        });
      if (method === "PUT" && path === "/draft") {
        Object.assign(data[body.conversationId]!, body);
        return json(data[body.conversationId]!);
      }
      let match = path.match(/^\/conversations\/([^/]+)$/);
      if (method === "GET" && match) {
        if (f.reloadFails)
          return json({ detail: "reload failed", code: "unavailable" }, 500);
        return json({ ...data[match[1]!] });
      }
      match = path.match(/^\/conversations\/([^/]+)\/activate$/);
      if (method === "POST" && match) {
        active = match[1]!;
        return json({ ...data[active], activeTurnId: null });
      }
      if (method === "POST" && path === "/turns") {
        const cid = body.conversationId ?? active;
        const current = data[cid];
        if (
          current.messages.some(
            (item: Any) => item.role === "user" && item.status === "queued",
          )
        ) {
          if (f.conflictCode === "assistant_queue_pending") {
            current.messages = [
              ...current.messages,
              message(body.id, "user", body.text, "queued"),
            ];
            Object.assign(current, {
              draft: "",
              draftContent: null,
              assets: [],
              skills: [],
              revision: current.revision + 1,
            });
          }
          return json({ detail: "conflict", code: f.conflictCode }, 409);
        }
        const next = f.openStream(options.signal);
        f.initial = { next, body, cid };
        return next.response;
      }
      if (method === "POST" && path === "/queue/dispatch") {
        const cid = url.searchParams.get("conversationId")!;
        const current = data[cid];
        const first = current.messages.find(
          (item: Any) => item.role === "user" && item.status === "queued",
        );
        assert.ok(first);
        const next = f.openStream(options.signal);
        current.messages = current.messages.map((item: Any) =>
          item.id === first.id ? { ...item, status: "complete" } : item,
        );
        current.messages.push(
          message("reply-" + first.id, "assistant", "", "streaming"),
        );
        f.dispatch = { next, cid, first: first.id };
        next.emit({
          type: "start",
          turnId: first.id,
          conversation: structuredClone(current),
        });
        return next.response;
      }
      match = path.match(/^\/turns\/([^/]+)\/stop$/);
      if (method === "POST" && match) {
        const cid = url.searchParams.get("conversationId")!;
        const current = data[cid];
        current.messages = current.messages.map((item: Any) =>
          item.status === "queued"
            ? { ...item, status: "cancelled" }
            : item.status === "streaming"
              ? { ...item, status: "stopped" }
              : item,
        );
        f.dispatch.next.emit({
          type: "end",
          turnId: match[1],
          conversation: structuredClone(current),
          error: null,
        });
        f.dispatch.next.close();
        return json({});
      }
      return json(
        {
          detail: "unexpected request " + method + " " + path,
          code: "unexpected",
        },
        404,
      );
    },
  );
  t.after(() => unmount());
  mounted = true;
  render();
  return f;
}

after(() => {
  unmount();
  for (const [name, descriptor] of originals) {
    if (descriptor) Object.defineProperty(globalThis, name, descriptor);
    else Reflect.deleteProperty(globalThis, name);
  }
});

async function setDraft(text: string) {
  chat.setContent([{ type: "text", text }]);
  await settle();
}

async function startInitial(f: Any) {
  await settle();
  await setDraft("first");
  const promise = chat.send();
  await settle();
  assert.ok(
    f.initial,
    JSON.stringify({
      calls: f.calls,
      error: chat.error,
      draftError: chat.draftError,
      loaded: chat.loaded,
    }),
  );
  const { next, body, cid } = f.initial;
  const current = f.data[cid];
  current.messages = [
    message(body.id, "user", "first", "complete"),
    message("first-reply", "assistant", "", "streaming"),
    message("queued-a", "user", "second", "queued"),
  ];
  Object.assign(current, {
    draft: "",
    draftContent: null,
    assets: [],
    skills: [],
  });
  next.emit({
    type: "start",
    turnId: body.id,
    conversation: structuredClone(current),
  });
  await settle();
  return { next, promise, done: { value: promise }, body, cid };
}

test("failed turn retains its queue and a 409 admission clears the draft and reloads without resending", async (t) => {
  const f = fixture(t);
  const initial = await startInitial(f);
  const current = f.data[initial.cid];
  current.messages[1] = {
    ...current.messages[1],
    status: "interrupted",
    error: "turn failed",
  };
  initial.next.emit({
    type: "end",
    conversation: structuredClone(current),
    error: "turn failed",
  });
  initial.next.close();
  await initial.promise;
  await settle();

  assert.equal(chat.error, "turn failed");
  assert.equal(chat.sending, false);
  assert.equal(chat.queuedCount, 1);
  assert.equal(chat.canResumeQueue, true);
  assert.equal(f.posts().length, 1);

  await setDraft("third");
  const before = f.calls.length;
  await chat.send();
  await settle();

  const calls = f.calls.slice(before);
  const turns = calls.filter(
    (call: Any) =>
      call.method === "POST" && call.path.split("?")[0] === "/turns",
  );
  assert.equal(turns.length, 1);
  assert.equal(turns[0].body.text, "third");
  assert.ok(
    calls.some(
      (call: Any) =>
        call.method === "GET" && call.path === "/conversations/conversation-a",
    ),
  );
  assert.equal(chat.value.draft, "");
  assert.equal(chat.value.draftContent, null);
  assert.deepEqual(chat.value.assets, []);
  assert.deepEqual(chat.value.skills, []);
  assert.equal(chat.error, "");
  assert.equal(chat.sending, false);
  assert.deepEqual(
    chat.value.messages
      .filter((item) => (item.status as string) === "queued")
      .map((item) => [item.text, item.id]),
    [
      ["second", "queued-a"],
      ["third", turns[0].body.id],
    ],
  );
  await chat.saveDraft();
  await settle();
  assert.equal(chat.value.draft, "");
  assert.equal(f.data["conversation-a"].draft, "");
  assert.equal(
    f.posts().filter((call: Any) => call.path.split("?")[0] === "/turns")
      .length,
    2,
  );
  assert.equal(
    f.posts().filter((call: Any) => call.path.startsWith("/queue/dispatch"))
      .length,
    0,
  );

  await setDraft("third");
  await chat.send();
  await settle();
  const second = f
    .posts()
    .filter((call: Any) => call.path.split("?")[0] === "/turns")
    .at(-1);
  assert.notEqual(second.body.id, turns[0].body.id);
});

test("other 409 errors preserve the composer draft", async (t) => {
  const f = fixture(t, true);
  f.conflictCode = "revision_conflict";
  await settle();
  await setDraft("keep me");
  await chat.send();
  await settle();
  assert.equal(chat.value.draft, "keep me");
  assert.equal(chat.error, "conflict");
  assert.equal(chat.queuedCount, 1);
});

test("accepted queued message remains resumable when reloading the conversation fails", async (t) => {
  const f = fixture(t, true);
  await settle();
  f.reloadFails = true;
  await setDraft("third");
  await chat.send();
  await settle();
  assert.equal(chat.value.draft, "");
  assert.equal(chat.queuePending, true);
  assert.equal(chat.canResumeQueue, true);
  assert.equal(chat.error, "conflict");
  assert.equal(f.posts().length, 1);
});

test("explicit Resume dispatches only the active conversation and consumes the streamed chain", async (t) => {
  const f = fixture(t, true);
  const other = structuredClone(f.data["conversation-a"]);
  await settle();
  await chat.changeConversation("conversation-b");
  await settle();
  assert.equal(chat.value.conversationId, "conversation-b");
  assert.equal(
    f.posts().filter((call: Any) => call.path.startsWith("/queue/dispatch"))
      .length,
    0,
  );
  const current = f.data["conversation-b"];
  current.messages.push(message("queued-c", "user", "third", "queued"));
  await chat.reload();
  await settle();
  await setDraft("unsent draft");

  const resume = chat.resumeQueue;
  const promise = resume();
  await resume();
  await settle();
  const dispatches = f
    .posts()
    .filter((call: Any) => call.path.startsWith("/queue/dispatch"));
  assert.equal(dispatches.length, 1);
  assert.equal(
    dispatches[0].path,
    "/queue/dispatch?conversationId=conversation-b",
  );
  assert.deepEqual(dispatches[0].body, {});
  assert.ok(dispatches[0].signal instanceof AbortSignal);
  assert.equal(chat.sending, true);
  assert.equal(chat.canResumeQueue, false);

  const { next } = f.dispatch;
  next.emit({ type: "delta", text: "Hello " });
  next.emit({ type: "delta", text: "queue" });
  await settle();
  assert.equal(chat.value.messages.at(-1)?.text, "Hello queue");

  current.messages.at(-1).status = "complete";
  current.messages.at(-1).text = "Hello queue";
  next.emit({
    type: "end",
    turnId: "other",
    nextTurnId: "queued-c",
    conversation: structuredClone(current),
    error: null,
  });
  current.messages.find((item: Any) => item.id === "queued-c").status =
    "complete";
  current.messages.push(message("reply-c", "assistant", "", "streaming"));
  next.emit({
    type: "start",
    turnId: "queued-c",
    conversation: structuredClone(current),
  });
  next.emit({ type: "delta", text: "final" });
  await settle();
  assert.equal(chat.sending, true);
  const last = chat.value.messages.filter(
    (item: Any) =>
      item.role === "assistant" &&
      (item.text === "final" || item.id === "reply-c"),
  );
  assert.ok(last.length > 0);

  current.messages.at(-1).status = "complete";
  current.messages.at(-1).text = "final";
  next.emit({
    type: "end",
    turnId: "queued-c",
    conversation: structuredClone(current),
    error: null,
  });
  next.close();
  await promise;
  await settle();

  assert.equal(chat.value.messages.at(-1)?.text, "final");
  assert.equal(chat.sending, false);
  assert.equal(chat.queuePending, false);
  assert.equal(chat.value.draft, "unsent draft");
  assert.deepEqual(f.data["conversation-a"].messages, other.messages);
  assert.equal(
    f.posts().filter((call: Any) => call.path.split("?")[0] === "/turns")
      .length,
    0,
  );
  await chat.resumeQueue();
  await settle();
  assert.equal(
    f.posts().filter((call: Any) => call.path.startsWith("/queue/dispatch"))
      .length,
    1,
  );
});

test("Stop cancels the resumed turn and remaining queued messages without restarting them", async (t) => {
  const f = fixture(t, true);
  f.data["conversation-a"].messages.push(
    message("queued-c", "user", "third", "queued"),
  );
  await settle();
  await setDraft("keep draft");
  const promise = chat.resumeQueue();
  await settle();
  f.dispatch.next.emit({ type: "delta", text: "partial" });
  await settle();
  assert.equal(chat.value.messages.at(-1)?.text, "partial");

  await chat.stop();
  await promise;
  await settle();

  const stops = f.posts().filter((call: Any) => call.path.includes("/stop"));
  assert.equal(stops.length, 1);
  assert.equal(
    stops[0].path,
    "/turns/queued-a/stop?conversationId=conversation-a",
  );
  assert.deepEqual(stops[0].body, {});
  assert.equal(chat.sending, false);
  assert.equal(chat.stopping, false);
  assert.equal(chat.queuePending, false);
  assert.equal(
    chat.value.messages.find((item) => item.id === "reply-queued-a")?.status,
    "stopped",
  );
  assert.equal(
    chat.value.messages.find((item) => item.id === "queued-c")
      ?.status as string,
    "cancelled",
  );
  assert.equal(chat.value.draft, "keep draft");
  assert.equal(f.data["conversation-b"].messages[0].status, "queued");
  await chat.resumeQueue();
  await settle();
  assert.equal(f.posts().length, 2);
});

test("unmounting detaches a resumed stream without sending a server stop", async (t) => {
  const f = fixture(t, true);
  await settle();
  const promise = chat.resumeQueue();
  await settle();
  const dispatch = f
    .posts()
    .find((call: Any) => call.path.startsWith("/queue/dispatch"));
  assert.equal(dispatch.signal.aborted, false);
  unmount();
  await promise;
  assert.equal(dispatch.signal.aborted, true);
  assert.equal(
    f.posts().filter((call: Any) => call.path.includes("/stop")).length,
    0,
  );
});

test("failed resumed turn keeps remaining messages queued for another explicit Resume", async (t) => {
  const f = fixture(t, true);
  const current = f.data["conversation-a"];
  current.messages.push(message("queued-c", "user", "third", "queued"));
  await settle();
  const promise = chat.resumeQueue();
  await settle();
  current.messages[current.messages.length - 1] = {
    ...current.messages.at(-1),
    status: "interrupted",
    error: "retry failed",
  };
  f.dispatch.next.emit({
    type: "end",
    conversation: structuredClone(current),
    error: "retry failed",
  });
  f.dispatch.next.close();
  await promise;
  await settle();
  assert.equal(chat.error, "retry failed");
  assert.equal(chat.queuedCount, 1);
  assert.equal(chat.canResumeQueue, true);
  assert.equal(f.posts().length, 1);
});
