import type { ProjectSnapshot } from "../../../contracts/generated.ts";
import type { Translate } from "../../../i18n/I18nProvider.tsx";
import { captureEditorSource, type ResultSource } from "../linkedResults.ts";
import type { CanvasDocument, CanvasNodeData } from "../../providers/model.ts";

interface ValueRef<T> {
  current: T;
}

interface EditorCommitClient {
  readonly id: string;
  snapshot: ProjectSnapshot;
  install: (snapshot: ProjectSnapshot) => void;
}

interface EditorCommitSession {
  readonly itemId: string;
  projection: { client: EditorCommitClient };
  apply: (data: Partial<CanvasNodeData>) => Promise<unknown>;
}

interface ReadbackProjection {
  baseline: CanvasDocument | null;
  basis: ProjectSnapshot;
}

export interface WorkspaceEditorCommitHost {
  editorSession: ValueRef<EditorCommitSession | null>;
  editorSaving: ValueRef<boolean>;
  backgroundMotionCommitRef: ValueRef<boolean>;
  motionWriteQueueRef: ValueRef<Promise<unknown>>;
  historyRef: ValueRef<{ present: CanvasDocument }>;
  saveQueue: ValueRef<{ wait: () => Promise<unknown> } | null>;
  editorOrigin: ValueRef<ResultSource | null>;
  invalidateScheduledAutosave: () => void;
  persist: (document: CanvasDocument) => Promise<boolean>;
  workspaceProjection: (projectId: string) => ReadbackProjection & {
    read: (snapshot: ProjectSnapshot) => Promise<CanvasDocument>;
  };
  publishPresent: (document: CanvasDocument) => void;
  notify: (message: string) => void;
  t: Translate;
}

/** Install authoritative content with the current client view, before publishing
 * its matching history. A live basis is read at the original assignment point. */
export function installWorkspaceEditorReadback(
  projection: ReadbackProjection,
  next: CanvasDocument,
  current: Pick<CanvasDocument, "viewport" | "settings">,
  readBasis: () => ProjectSnapshot,
  publishPresent: (document: CanvasDocument) => void,
): CanvasDocument {
  const merged = {
    ...next,
    viewport: current.viewport,
    settings: current.settings,
  };
  projection.baseline = merged;
  projection.basis = readBasis();
  publishPresent(merged);
  return merged;
}

/** Commit the open editor through the workspace's existing save barrier.
 * Coordination handles stay live across waits; the selected session stays fixed. */
export async function commitWorkspaceEditorData(
  host: WorkspaceEditorCommitHost,
  data: Partial<CanvasNodeData>,
): Promise<true> {
  const {
    editorSession, editorSaving, backgroundMotionCommitRef, motionWriteQueueRef,
    historyRef, saveQueue, editorOrigin, invalidateScheduledAutosave, persist,
    workspaceProjection, publishPresent, notify, t,
  } = host;
  if (editorSaving.current && backgroundMotionCommitRef.current) {
    await motionWriteQueueRef.current.catch(() => undefined);
  }
  const session = editorSession.current;
  if (!session || editorSaving.current)
    throw new Error(t("canvas.workspace.error.editorUnavailable"));
  const projectId = session.projection.client.id;
  if (historyRef.current.present.id !== projectId)
    throw new Error(t("canvas.workspace.error.editNotCommitted"));
  invalidateScheduledAutosave();
  editorSaving.current = true;
  try {
    await saveQueue.current!.wait();
    if (historyRef.current.present.id !== projectId)
      throw new Error(t("canvas.workspace.error.editNotCommitted"));
    if (!(await persist(historyRef.current.present)))
      throw new Error(t("canvas.workspace.error.editorDraftSaveFailed"));
    await session.apply(data);
    const client = session.projection.client,
      projection = workspaceProjection(projectId);
    const snapshot = client.snapshot;
    let next: CanvasDocument;
    try {
      next = await projection.read(snapshot);
    } catch {
      throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
    }
    if (historyRef.current.present.id === projectId) {
      const current = historyRef.current.present;
      const merged = installWorkspaceEditorReadback(
        projection, next, current, () => snapshot, publishPresent,
      );
      const node = merged.nodes.find((item) => item.id === session.itemId)
        ?? merged.hiddenNodes?.find((item) => item.id === session.itemId);
      if (node) editorOrigin.current = captureEditorSource(projectId, node);
    }
    notify(t("canvas.workspace.toast.editorSaved"));
    return true;
  } finally {
    editorSaving.current = false;
    session.projection.client.install(session.projection.client.snapshot);
  }
}
