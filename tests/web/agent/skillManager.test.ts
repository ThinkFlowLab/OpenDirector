import assert from "node:assert/strict";
import test from "node:test";
import {
  filterSkills,
  skillErrorText,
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

test("skill manager filters rows by source", () => {
  const rows = [
    row({ id: "builtin", source: "builtin", layer: "builtin", readOnly: true }),
    row({ id: "user", source: "user", layer: "user" }),
    row({ id: "workspace", source: "project", layer: "workspace" }),
    row({ id: "project", source: "project", layer: "project" }),
  ];
  assert.equal(filterSkills(rows, "all").length, 4);
  assert.deepEqual(filterSkills(rows, "builtin").map((item) => item.id), ["builtin"]);
  assert.deepEqual(filterSkills(rows, "user").map((item) => item.id), ["user"]);
  assert.deepEqual(filterSkills(rows, "workspace").map((item) => item.id), ["workspace"]);
  assert.deepEqual(filterSkills(rows, "project").map((item) => item.id), ["workspace", "project"]);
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
  const unlisted = { versions: [1], version: 2 } as unknown as SkillDetail;
  assert.deepEqual(skillVersionOptions(unlisted), [2, 1]);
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
