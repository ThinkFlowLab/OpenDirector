import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import test from "node:test";
import React from "react";
import ts from "typescript";
import type { useAssistantChat } from "../../../apps/web/src/features/assistant/useAssistantChat.ts";
import type { ChatMessage, Conversation, RuntimeInfo } from "../../../apps/web/src/backend/chat.ts";
import type { BackendModels } from "../../../apps/web/src/backend/models.ts";

type Chat = ReturnType<typeof useAssistantChat>;
type Mode = "auth" | "complete" | "failed" | "interrupted" | "stopped";
type Slot = {
  value?: any;
  set?: (next: any) => void;
  deps?: readonly unknown[];
  cleanup?: any;
  current?: unknown;
};

const internals = (React as unknown as {
  __CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE: { H: unknown };
}).__CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE;

const hookUrl = new URL("../../../apps/web/src/features/assistant/useAssistantChat.ts", import.meta.url);
const sourceRoot = new URL("../../../apps/web/src/", import.meta.url).href;
const compiled = new Map<string, string>();
let generation = 0;

const loader = registerHooks({
  resolve(specifier, context, nextResolve) {
    const parent = context.parentURL;
    const version = parent?.startsWith(sourceRoot)
      ? new URL(parent).searchParams.get("claudeAuth")
      : null;
    if (!version || !specifier.startsWith(".")) return nextResolve(specifier, context);
    const target = new URL(specifier, parent!.split("?")[0]);
    const candidates = [target.href, target.href + ".ts", target.href + ".tsx", target.href + "/index.ts", target.href + "/index.tsx"];
    const found = candidates.find((candidate) => {
      const path = fileURLToPath(candidate);
      return existsSync(path) && /\.(ts|tsx|json|js|css)$/.test(path);
    });
    if (!found) return nextResolve(specifier, { ...context, parentURL: parent!.split("?")[0] });
    return { url: found + "?claudeAuth=" + version, shortCircuit: true };
  },
  load(url, context, nextLoad) {
    if (!url.startsWith(sourceRoot) || !new URL(url).searchParams.has("claudeAuth")) return nextLoad(url, context);
    const base = url.split("?")[0];
    if (base.endsWith(".css")) return { format: "module", shortCircuit: true, source: "" };
    if (base.endsWith(".ts") || base.endsWith(".tsx")) {
      let source = compiled.get(base);
      if (source === undefined) {
        source = ts.transpileModule(readFileSync(new URL(base), "utf8"), {
          fileName: fileURLToPath(base),
          compilerOptions: {
            jsx: ts.JsxEmit.ReactJSX,
            module: ts.ModuleKind.ESNext,
            target: ts.ScriptTarget.ESNext,
          },
        }).outputText;
        compiled.set(base, source);
      }
      return { format: "module", shortCircuit: true, source };
    }
    return nextLoad(base, context);
  },
});

test.after(() => loader.deregister());

const claude: RuntimeInfo = {
  id: "claude", label: "Claude Code", group: "harness", modelSource: "cli",
  modelOverride: true, available: true, status: "ready",
};

function storage(): Storage {
  const values = new Map<string, string>();
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => { values.set(key, String(value)); },
    removeItem: (key) => { values.delete(key); },
    clear: () => { values.clear(); },
    key: (index) => [...values.keys()][index] ?? null,
    get length() { return values.size; },
  };
}

