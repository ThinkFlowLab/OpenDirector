import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";
import type { ChatAsset, ChatMessage } from "../../../apps/web/src/backend/chat.ts";
import type { Translate } from "../../../apps/web/src/i18n/I18nProvider.tsx";
import { translate } from "../../../apps/web/src/i18n/messages.ts";

const hooks = registerHooks({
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
const { SentUserMessageParts } = await import(
  "../../../apps/web/src/features/assistant/SentUserMessageParts.tsx"
);
hooks.deregister();

const longName =
  "角色三视图设定稿：在同一张画面中并排绘制同一人物的正面、侧面（90度侧脸）和背面三个视角，三个人物高度尽量一致、脚部处于同一水平线，穿着与发型在三视图中完全一致.png";
const asset: ChatAsset = { id: "long", name: longName, type: "image/png", size: 1, fingerprint: "fp" };
const message: ChatMessage = {
  id: "m1",
  role: "user",
  status: "complete",
  text: `替换成${longName}，场景为 nvdia 大楼`,
  assets: [asset],
  content: [
    { type: "text", text: "替换成" },
    { type: "reference", assetId: "long", name: longName },
    { type: "text", text: "，场景为 nvdia 大楼" },
  ],
};

for (const locale of ["zh-CN", "en-US"] as const) {
  test(`sent reference chip truncates its label (${locale})`, () => {
    const t = ((key, params) => translate(locale, key, params)) as Translate;
    const html = renderToStaticMarkup(
      createElement(SentUserMessageParts, { message, masked: false, assetPreviews: {}, t }),
    );
    assert.match(html, /class="cw-chat-reference"[^>]*title="角色三视图设定稿/);
    assert.match(html, /aria-label="[^"]*角色三视图设定稿/);
    assert.match(html, /<span class="cw-chat-reference-label">角色三视图设定稿/);
  });
}

test("AssistantPanel renders sent user messages through SentUserMessageParts", () => {
  const source = readFileSync(
    new URL("../../../apps/web/src/features/assistant/AssistantPanel.tsx", import.meta.url),
    "utf8",
  );
  assert.match(source, /<SentUserMessageParts\b/);
  assert.doesNotMatch(source, /<span>\{part\.name\}<\/span>/);
});
