import type { ChatSkill } from "../../backend/chat.ts";
import type { MessageKey } from "../../i18n/types.ts";

export const SKILL_SOURCE_LABELS: Record<NonNullable<ChatSkill["source"]>, MessageKey> = {
  builtin: "assistant.skills.source.builtin",
  user: "assistant.skills.source.user",
  workspace: "assistant.skills.source.workspace",
  project: "assistant.skills.source.project",
};

export function skillDisplayName(skill: Pick<ChatSkill, "name" | "displayName">): string {
  const displayName = skill.displayName?.trim();
  return displayName || skill.name;
}

export function skillMatches(skill: ChatSkill, query: string): boolean {
  return `${skill.name} ${skillDisplayName(skill)} ${skill.description}`
    .toLowerCase()
    .includes(query.toLowerCase());
}