async function fixture(t: test.TestContext, initial: "ready" | "signed-out" = "ready") {
  const g = globalThis as any;
  const globals = ["window", "document", "localStorage", "sessionStorage", "addEventListener", "removeEventListener"];
  const savedGlobals = new Map(globals.map((key) => [key, Object.getOwnPropertyDescriptor(g, key)]));
  const setGlobal = (key: string, value: unknown) =>
    Object.defineProperty(g, key, { configurable: true, writable: true, value });
  const events = new EventTarget();
  for (const key of ["addEventListener", "removeEventListener"]) {
    if (!savedGlobals.get(key)) setGlobal(key, (events as any)[key].bind(events));
  }
  setGlobal("window", g);
  setGlobal("document", events);
  setGlobal("localStorage", storage());
  setGlobal("sessionStorage", storage());

  let conversation: Conversation = {
    conversationId: crypto.randomUUID(), messages: [], draft: "", assets: [],
    thinking: "auto", modelSelections: {}, runtime: "claude", revision: 0,
  };
  let runtime: RuntimeInfo = initial === "signed-out" ? { ...claude, status: "needs_login" } : { ...claude };
  let next: Mode = "auth";
  const requests: any[] = [];
  const urls: string[] = [];
  let holdStatus: Promise<void> | undefined;
  let held = false;

  t.mock.method(globalThis, "fetch", async (input: string | URL | Request, init?: RequestInit) => {
    const url = String(input);
    urls.push(url);
    if (url.includes("/assistant/runtimes?probe=false")) return Response.json([{ ...claude, status: "checking" }]);
    if (/\/assistant\/runtimes\/claude\/status/.test(url)) {
      const snapshot = { ...runtime };
      if (holdStatus) {
        const waiting = holdStatus;
        holdStatus = undefined;
        held = true;
        await waiting;
      }
      return Response.json(snapshot);
    }
    if (url.endsWith("/assistant/conversations")) {
      return Response.json({ activeId: conversation.conversationId, items: [] });
    }
    if (url.endsWith("/assistant/turns") && init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      requests.push(body);
      const reply = {
        id: crypto.randomUUID(), role: "assistant", runtime: "claude",
        text: next === "complete" ? "Recovered" : "",
        status: next === "auth" ? "failed" : next,
        ...(next === "auth" ? { error: "Claude Code is not signed in.", errorCode: "agent_cli_login" } : {}),
      } as ChatMessage;
      if (next === "auth") runtime = { ...claude, status: "needs_login", authenticationFailed: true };
      if (next === "complete") runtime = { ...claude, status: "ready" };
      conversation = {
        ...conversation,
        revision: (conversation.revision ?? 0) + 1,
        draft: "",
        messages: [
          ...(body.revisionOf ? [] : conversation.messages),
          { id: body.id, role: "user", text: body.text, runtime: "claude" } as ChatMessage,
          reply,
        ],
      };
      const events = [{ type: "start", conversation }, { type: "end", conversation, error: null }];
      return new Response(
        events.map((event) => ["data: " + JSON.stringify(event), "", ""].join("\n")).join(""),
        { headers: { "Content-Type": "text/event-stream" } },
      );
    }
    if (url.endsWith("/assistant/draft")) return Response.json({});
    if (/\/assistant(?:\/conversations\/[^/?]+)?(?:\?|$)/.test(url)) {
      return Response.json({ ...conversation, activeTurnId: null });
    }
    return Response.json({});
  });

  const mounted: { unmount: () => void }[] = [];
  t.after(() => {
    for (const item of mounted.splice(0)) item.unmount();
    for (const [key, descriptor] of savedGlobals) {
      if (descriptor) Object.defineProperty(g, key, descriptor);
      else delete g[key];
    }
  });

  const project = crypto.randomUUID();
  const catalog = {
    models: [], generationModels: [], loading: false, connected: true,
    refreshAvailability: async () => {},
  } as unknown as BackendModels;

  async function mount() {
    const mod = await import(hookUrl.href + "?claudeAuth=" + ++generation) as { useAssistantChat: typeof useAssistantChat };
    const slots: Slot[] = [];
    let index = 0;
    let dirty = true;
    let active = true;
    let chat: Chat;
    let pending: (() => void)[] = [];
    const same = (a?: readonly unknown[], b?: readonly unknown[]) =>
      !!a && !!b && a.length === b.length && a.every((value, i) => Object.is(value, b[i]));
    const dispatcher = {
      useState(init: any) {
        const i = index++;
        if (!slots[i]) {
          const slot: Slot = { value: typeof init === "function" ? init() : init };
          slot.set = (value: any) => {
            const updated = typeof value === "function" ? value(slot.value) : value;
            if (!Object.is(updated, slot.value)) {
              slot.value = updated;
              dirty = true;
            }
          };
          slots[i] = slot;
        }
        return [slots[i].value, slots[i].set];
      },
      useRef(init: unknown) {
        const i = index++;
        return slots[i] ?? (slots[i] = { current: init });
      },
      useMemo(fn: () => unknown, deps?: readonly unknown[]) {
        const i = index++;
        if (!slots[i] || !same(slots[i].deps, deps)) slots[i] = { value: fn(), deps };
        return slots[i].value;
      },
      useCallback(fn: unknown, deps?: readonly unknown[]) {
        return dispatcher.useMemo(() => fn, deps);
      },
      useEffect(fn: () => unknown, deps?: readonly unknown[]) {
        const i = index++;
        const previous = slots[i];
        if (!previous || !same(previous.deps, deps)) {
          const slot: Slot = { deps };
          slots[i] = slot;
          pending.push(() => {
            if (typeof previous?.cleanup === "function") previous.cleanup();
            slot.cleanup = fn();
          });
        }
      },
      useLayoutEffect(fn: () => unknown, deps?: readonly unknown[]) {
        dispatcher.useEffect(fn, deps);
      },
      useSyncExternalStore(_subscribe: unknown, get: () => unknown) {
        return get();
      },
    };
    const render = () => {
      index = 0;
      dirty = false;
      const previous = internals.H;
      internals.H = dispatcher;
      try {
        chat = mod.useAssistantChat(project, catalog, () => {}, ((key: string) => key) as any, true);
      } finally {
        internals.H = previous;
      }
      const effects = pending;
      pending = [];
      effects.forEach((effect) => effect());
    };
    const instance = {
      get chat() { return chat; },
      async settle() {
        for (let i = 0; i < 5; i++) {
          if (active && dirty) render();
          await delay(5);
        }
        if (active && dirty) render();
      },
      async draft(text: string) {
        chat.setContent([{ type: "text", text }]);
        await instance.settle();
      },
      async send(text = "hello") {
        await instance.draft(text);
        await chat.send();
        await instance.settle();
      },
      unmount() {
        if (!active) return;
        active = false;
        for (const slot of slots) {
          if (typeof slot?.cleanup === "function") slot.cleanup();
        }
      },
    };
    mounted.push(instance);
    await instance.settle();
    assert.equal(instance.chat.loaded, true, String(instance.chat.error));
    return instance;
  }

  return {
    mount,
    requests,
    urls,
    runtime: () => runtime,
    setNext(mode: Mode) { next = mode; },
    holdNextStatus() {
      let release!: () => void;
      held = false;
      holdStatus = new Promise<void>((resolve) => { release = resolve; });
      return { release, held: () => held };
    },
  };
}

