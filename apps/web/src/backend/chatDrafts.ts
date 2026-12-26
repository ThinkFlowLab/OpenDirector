import { clientPartitionId } from "./api.ts";
import { saveChatDraft, type ChatDraft, type Conversation } from "./chat.ts";

// Only unsaved UI drafts live here; the backend owns persisted conversation state.
const latest = new Map<string, { value: Conversation; submitted: boolean }>();
const pending = new Map<string, Promise<void>>();
const savedSignatures = new Map<string, string>();
const BACKUP_VERSION = 1;

/**
 * The draft endpoint validates strictly and rejects unknown members, so send
 * the fields it owns instead of forwarding whatever the view happens to hold.
 * `activeTurnId` in particular is only present on a conversation read while a
 * reply is running; echoing it back made every autosave fail with a 422.
 */
export function draftOf(value: Conversation): ChatDraft {
  return {
    conversationId: value.conversationId,
    clientId: clientPartitionId,
    draft: value.draft,
    draftContent: value.draftContent,
    assets: value.assets,
    thinking: value.thinking,
    builtinModelThinking: value.builtinModelThinking,
    modelSelections: value.modelSelections,
    ...(value.automaticImageSelection === undefined ? {} : { automaticImageSelection: value.automaticImageSelection }),
    runtime: value.runtime,
    runtimeModel: value.runtimeModel,
    harnessModels: value.harnessModels,
    skills: value.skills,
  };
}

function backupStorage(): Storage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function backupKey(projectId: string, conversationId: string) {
  return `opendirector.chatDraft.v${BACKUP_VERSION}:${clientPartitionId}:${projectId}:${conversationId}`;
}

export function writeChatDraftBackup(projectId: string, value: Conversation | undefined): boolean {
  const conversationId = value?.conversationId;
  if (!value || !conversationId) return false;
  const storage = backupStorage();
  if (!storage) return false;
  try {
    storage.setItem(backupKey(projectId, conversationId), JSON.stringify({
      version: BACKUP_VERSION,
      projectId,
      conversationId,
      clientId: clientPartitionId,
      savedAt: Date.now(),
      draft: draftOf(value),
    }));
    return true;
  } catch {
    return false;
  }
}

export function readChatDraftBackup(projectId: string, conversationId: string | undefined): ChatDraft | undefined {
  if (!conversationId) return undefined;
  const storage = backupStorage();
  if (!storage) return undefined;
  try {
    const raw = storage.getItem(backupKey(projectId, conversationId));
    if (!raw) return undefined;
    const parsed = JSON.parse(raw) as {
      version?: unknown;
      projectId?: unknown;
      conversationId?: unknown;
      clientId?: unknown;
      draft?: unknown;
    };
    if (parsed.version !== BACKUP_VERSION || parsed.projectId !== projectId ||
        parsed.conversationId !== conversationId || parsed.clientId !== clientPartitionId ||
        typeof parsed.draft !== "object" || parsed.draft === null)
      return undefined;
    return parsed.draft as ChatDraft;
  } catch {
    return undefined;
  }
}

export function clearChatDraftBackup(projectId: string, conversationId: string | undefined) {
  if (!conversationId) return;
  try {
    backupStorage()?.removeItem(backupKey(projectId, conversationId));
  } catch {
  }
}

const BACKUP_FIELDS = [
  "draft", "draftContent", "assets", "thinking", "builtinModelThinking",
  "modelSelections", "automaticImageSelection", "runtime", "runtimeModel",
  "harnessModels", "skills",
] as const;

export function applyChatDraftBackup(projectId: string, saved: Conversation): Conversation {
  const draft = readChatDraftBackup(projectId, saved.conversationId);
  if (!draft) return saved;
  const restored = { ...saved };
  for (const key of BACKUP_FIELDS) {
    if (Object.hasOwn(draft, key)) {
      const value = draft[key];
      if (key === "automaticImageSelection") {
        if (typeof value === "boolean") restored.automaticImageSelection = value;
      } else if (value !== undefined) {
        (restored as unknown as Record<string, unknown>)[key] = value;
      }
    }
  }
  return restored;
}

const draftSignature = (value: Conversation | undefined) =>
  value ? JSON.stringify(draftOf(value)) : "";

export function primeChatDraft(projectId: string, value: Conversation) {
  savedSignatures.set(projectId, draftSignature(value));
  latest.set(projectId, { value, submitted: false });
}

export function rememberChat(projectId: string, value: Conversation) {
  if (latest.get(projectId)?.value === value) return;
  latest.set(projectId, { value, submitted: false });
  const signature = draftSignature(value);
  const saved = savedSignatures.get(projectId);
  if (saved !== undefined && signature === saved)
    clearChatDraftBackup(projectId, value.conversationId);
  else
    writeChatDraftBackup(projectId, value);
}

export function currentChat(projectId: string) {
  return latest.get(projectId)?.value;
}

export function chatDraftDirty(projectId: string) {
  const draft = latest.get(projectId);
  if (!draft || draft.submitted) return false;
  const saved = savedSignatures.get(projectId);
  return saved === undefined || draftSignature(draft.value) !== saved;
}

export function chatDraftPending(projectId: string) {
  return pending.has(projectId);
}

export function waitChatDraft(projectId: string) {
  return pending.get(projectId) ?? Promise.resolve();
}

export function markDraftSubmitted(projectId: string, value: Conversation) {
  const draft = latest.get(projectId);
  if (draft?.value === value) draft.submitted = true;
  const cleared = { ...value, draft: "", draftContent: null, assets: [], skills: [] };
  savedSignatures.set(projectId, draftSignature(cleared));
  clearChatDraftBackup(projectId, value.conversationId);
}

export async function settleChatDraft(projectId: string): Promise<void> {
  for (;;) {
    const before = draftSignature(latest.get(projectId)?.value);
    await flushChatDraft(projectId);
    if (draftSignature(latest.get(projectId)?.value) === before) return;
  }
}

export function flushChatDraft(projectId: string, { forSend = false } = {}): Promise<void> {
  const draft = latest.get(projectId);
  if (!draft) return pending.get(projectId) ?? Promise.resolve();
  const next = (pending.get(projectId) ?? Promise.resolve())
    .catch(() => {})
    .then(async () => {
      if (draft.submitted && !forSend) return;
      const payload = draftOf(draft.value);
      writeChatDraftBackup(projectId, draft.value);
      await saveChatDraft(projectId, payload);
      const signature = draftSignature(draft.value);
      savedSignatures.set(projectId, signature);
      const current = latest.get(projectId);
      if (current && draftSignature(current.value) === signature)
        clearChatDraftBackup(projectId, current.value.conversationId);
      if (forSend) draft.submitted = true;
    });
  pending.set(projectId, next);
  void next
    .finally(() => {
      if (pending.get(projectId) === next) pending.delete(projectId);
    })
    .catch(() => {});
  return next;
}
