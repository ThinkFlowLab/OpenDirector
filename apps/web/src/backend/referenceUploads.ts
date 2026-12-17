import {
  fingerprintMatches,
  type ReferenceAsset,
} from "../features/assistant/chatReferenceContent.ts";
import {
  classifyImportFile,
  readEditorResource,
} from "../features/media-tools/editorMedia.ts";
import { assertReferenceSize, assertUpload } from "../features/library/uploadPolicy.ts";
import { assertChatDocx, isDocxName } from "../features/library/chatDocx.ts";
import { creationClient } from "./creationClient.ts";
import { tNow } from "../i18n/messages.ts";
import { fingerprint } from "./generation.ts";
import { loadReferenceCatalog } from "./referenceCatalog.ts";

export type ChooseReferenceSource = (
  matches: ReferenceAsset[],
  signal: AbortSignal,
) => Promise<ReferenceAsset>;
export interface ReferenceUploadOptions {
  allowDocx?: boolean;
}
export async function uploadReferenceFile(
  projectId: string,
  file: File,
  signal: AbortSignal,
  choose: ChooseReferenceSource,
  options: ReferenceUploadOptions = {},
): Promise<ReferenceAsset> {
  const detected = classifyImportFile(file);
  const docx = Boolean(options.allowDocx && isDocxName(file.name));
  const kind = docx ? "file" : detected.kind;
  if (docx) {
    await assertChatDocx(file, signal);
  } else {
    assertUpload(kind, "reference");
    assertReferenceSize(kind, file.size);
    if (kind === "text" && !(await readEditorResource(file, signal)).text?.trim())
      throw new Error(tNow("errors.backend.blankReference"));
  }
  signal.throwIfAborted();
  const digest = await fingerprint(file);
  const matches = (await loadReferenceCatalog(projectId, signal)).filter(
    (asset) =>
      asset.available &&
      asset.kind === kind &&
      fingerprintMatches(asset, digest),
  );
  if (matches.length) {
    const selected =
      matches.length === 1 ? matches[0]! : await choose(matches, signal);
    signal.throwIfAborted();
    const latest = (await loadReferenceCatalog(projectId, signal)).find(
      (asset) =>
        asset.id === selected.id &&
        asset.nodeId === selected.nodeId &&
        asset.sourceRole === selected.sourceRole &&
        asset.available &&
        fingerprintMatches(asset, digest),
    );
    const blob = await creationClient(projectId).blob(selected.id);
    if (!latest || !fingerprintMatches(latest, await fingerprint(blob)))
      throw new Error(tNow("errors.backend.sourceChanged"));
    return latest;
  }
  {
    const client = creationClient(projectId);
    const ref = await client.importBlob(
      file,
      file.name.replace(/\.markdown$/i, ".md"),
      kind as "image" | "video" | "audio" | "text" | "file",
    );
    signal.throwIfAborted();
    const asset = client.snapshot.assets.find(
      (asset) => asset.id === ref.assetId,
    )!;
    return {
      id: asset.id,
      name: asset.name,
      kind: asset.kind,
      type: asset.metadata.mimeType,
      size: asset.metadata.size,
      fingerprint: asset.fingerprint,
      available: true,
    };
  }
}