function assertFailed(chat: Chat) {
  assert.equal(chat.runtimes[0].status, "needs_login");
  assert.equal(chat.runtimes[0].authenticationFailed, true);
}

for (const edit of [false, true]) {
  test("Claude authentication recovers through " + (edit ? "edit and resend" : "a new message") + " only after completion", async (t) => {
    const f = await fixture(t);
    let view = await f.mount();
    assert.equal(view.chat.canSend, true);
    await view.send("first");
    assertFailed(view.chat);

    view.unmount();
    view = await f.mount();
    assertFailed(view.chat);
    assert.equal(view.chat.value.messages.at(-1)?.errorCode, "agent_cli_login");
    assert.equal(view.chat.canSend, true);

    await view.chat.refreshRuntimes("claude", undefined, true, true);
    await view.settle();
    assert.ok(f.urls.at(-1)?.endsWith("/claude/status?retry=true"));
    assertFailed(view.chat);
    assert.equal(view.chat.canSend, true);

    const submit = async (mode: Mode) => {
      f.setNext(mode);
      const count = f.requests.length;
      if (edit) {
        const user = view.chat.value.messages.find((message) => message.role === "user")!;
        view.chat.beginEdit(user);
        await view.settle();
        await view.send("edited message");
        assert.equal(f.requests.at(-1)?.revisionOf, user.id);
      } else {
        await view.send("another message");
        assert.equal(f.requests.at(-1)?.revisionOf, undefined);
      }
      assert.equal(f.requests.length, count + 1);
      assert.equal(view.chat.error, "");
    };

    await submit("auth");
    assertFailed(view.chat);

    for (const mode of ["failed", "interrupted", "stopped"] as const) {
      await submit(mode);
      assertFailed(view.chat);
    }

    await view.chat.refreshRuntimes("claude", undefined, true, true);
    await view.settle();
    assertFailed(view.chat);

    const stale = f.holdNextStatus();
    const checking = view.chat.refreshRuntimes("claude", undefined, true, true);
    await view.settle();
    assert.equal(stale.held(), true);

    await submit("complete");
    assert.equal(view.chat.runtimes[0].status, "ready");
    assert.equal(view.chat.runtimes[0].authenticationFailed, undefined);
    assert.equal(f.runtime().status, "ready");

    stale.release();
    await checking;
    await view.settle();
    assert.equal(view.chat.runtimes[0].status, "ready");
    assert.equal(view.chat.runtimes[0].authenticationFailed, undefined);

    view.unmount();
    view = await f.mount();
    assert.equal(view.chat.runtimes[0].status, "ready");
    assert.equal(view.chat.runtimes[0].authenticationFailed, undefined);
    assert.equal(view.chat.canSend, true);
  });
}

test("initial signed-out Claude blocks sending and editing and resending", async (t) => {
  const f = await fixture(t, "signed-out");
  let view = await f.mount();

  const assertBlocked = async () => {
    assert.equal(view.chat.runtimes[0].status, "needs_login");
    assert.notEqual(view.chat.runtimes[0].authenticationFailed, true);
    await view.draft("blocked message");
    assert.equal(view.chat.canSend, false);
    await view.chat.send();
    await view.settle();
    assert.equal(f.requests.length, 0);
  };

  await assertBlocked();
  await view.chat.refreshRuntimes("claude", undefined, true, true);
  await view.settle();
  await assertBlocked();

  view.unmount();
  view = await f.mount();
  await assertBlocked();

  view.chat.beginEdit({ id: crypto.randomUUID(), role: "user", text: "previous message" } as ChatMessage);
  await view.settle();
  assert.ok(view.chat.editing);
  await view.send("edited previous message");
  assert.equal(view.chat.canSend, false);
  assert.equal(f.requests.length, 0);
});
