import { createElement, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import type { ChatAsset, ChatMessage } from "../../apps/web/src/backend/chat";
import { assetDisplayName } from "../../apps/web/src/features/library/assetNames.ts";
import { SentUserMessageParts } from "../../apps/web/src/features/assistant/SentUserMessageParts";
import { setActiveLocale, translate } from "../../apps/web/src/i18n/messages";
import type { Translate } from "../../apps/web/src/i18n/I18nProvider";
import type { Locale } from "../../apps/web/src/i18n/types";
import type { ReferenceContent } from "../../apps/web/src/features/assistant/chatReferenceContent.ts";
import "../../apps/web/src/features/assistant/assistant-panel.css";
import "../../apps/web/src/features/assistant/assistant-experience.css";
import "../../apps/web/src/features/canvas/reference-mentions.css";

const LONG_ZH =
  "角色三视图设定稿：在同一张画面中并排绘制同一人物的正面、侧面（90度侧脸）和背面三个视角，三个人物高度尽量一致、脚部处于同一水平线，穿着与发型在三视图中完全一致.png";
const LONG_EN =
  "Character three-view turnaround sheet: front, 90-degree side and back of the same person on one page, aligned feet and identical costume.png";
const SHORT_ZH = "导演台 1 · 动作预演";

const imageAsset = (id: string, name: string): ChatAsset => ({
  id,
  name,
  type: "image/png",
  size: 1024,
  fingerprint: `fp-${id}`,
});

const videoAsset = (id: string, name: string): ChatAsset => ({
  id,
  name,
  type: "video/mp4",
  size: 2048,
  fingerprint: `fp-${id}`,
});

const reference = (asset: ChatAsset) => ({
  type: "reference" as const,
  assetId: asset.id,
  name: asset.name,
});

function sentMessage(
  id: string,
  assets: ChatAsset[],
  content: ReferenceContent,
): ChatMessage {
  return {
    id,
    role: "user",
    status: "complete",
    text: content.map((part) => (part.type === "text" ? part.text : part.name)).join(""),
    content,
    assets,
  };
}

function bubble(
  key: string,
  message: ChatMessage,
  t: Translate,
  toggleLabel: string,
): ReactNode {
  return createElement(
    "article",
    { key, className: "cw-assistant-message is-user", "data-case": key },
    createElement(
      "div",
      { className: "cw-assistant-message-text" },
      createElement(SentUserMessageParts, {
        message,
        masked: false,
        assetPreviews: {},
        t,
      }),
    ),
    createElement(
      "div",
      { className: "cw-chat-attachments" },
      createElement(
        "button",
        {
          type: "button",
          className: "cw-chat-attachments-toggle",
          "aria-expanded": "true",
        },
        toggleLabel,
      ),
    ),
  );
}

function composerChip(name: string) {
  return createElement(
    "span",
    { className: "cw-chat-reference", "data-composer-chip": name },
    createElement("span", {
      "data-reference-icon": "1",
      "aria-hidden": "true",
    }),
    createElement(
      "span",
      { className: "cw-chat-reference-label" },
      assetDisplayName(name),
    ),
  );
}

export function mountReferenceOverflow(element: HTMLElement) {
  const root = createRoot(element);
  return {
    render(
      locale: Locale = "zh-CN",
      panelWidth = 420,
      theme: "dark" | "light" = "dark",
    ) {
      setActiveLocale(locale);
      document.documentElement.dataset.theme = theme;
      const t = ((key, params) => translate(locale, key, params)) as Translate;
      const toggle = translate(locale, "assistant.media.collapse");
      const longImage = imageAsset("long-image", LONG_ZH);
      const shortVideo = videoAsset("short-video", SHORT_ZH);
      const longEnglish = imageAsset("long-en", LONG_EN);
      const iconOnly = imageAsset("icon-only", "");
      root.render(
        createElement(
          "aside",
          {
            className: "cw-assistant-panel",
            style: {
              position: "relative",
              width: panelWidth,
              height: "auto",
              inset: "auto",
            },
          },
          bubble(
            "long-zh",
            sentMessage(
              "long-zh",
              [shortVideo, longImage],
              [
                { type: "text", text: "参考视频" },
                reference(shortVideo),
                { type: "text", text: "替换成" },
                reference(longImage),
                { type: "text", text: "，场景为 nvdia 大楼" },
              ],
            ),
            t,
            toggle,
          ),
          bubble(
            "long-en",
            sentMessage(
              "long-en",
              [longEnglish],
              [
                { type: "text", text: "Replace " },
                reference(longEnglish),
                { type: "text", text: " in this shot." },
              ],
            ),
            t,
            toggle,
          ),
          bubble(
            "short-only",
            sentMessage(
              "short-only",
              [shortVideo],
              [
                { type: "text", text: "只用" },
                reference(shortVideo),
                { type: "text", text: "即可" },
              ],
            ),
            t,
            toggle,
          ),
          bubble(
            "icon-only",
            sentMessage(
              "icon-only",
              [iconOnly],
              [
                { type: "text", text: "图标" },
                reference(iconOnly),
                { type: "text", text: "引用" },
              ],
            ),
            t,
            toggle,
          ),
          createElement(
            "div",
            {
              className: "cw-chat-reference-editor",
              "data-composer": "true",
              contentEditable: true,
              suppressContentEditableWarning: true,
            },
            "草稿",
            composerChip(LONG_ZH),
            "继续",
          ),
        ),
      );
    },
    unmount() {
      root.unmount();
    },
  };
}
