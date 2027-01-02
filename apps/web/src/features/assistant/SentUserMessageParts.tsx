import type { ChatMessage } from "../../backend/chat";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import { maskSecrets } from "../canvas/secretText.ts";
import { ChatReferenceChip } from "./ChatReferenceChip.tsx";
import { referenceContent } from "./chatReferenceContent.ts";

export function SentUserMessageParts({
  message,
  masked,
  assetPreviews,
  t,
}: {
  message: ChatMessage;
  masked: boolean;
  assetPreviews: Record<string, string>;
  t: Translate;
}) {
  return referenceContent(
    message.text,
    (message.assets ?? []).map((asset) => asset.id),
    message.assets ?? [],
    message.content,
    t,
  ).map((part, index) =>
    part.type === "text" ? (
      masked ? maskSecrets(part.text) : part.text
    ) : part.type === "skill" ? (
      <span key={index} className="cw-chat-skill-token">/{part.name}</span>
    ) : (
      <ChatReferenceChip
        key={index}
        name={part.name}
        assetId={part.assetId}
        asset={message.assets?.find((asset) => asset.id === part.assetId)}
        previewSrc={assetPreviews[part.assetId]}
        t={t}
      />
    ),
  );
}
