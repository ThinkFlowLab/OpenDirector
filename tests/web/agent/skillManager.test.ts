import assert from "node:assert/strict";
import test from "node:test";
import {
  fetchSkillPage,
  latestSkillVersion,
  previewUpdateTarget,
  skillErrorText,
  skillListPath,
  skillVersionOptions,
  type SkillDetail,
  type SkillSummary,
} from "../../../apps/web/src/features/library/skillClient.ts";
import {
  localizedSkillText,
  skillLayerLabel,
  skillSourceLabel,
  skillSurfaceLabel,
  skillTrustLabel,
} from "../../../apps/web/src/features/library/skillLabels.ts";
import type { Translate } from "../../../apps/web/src/i18n/I18nProvider.tsx";
import { translate } from "../../../apps/web/src/i18n/messages.ts";

function row(overrides: Partial<SkillSummary>): SkillSummary {
  return {
    id: "skill-id",
    source: "user",
    layer: "user",
    state: "active",
    name: "example",
    description: "Example skill",
    version: 1,
    documentFingerprint: "fingerprint",
    readOnly: false,
    effective: true,
    shadowedSources: [],
    shadowedLayers: [],
    contract: null,
    contractDigest: null,
    scripts: [],
    scriptTrust: "untrusted",
    ...overrides,
  };
}

const zh: Translate = (input) =>
  typeof input === "string" ? translate("zh-CN", input) : translate("zh-CN", input.key, input.params);
const en: Translate = (input) =>
  typeof input === "string" ? translate("en-US", input) : translate("en-US", input.key, input.params);

test("skill manager maps source and layer filters in list requests", () => {
  assert.equal(skillListPath(), "/library/skills");
  assert.equal(skillListPath({ source: "all" }), "/library/skills");
  assert.equal(skillListPath({ source: "builtin" }), "/library/skills?source=builtin");
  assert.equal(skillListPath({ source: "user" }), "/library/skills?source=user");
  assert.equal(
    skillListPath({ source: "project", projectId: "project-1" }),
    "/library/skills?source=project&layer=project&projectId=project-1",
  );
  assert.equal(
    skillListPath({ source: "workspace", projectId: "project-1" }),
    "/library/skills?layer=workspace&projectId=project-1",
  );
  assert.equal(
    skillListPath({ source: "user", search: "demo", limit: 50, cursor: "next" }),
    "/library/skills?source=user&search=demo&limit=50&cursor=next",
  );
});

test("skill page retry clears a stale cursor and signals the caller", async () => {
  const calls: unknown[] = [];
  let notices = 0;
  const stale = Object.assign(new Error("stale cursor"), { code: "skill_cursor_stale" });
  const result = await fetchSkillPage(
    { source: "workspace", projectId: "project-1", limit: 50, cursor: "old" },
    () => {
      notices += 1;
    },
    async (query) => {
      calls.push({ ...query });
      if (calls.length === 1) throw stale;
      return { items: [], nextCursor: null } as never;
    },
  );
  assert.equal(notices, 1);
  assert.equal(result.retried, true);
  assert.deepEqual(calls, [
    { source: "workspace", projectId: "project-1", limit: 50, cursor: "old" },
    { source: "workspace", projectId: "project-1", limit: 50, cursor: null },
  ]);
  await assert.rejects(
    () =>
      fetchSkillPage(
        { cursor: "old" },
        () => {},
        async () => {
          throw stale;
        },
      ),
    stale,
  );
});

test("fresh preview chooses an existing user skill as the update target", () => {
  const user = row({ id: "user-id", version: 2, source: "user", layer: "user" });
  const builtin = row({ id: "builtin-id", source: "builtin", layer: "builtin", readOnly: true });
  assert.deepEqual(
    previewUpdateTarget({ matches: [builtin, user] } as never),
    { id: "user-id", version: 2 },
  );
  assert.deepEqual(
    previewUpdateTarget({
      matches: [builtin, user],
      target: { ...user, id: "explicit-target", version: 3 },
    } as never),
    { id: "explicit-target", version: 3 },
  );
  assert.equal(previewUpdateTarget({ matches: [builtin] } as never), null);
});

test("skill manager maps localized source, trust, surface and error copy", () => {
  assert.equal(skillSourceLabel("builtin", zh), "内置");
  assert.equal(skillSourceLabel("project", en), "Project");
  assert.equal(skillLayerLabel("workspace", zh), "工作区");
  assert.equal(skillTrustLabel("untrusted", en), "Scripts unconfirmed");
  assert.equal(skillTrustLabel("builtin", zh), "内置脚本");
  assert.equal(skillSurfaceLabel("dependency", en), "Dependency");
  assert.equal(skillErrorText(Object.assign(new Error("raw"), { code: "skill_version_conflict" }), zh), "技能版本已变化，已刷新，请确认后重试。");
  assert.equal(skillErrorText(Object.assign(new Error("raw"), { code: "skill_script_untrusted" }), en), "Scripts are not confirmed; this skill cannot run.");
  assert.equal(skillErrorText(new Error("raw failure"), zh), "raw failure");
});

test("skill version options include the active version once in descending order", () => {
  const detail = {
    versions: [1, 2, 3],
    version: 2,
  } as unknown as SkillDetail;
  assert.deepEqual(skillVersionOptions(detail), [3, 2, 1]);
  assert.equal(latestSkillVersion(detail), 3);
  const unlisted = { versions: [1], version: 2 } as unknown as SkillDetail;
  assert.deepEqual(skillVersionOptions(unlisted), [2, 1]);
  assert.equal(latestSkillVersion(unlisted), 2);
});

test("skill manager selects localized contract text with fallbacks", () => {
  const contract = {
    displayName: { "zh-CN": "示例技能", "en-US": "Example Skill" },
    description: { "zh-CN": "中文说明", "en-US": "English description" },
  } as unknown as import("../../../apps/web/src/contracts/generated.ts").SkillContract;
  assert.equal(localizedSkillText(contract, "displayName", "zh-CN", "example"), "示例技能");
  assert.equal(localizedSkillText(contract, "description", "en-US", "raw"), "English description");
  assert.equal(localizedSkillText(contract, "displayName", "fr-FR", "example"), "Example Skill");
  assert.equal(localizedSkillText(null, "description", "zh-CN", "legacy"), "legacy");
});
