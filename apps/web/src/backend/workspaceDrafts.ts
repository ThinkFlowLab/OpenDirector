import { clientPartitionId } from "./api.ts";
import type { CanvasDocument } from "../features/providers/model.ts";

const CANVAS_DRAFT_VERSION = 1;

function draftStorage(): Storage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function canvasDraftKey(projectId: string) {
  return `opendirector.canvasDraft.v${CANVAS_DRAFT_VERSION}:${clientPartitionId}:${projectId}`;
}

export function writeCanvasDraft(projectId: string, document: CanvasDocument): boolean {
  const storage = draftStorage();
  if (!storage || document.id !== projectId) return false;
  try {
    storage.setItem(canvasDraftKey(projectId), JSON.stringify({
      version: CANVAS_DRAFT_VERSION,
      projectId,
      clientId: clientPartitionId,
      savedAt: Date.now(),
      document,
    }));
    return true;
  } catch {
    return false;
  }
}

export function readCanvasDraft(projectId: string): CanvasDocument | undefined {
  const storage = draftStorage();
  if (!storage) return undefined;
  try {
    const raw = storage.getItem(canvasDraftKey(projectId));
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as {
      version?: unknown;
      projectId?: unknown;
      clientId?: unknown;
      document?: unknown;
    };
    if (parsed.version !== CANVAS_DRAFT_VERSION || parsed.projectId !== projectId ||
        parsed.clientId !== clientPartitionId ||
        typeof parsed.document !== "object" || parsed.document === null)
      return undefined;
    const document = parsed.document as Partial<CanvasDocument>;
    if (document.id !== projectId || !Array.isArray(document.nodes) ||
        !Array.isArray(document.edges))
      return undefined;
    return document as CanvasDocument;
  } catch {
    return undefined;
  }
}

export function clearCanvasDraft(projectId: string) {
  try {
    draftStorage()?.removeItem(canvasDraftKey(projectId));
  } catch {
  }
}
