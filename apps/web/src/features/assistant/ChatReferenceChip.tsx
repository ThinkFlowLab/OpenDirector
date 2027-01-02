import type { ChatAsset } from "../../backend/chat";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import { assetDisplayName } from "../library/assetNames.ts";
import { chatDocumentFormat } from "../library/chatDocuments.ts";

function kindOf(asset: ChatAsset) {
  return asset.type.startsWith("image/")
    ? "image"
    : asset.type.startsWith("video/")
      ? "video"
      : asset.type.startsWith("audio/")
        ? "audio"
        : chatDocumentFormat(asset.name)
          ? "file"
          : "text";
}

export function ChatReferenceChip({
  name,
  assetId,
  asset,
  previewSrc,
  t,
}: {
  name: string;
  assetId: string;
  asset?: ChatAsset;
  previewSrc?: string;
  t: Translate;
}) {
  const displayName = assetDisplayName(name);
  return (
    <span
      className="cw-chat-reference"
      data-preview-asset={assetId}
      aria-label={t("assistant.reference.chip", { name: displayName })}
      title={displayName || undefined}
    >
      {previewSrc ? (
        <img src={previewSrc} alt="" />
      ) : (
        <CanvasIcon
          name={kindOf(asset ?? ({ type: "text/plain" } as ChatAsset))}
          size={18}
        />
      )}
      {displayName ? (
        <span className="cw-chat-reference-label">{displayName}</span>
      ) : null}
    </span>
  );
}
