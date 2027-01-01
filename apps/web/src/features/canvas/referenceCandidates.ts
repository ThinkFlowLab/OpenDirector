import { pinnedAssetKey } from "../library/pinnedReferenceAssets.ts";
import { referenceByteLimit } from "../../contracts/ruleFacts.generated.ts";
import { createNode, type CanvasNode } from "../providers/model.ts";
import { nodeMentionOptions, type MentionOption } from "./referenceMentions.ts";
import { assetKind, type ReferenceAsset } from "../assistant/chatReferenceContent.ts";
import { assetDisplayName } from "../library/assetNames.ts";
import { tNow } from "../../i18n/messages.ts";

export function pinnedEditorSource(
  asset: ReferenceAsset,
  data: { src?: string; text?: string } = { src: "inventory", text: "inventory" },
) {
  const source = createNode(assetKind(asset) as CanvasNode["type"], undefined, {
    ...data,
    title: asset.name,
    byteSize: asset.size,
    media: {
      width: asset.width ?? undefined,
      height: asset.height ?? undefined,
      durationSeconds: asset.durationSeconds ?? undefined,
    },
    mediaRole: "asset",
  });
  source.id = pinnedAssetKey(asset.id);
  return source;
}

export function assetOptionId(
  asset: Pick<ReferenceAsset, "id" | "nodeId" | "sourceRole">,
) {
  return `asset:${asset.id}${asset.nodeId ? `@${asset.nodeId}:${asset.sourceRole ?? ""}` : ""}`;
}

/** One inventory entry per logical source; identical independent sources stay distinct. */
export function referenceCandidates(
  nodes: readonly CanvasNode[],
  assets: readonly ReferenceAsset[],
  issue: (node: CanvasNode) => string | null = () => null,
  connected?: ReadonlySet<string>,
): MentionOption[] {
  const options = nodeMentionOptions(
    nodes,
    issue,
    tNow("errors.refs.canvasMaterial"),
  ).map((option) => ({
    ...option,
    id: `node:${option.id}`,
    ...(connected?.has(option.id) ? { connected: true } : {}),
  }));
  if (connected?.size)
    options.sort((a, b) => Number(!!b.connected) - Number(!!a.connected));
  for (const asset of assets) {
    if (asset.available === false) continue;
    if (!["image", "video", "audio", "text"].includes(asset.kind ?? ""))
      continue;
    const owner = nodes.find(
      (node) => node.id === asset.nodeId || node.id === asset.logicalNodeId,
    );
    if (owner) continue;
    options.push({
      id: assetOptionId(asset),
      kind: asset.kind as MentionOption["kind"],
      title: assetDisplayName(asset.nodeTitle || asset.name),
      detail: tNow("errors.refs.projectMaterial"),
      disabledReason:
        asset.size > referenceByteLimit({ kind: asset.kind ?? "" })
          ? tNow("errors.refs.tooLarge")
          : null,
    });
  }
  return options;
}
