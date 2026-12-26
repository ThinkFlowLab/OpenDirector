import assert from "node:assert/strict";
import test from "node:test";
import { SKILL_SOURCE_LABELS } from "../../../apps/web/src/features/assistant/skillSources.ts";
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
