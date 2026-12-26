import {
  chatDraftDirty,
  chatDraftPending,
  currentChat,
  settleChatDraft,
  waitChatDraft,
  writeChatDraftBackup,
} from "../../../backend/chatDrafts.ts";
import { getEditingState } from "../../../backend/editSession.ts";
import { writeCanvasDraft } from "../../../backend/workspaceDrafts.ts";
import { workspaceProjection } from "../../../backend/workspace.ts";
import { tNow, type MessageKey } from "../../../i18n/messages.ts";
import { sameCanvasContent } from "../history.ts";
import { getPendingRebase } from "./canvasConflictStore.ts";
import type { WorkspaceRuntime } from "./runtimeTypes.ts";

export type HandoffFailureReason = "busy" | "conflict" | "save_failed" | "lease_lost";
export type HandoffPreparation = { ok: true } | { ok: false; reason: HandoffFailureReason };

const KEPT_KEYS: Record<HandoffFailureReason, MessageKey> = {
  busy: "canvas.workspace.handoff.kept.busy",
  conflict: "canvas.workspace.handoff.kept.conflict",
  save_failed: "canvas.workspace.handoff.kept.saveFailed",
  lease_lost: "canvas.workspace.handoff.kept.leaseLost",
};

export function handoffKeptMessage(reason: string) {
  const key = KEPT_KEYS[reason as HandoffFailureReason] ?? "canvas.workspace.handoff.kept.rejected";
  return tNow(key);
}

function failureReason(error: unknown, fallback: HandoffFailureReason): HandoffFailureReason {
  const code = typeof error === "object" && error !== null && "code" in error ? String(error.code) : "";
  if (code === "revision_conflict") return "conflict";
  if (code === "session_expired") return "lease_lost";
  return fallback;
}

function workspaceBusy(rt: WorkspaceRuntime) {
  return !rt.ready || rt.switchPending.current || rt.switching || rt.projectRenaming ||
    rt.interacting || Boolean(rt.historyRef.current.transaction) ||
    Boolean(rt.pointerGesture.current?.active) || rt.editorSaving.current ||
    Boolean(rt.importAbort.current) || rt.subjectLibraryBusy || rt.historyReplaying;
}

export async function prepareWorkspaceHandoff(rt: WorkspaceRuntime): Promise<HandoffPreparation> {
  const projectId = rt.historyRef.current.present.id;
  if (workspaceBusy(rt)) return { ok: false, reason: "busy" };
  if (getEditingState(projectId)?.mode !== "edit") return { ok: false, reason: "lease_lost" };
  if (getPendingRebase()?.projectId === projectId) return { ok: false, reason: "conflict" };

  const projection = workspaceProjection(projectId);
  const canvasDirty = () => {
    const current = rt.historyRef.current.present;
    return !projection.baseline || !sameCanvasContent(current, projection.baseline) ||
      Boolean(rt.saveQueue.current?.busy || rt.saveQueue.current?.inFlight);
  };
  const notesDirty = () => chatDraftDirty(projectId) || chatDraftPending(projectId);
  if (!canvasDirty() && !notesDirty()) return { ok: true };

  writeCanvasDraft(projectId, rt.historyRef.current.present);
  const chat = currentChat(projectId);
  if (chat) writeChatDraftBackup(projectId, chat);

  const settleNotes = async (): Promise<HandoffPreparation> => {
    if (!notesDirty()) return { ok: true };
    try {
      await waitChatDraft(projectId);
      if (getEditingState(projectId)?.mode !== "edit") return { ok: false, reason: "lease_lost" };
      if (chatDraftDirty(projectId)) await settleChatDraft(projectId);
    } catch (error) {
      return {
        ok: false,
        reason: getEditingState(projectId)?.mode !== "edit"
          ? "lease_lost"
          : failureReason(error, "save_failed"),
      };
    }
    return getEditingState(projectId)?.mode === "edit"
      ? { ok: true }
      : { ok: false, reason: "lease_lost" };
  };
  const settleCanvas = async (): Promise<HandoffPreparation> => {
    for (let attempt = 0; attempt < 4; attempt++) {
      if (workspaceBusy(rt)) return { ok: false, reason: "busy" };
      if (getPendingRebase()?.projectId === projectId) return { ok: false, reason: "conflict" };
      if (getEditingState(projectId)?.mode !== "edit") return { ok: false, reason: "lease_lost" };
      const snapshot = rt.historyRef.current.present;
      writeCanvasDraft(projectId, snapshot);
      const saved = await rt.persist(snapshot, false, false);
      if (!saved) {
        if (getEditingState(projectId)?.mode !== "edit") return { ok: false, reason: "lease_lost" };
        if (getPendingRebase()?.projectId === projectId) return { ok: false, reason: "conflict" };
        if (rt.saveError.current === tNow("errors.backend.saveConflict"))
          return { ok: false, reason: "conflict" };
        return { ok: false, reason: "save_failed" };
      }
      if (rt.historyRef.current.present === snapshot && !rt.saveQueue.current?.busy) return { ok: true };
      if (attempt === 3) return { ok: false, reason: "busy" };
    }
    return { ok: false, reason: "busy" };
  };

  const firstNotes = await settleNotes();
  if (!firstNotes.ok) return firstNotes;
  const firstCanvas = await settleCanvas();
  if (!firstCanvas.ok) return firstCanvas;
  const lastNotes = await settleNotes();
  if (!lastNotes.ok) return lastNotes;
  if (workspaceBusy(rt)) return { ok: false, reason: "busy" };
  if (canvasDirty()) return settleCanvas();
  return { ok: true };
}
