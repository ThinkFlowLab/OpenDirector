import assert from "node:assert/strict";
import test from "node:test";
import { SKILL_SOURCE_LABELS, skillDisplayName, skillMatches } from "../../../apps/web/src/features/assistant/skillSources.ts";
import { translate } from "../../../apps/web/src/i18n/messages.ts";

test("skill source labels map every layer to localized copy", () => {
  assert.deepEqual(SKILL_SOURCE_LABELS, {
    builtin: "assistant.skills.source.builtin",
    user: "assistant.skills.source.user",
    workspace: "assistant.skills.source.workspace",
    project: "assistant.skills.source.project",
  });
  const expected: Record<string, [string, string]> = {
    builtin: ["内置", "Built-in"],
    user: ["用户库", "User library"],
    workspace: ["工作区", "Workspace"],
    project: ["项目", "Project"],
  };
  for (const [source, key] of Object.entries(SKILL_SOURCE_LABELS)) {
    assert.equal(translate("zh-CN", key), expected[source][0]);
    assert.equal(translate("en-US", key), expected[source][1]);
  }
});

test("skill picker uses localized display names and searches all fields", () => {
  const skill = {
    name: "screenplay",
    displayName: "剧本与文字分镜",
    description: "从 DOCX 剧本预览带出处的文字分镜。",
    source: "builtin" as const,
  };
  assert.equal(skillDisplayName(skill), "剧本与文字分镜");
  const legacy = { name: "legacy", description: "Legacy" };
  assert.equal(skillDisplayName(legacy), "legacy");
  const blank = { name: "legacy", displayName: "   ", description: "Legacy" };
  assert.equal(skillDisplayName(blank), "legacy");
  assert.equal(skillMatches(skill, "screenplay"), true);
  assert.equal(skillMatches(skill, "文字分镜"), true);
  assert.equal(skillMatches(skill, "DOCX"), true);
  assert.equal(skillMatches(skill, "missing"), false);
});
