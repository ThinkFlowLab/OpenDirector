import type { ChatSkill } from "../../backend/chat.ts";
import type { MessageKey } from "../../i18n/types.ts";

export const SKILL_SOURCE_LABELS: Record<NonNullable<ChatSkill["source"]>, MessageKey> = {
  builtin: "assistant.skills.source.builtin",
  user: "assistant.skills.source.user",
  workspace: "assistant.skills.source.workspace",
  project: "assistant.skills.source.project",
};
