import test from "node:test";
import assert from "node:assert/strict";
import {
  APP_SHORTCUTS,
  appShortcutsAvailable,
  helpShortcutRows,
  matchesShortcut,
  shortcutAriaKeys,
  shortcutKeys,
} from "../src/canvas/shortcuts.ts";
import { zhCN } from "../src/i18n/messages/zh-CN/index.ts";
import type { MessageKey } from "../src/i18n/types.ts";

const t = (key: MessageKey) => {
  const value = zhCN[key];
  return typeof value === "string" ? value : value.other;
};

test("the displayed keys match the keys the handlers listen for", () => {
  assert.equal(shortcutKeys("settings", false), "Ctrl+,");
  assert.equal(shortcutKeys("settings", true), "⌘,");
  assert.equal(shortcutKeys("redo", false), "Ctrl+Shift+Z");
  assert.equal(shortcutKeys("redo", true), "⇧⌘Z");
  assert.equal(shortcutKeys("help", false), "?");
  assert.equal(shortcutAriaKeys("new-project"), "Control+N Meta+N");
  assert.equal(shortcutAriaKeys("help"), "?");
});

test("a printed key matches its spelled combo", () => {
  assert.ok(
    matchesShortcut({ key: ",", ctrlKey: true }, "settings"),
  );
  assert.ok(
    matchesShortcut({ key: "z", metaKey: true, shiftKey: true }, "redo"),
  );
  assert.ok(
    matchesShortcut({ key: "A", ctrlKey: true }, "select-all"),
  );
  assert.equal(matchesShortcut({ key: ",", ctrlKey: true }, "undo"), false);
  assert.equal(matchesShortcut({ key: "n", ctrlKey: false }, "new-project"), false);
  assert.equal(matchesShortcut({ key: "n", ctrlKey: true, shiftKey: true }, "new-project"), false);
});

test("shifted characters match their combo and unshifted keys do not", () => {
  assert.ok(matchesShortcut({ key: "?", shiftKey: true }, "help"));
  assert.ok(matchesShortcut({ key: "!", shiftKey: true }, "fit"));
  assert.ok(matchesShortcut({ key: "1", shiftKey: true }, "fit"));
  assert.ok(matchesShortcut({ key: "@", shiftKey: true }, "fit-selection"));
  assert.ok(matchesShortcut({ key: "2", shiftKey: true }, "fit-selection"));
  assert.equal(matchesShortcut({ key: "1", shiftKey: false }, "fit"), false);
  assert.equal(matchesShortcut({ key: "2", shiftKey: false }, "fit-selection"), false);
  assert.equal(matchesShortcut({ key: "t", shiftKey: true }, "add-text"), false);
});

test("every help row has a label and a key hint", () => {
  for (const [label, keys] of helpShortcutRows(t, false)) {
    assert.ok(label.length > 0, `label for ${keys}`);
    assert.ok(keys.length > 0, `keys for ${label}`);
  }
});

test("the help dialog only lists the app shortcuts in the desktop shell", () => {
  assert.equal(appShortcutsAvailable(), false);
  const keys = helpShortcutRows(t, false).map(([, hint]) => hint);
  for (const appShortcut of APP_SHORTCUTS) {
    assert.equal(
      keys.includes(shortcutKeys(appShortcut, false)),
      false,
      `${appShortcut} is not a page shortcut`,
    );
  }
  assert.ok(keys.includes("Ctrl+Z"));
  assert.ok(keys.includes("Ctrl+A"));
  assert.ok(keys.includes("Shift+1 / Shift+2"));
  assert.ok(keys.includes("Delete / Backspace"));
});

test("the desktop chrome marker turns the app shortcut rows on", () => {
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { documentElement: { hasAttribute: () => true } },
  });
  try {
    assert.equal(appShortcutsAvailable(), true);
    const keys = helpShortcutRows(t, false).map(([, hint]) => hint);
    for (const appShortcut of APP_SHORTCUTS) {
      assert.ok(
        keys.includes(shortcutKeys(appShortcut, false)),
        `${appShortcut} is advertised in the desktop shell`,
      );
    }
  } finally {
    Object.defineProperty(globalThis, "document", {
      configurable: true,
      value: undefined,
    });
  }
});
