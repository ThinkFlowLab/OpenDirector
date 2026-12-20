import assert from "node:assert/strict";
import test from "node:test";
import { cycleTabFocus, EDITOR_FOCUS_SELECTOR } from "../../../apps/web/src/features/canvas/cycleTabFocus.ts";

function withFocus(run: (fixture: ReturnType<typeof focusFixture>) => void) {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fixture = focusFixture();
  Object.defineProperty(globalThis, "document", { configurable: true, value: fixture.document });
  try { run(fixture); }
  finally {
    if (previous) Object.defineProperty(globalThis, "document", previous);
    else Reflect.deleteProperty(globalThis, "document");
  }
}

function focusFixture() {
  const document: { activeElement: unknown } = { activeElement: null };
  const effects: string[] = [];
  const candidate = (name: string) => ({ focus() { document.activeElement = this; effects.push(name); } });
  const first = candidate("first"), middle = candidate("middle"), last = candidate("last");
  let candidates = [first, middle, last];
  const selectors: string[] = [];
  const root = {
    querySelectorAll(selector: string) { selectors.push(selector); return candidates; },
  } as unknown as HTMLElement;
  const event = (key = "Tab", shiftKey = false) => ({
    key, shiftKey, preventDefault() { effects.push("prevent"); },
  });
  return { document, effects, first, middle, last, root, selectors, event,
    setCandidates(value: typeof candidates) { candidates = value; } };
}

for (const shiftKey of [false, true]) {
  test(`${shiftKey ? "Shift+Tab" : "Tab"} wraps from root to its original boundary`, () => withFocus(f => {
    f.document.activeElement = f.root;
    cycleTabFocus(f.event("Tab", shiftKey), f.root);
    assert.deepEqual(f.effects, ["prevent", shiftKey ? "last" : "first"]);
    assert.equal(f.document.activeElement, shiftKey ? f.last : f.first);
  }));
}

test("Tab at last and Shift+Tab at first wrap; opposite directions use native traversal", () => withFocus(f => {
  for (const [active, shift, expected] of [
    [f.last, false, ["prevent", "first"]],
    [f.first, true, ["prevent", "last"]],
    [f.first, false, []],
    [f.last, true, []],
    [f.middle, false, []],
    [f.middle, true, []],
    [{}, false, []],
  ] as const) {
    f.effects.length = 0;
    f.document.activeElement = active;
    cycleTabFocus(f.event("Tab", shift), f.root);
    assert.deepEqual(f.effects, expected);
  }
}));

test("empty and absent roots suppress Tab without changing focus", () => withFocus(f => {
  const previous = {};
  f.document.activeElement = previous;
  f.setCandidates([]);
  for (const root of [f.root, null]) {
    f.effects.length = 0;
    cycleTabFocus(f.event(), root);
    assert.deepEqual(f.effects, ["prevent"]);
    assert.equal(f.document.activeElement, previous);
  }
}));

test("one candidate cycles once in either direction", () => withFocus(f => {
  f.setCandidates([f.first]);
  for (const shift of [false, true]) {
    f.effects.length = 0;
    f.document.activeElement = f.first;
    cycleTabFocus(f.event("Tab", shift), f.root);
    assert.deepEqual(f.effects, ["prevent", "first"]);
  }
}));

test("non-Tab keys neither query candidates nor consume their host handling", () => withFocus(f => {
  for (const key of ["Escape", "ArrowLeft", "Enter"]) cycleTabFocus(f.event(key), f.root);
  assert.deepEqual(f.effects, []);
  assert.deepEqual(f.selectors, []);
}));

test("candidate selectors retain textarea and disabled filters chosen by the host", () => withFocus(f => {
  const imageSelector = 'button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex="0"]';
  cycleTabFocus(f.event(), f.root);
  cycleTabFocus(f.event(), f.root, imageSelector);
  assert.deepEqual(f.selectors, [EDITOR_FOCUS_SELECTOR, imageSelector]);
  assert.ok(EDITOR_FOCUS_SELECTOR.includes("textarea:not([disabled])"));
  assert.ok(!imageSelector.includes("textarea"));
}));
