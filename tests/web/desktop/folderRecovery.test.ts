import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import type { Translate } from "../../../apps/web/src/i18n/I18nProvider.tsx";
import { translate, translateDescriptor } from "../../../apps/web/src/i18n/messages.ts";

const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.startsWith(".") && !/\.[a-z]+$/i.test(specifier)) {
      for (const suffix of [".ts", ".tsx", ".css"]) {
        try { return nextResolve(specifier + suffix, context); } catch {}
      }
    }
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (url.endsWith(".css")) return { format: "module", shortCircuit: true, source: "" };
    if (!url.endsWith(".tsx")) return nextLoad(url, context);
    return {
      format: "module",
      shortCircuit: true,
      source: ts.transpileModule(readFileSync(new URL(url), "utf8"), {
        compilerOptions: {
          jsx: ts.JsxEmit.ReactJSX,
          module: ts.ModuleKind.ESNext,
          target: ts.ScriptTarget.ESNext,
        },
      }).outputText,
    };
  },
});
const { FolderRecoveryView, applyFolderSave, performDesktopRestart } = await import(
  "../../../apps/web/src/features/canvas/FolderRecovery.tsx"
);
hooks.deregister();

function translateFor(locale: "zh-CN" | "en-US"): Translate {
  return ((input, params) =>
    typeof input === "string" ? translate(locale, input, params) : translateDescriptor(locale, input)) as Translate;
}

function render(
  locale: "zh-CN" | "en-US",
  state: {
    issues: Partial<Record<"OPENDIRECTOR_ROOT" | "HF_HOME" | "APP_CONFIG", string>>;
    custom: Partial<Record<"OPENDIRECTOR_ROOT" | "HF_HOME", boolean>>;
    saved: Partial<Record<"OPENDIRECTOR_ROOT" | "HF_HOME", boolean>>;
  },
  overrides: Partial<Parameters<typeof FolderRecoveryView>[0]> = {},
) {
  return renderToStaticMarkup(createElement(FolderRecoveryView, {
    issues: state.issues,
    custom: state.custom,
    saved: state.saved,
    editing: null,
    busy: false,
    failed: false,
    canRestart: true,
    restartState: "idle",
    t: translateFor(locale),
    onChoose: () => {},
    onClear: () => {},
    onRestart: () => {},
    onSelect: () => {},
    onClosePicker: () => {},
    ...overrides,
  }));
}

const initial = {
  issues: { OPENDIRECTOR_ROOT: "old-token" },
  custom: {},
  saved: {},
} as const;

test("saving a recovery folder keeps choose, clear and desktop restart actions visible", () => {
  const state = applyFolderSave(initial, "OPENDIRECTOR_ROOT", "/new/projects", {
    saved: true, token: "new-token", custom: true,
  });
  assert.equal(state.issues.OPENDIRECTOR_ROOT, "new-token");
  assert.equal(state.custom.OPENDIRECTOR_ROOT, true);
  assert.equal(state.saved.OPENDIRECTOR_ROOT, true);

  const en = render("en-US", state);
  assert.match(en, /<button[^>]*>Choose folder<\/button>/);
  assert.match(en, /<button[^>]*>Clear selection<\/button>/);
  assert.ok(en.includes("Selection updated. Restart to continue."));
  assert.match(en, /<button[^>]*>Restart OpenDirector<\/button>/);
  assert.ok(en.includes('</div></div><span class="cw-folder-recovery-status" role="status">'));
  assert.ok(en.indexOf('class="cw-folder-recovery-row"') < en.indexOf('class="cw-folder-recovery-status"'));

  const zh = render("zh-CN", state);
  assert.match(zh, /<button[^>]*>选择文件夹<\/button>/);
  assert.match(zh, /<button[^>]*>清除选择<\/button>/);
  assert.ok(zh.includes("选择已更新，请重启。"));
  assert.match(zh, /<button[^>]*>重启 OpenDirector<\/button>/);
});

test("clearing a custom recovery folder keeps choose and restart but removes the clear action", () => {
  const state = applyFolderSave(initial, "OPENDIRECTOR_ROOT", null, {
    saved: true, token: "missing", custom: false,
  });
  assert.equal(state.issues.OPENDIRECTOR_ROOT, "missing");
  assert.equal(state.custom.OPENDIRECTOR_ROOT, false);

  const html = render("en-US", state);
  assert.match(html, /<button[^>]*>Choose folder<\/button>/);
  assert.ok(!html.includes("Clear selection"));
  assert.ok(html.includes("Selection updated. Restart to continue."));
  assert.match(html, /<button[^>]*>Restart OpenDirector<\/button>/);
  assert.ok(html.includes('</div></div><span class="cw-folder-recovery-status" role="status">'));
});

test("restart progress and failure notices render in both languages", () => {
  assert.ok(render("en-US", initial, { restartState: "restarting" }).includes("Restarting OpenDirector…"));
  assert.ok(render("zh-CN", initial, { restartState: "restarting" }).includes("正在重启 OpenDirector…"));
  const failed = render("en-US", initial, { restartState: "failed" });
  assert.ok(failed.includes("Could not restart OpenDirector. Quit the app and open it again."));
  assert.ok(failed.includes('role="alert"'));
});

test("the browser recovery page omits the desktop restart action when no bridge is present", () => {
  const html = render("en-US", initial, { canRestart: false });
  assert.match(html, /<button[^>]*>Choose folder<\/button>/);
  assert.ok(!html.includes("Restart OpenDirector"));
});

test("desktop restart maps explicit bridge outcomes and calls the bridge once", async () => {
  const calls: string[] = [];
  const bridge = (result: "restarted" | "cancelled" | "failed" | Error) => ({
    restart: async () => {
      calls.push(String(result));
      if (result instanceof Error) throw result;
      return result;
    },
  });
  assert.equal(await performDesktopRestart(bridge("restarted")), "restarting");
  assert.equal(await performDesktopRestart(bridge("cancelled")), "idle");
  assert.equal(await performDesktopRestart(bridge("failed")), "failed");
  assert.equal(await performDesktopRestart(bridge(new Error("boom"))), "failed");
  assert.equal(await performDesktopRestart(undefined), "idle");
  assert.deepEqual(calls, ["restarted", "cancelled", "failed", "Error: boom"]);
});

test("recovery layout keeps status text on its own full-width row", () => {
  const css = readFileSync(new URL("../../../apps/web/src/features/canvas/settings.css", import.meta.url), "utf8");
  assert.match(css, /\.cw-folder-recovery \.cw-workspace-field\s*\{[^}]*display:\s*block/);
  assert.match(css, /\.cw-folder-recovery-row\s*\{[^}]*justify-content:\s*space-between/);
  assert.match(css, /\.cw-folder-recovery-status\s*\{[^}]*display:\s*block/);
});
