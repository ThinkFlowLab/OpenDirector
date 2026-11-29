import type { ReferenceAsset } from "../canvas/chatReferenceContent.ts";
import { request } from "./api.ts";
import { creationPath } from "./creationClient.ts";

export async function loadReferenceCatalog(
  projectId: string,
  signal?: AbortSignal,
): Promise<ReferenceAsset[]> {
  return request(`${creationPath(projectId)}/reference-catalog`, { signal });
}

/** The media these canvas nodes own, checked by the server against their
 * recorded fingerprints. Much cheaper than the whole catalog, and read in the
 * foreground because the user is waiting on the reference they just chose. */
export async function loadNodeReferences(
  projectId: string,
  nodeIds: readonly string[],
  signal?: AbortSignal,
): Promise<ReferenceAsset[]> {
  const query = nodeIds
    .map((id) => `nodeId=${encodeURIComponent(id)}`)
    .join("&");
  return request(`${creationPath(projectId)}/reference-catalog?${query}`, {
    signal,
  });
}
