import {
  canLeaveChatPreview, chatDraftConflict, chatDraftDirty, settleChatDraft, waitChatDraft,
} from "../../../backend/chatDrafts.ts";
import { getEditingState, isHandoffLocked } from "../../../backend/editSession.ts";
import { workspaceProjection } from "../../../backend/workspace.ts";
import { readCanvasDraft } from "../../../backend/workspaceDrafts.ts";
import { sameCanvasContent } from "../history.ts";
import { getPendingRebase } from "./canvasConflictStore.ts";
import { workspaceInputPending } from "./editHandoff.ts";
import type { WorkspaceRuntime } from "./runtimeTypes.ts";

export async function saveBeforeNavigation(rt: WorkspaceRuntime, samePage = false) {
  const current = () => rt.historyRef.current.present;
  const projectId = current().id;
  const mode = getEditingState(projectId)?.mode;
  const failed = () => new Error(rt.t("canvas.workspace.error.switchSaveFailed"));
  const assertReady = () => {
    if (workspaceInputPending(rt, "navigate") || isHandoffLocked(projectId)) {
      throw new Error(rt.t("canvas.workspace.error.switchPendingInput"));
    }
    if (current().id !== projectId || getEditingState(projectId)?.mode !== mode) throw failed();
    if (mode !== "preview" && getPendingRebase()?.projectId === projectId) throw failed();
  };
  assertReady();
  if (mode === "preview") {
    if (rt.saveQueue.current?.busy || !canLeaveChatPreview(projectId)) throw failed();
    const pending = getPendingRebase();
    const baseline = workspaceProjection(projectId).baseline;
    if (pending?.projectId === projectId) {
      const { stale, remote, merged, backupMatches } = pending.rebased;
      if (!samePage || !backupMatches?.() || !sameCanvasContent(current(), stale ? remote : merged)) throw failed();
    } else if (baseline && !sameCanvasContent(current(), baseline)) {
      const backup = readCanvasDraft(baseline, false);
      if (!backup || backup.stale || backup.conflicts.length || !sameCanvasContent(current(), backup.merged)) throw failed();
    }
    return;
  }

  for (;;) {
    const snapshot = current();
    rt.invalidateScheduledAutosave();
    if (!(await rt.persist(snapshot))) throw failed();
    await waitChatDraft(projectId);
    assertReady();
    if (chatDraftDirty(projectId) || chatDraftConflict(projectId)) await settleChatDraft(projectId);
    assertReady();
    if (chatDraftDirty(projectId) || chatDraftConflict(projectId)) throw failed();
    if (current() === snapshot) return;
  }
}
