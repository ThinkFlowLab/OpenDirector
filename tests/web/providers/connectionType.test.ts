import assert from "node:assert/strict";
import test from "node:test";
import {
  CONNECTION_TYPE_OPTIONS,
  initialConnectionType,
  presetConnectionType,
  savedConnectionType,
} from "../../../apps/web/src/features/providers/connectionType.ts";
import {
  PROVIDER_PRESETS,
  providerOptions,
} from "../../../apps/web/src/features/providers/providerPresets.ts";
import { translate } from "../../../apps/web/src/i18n/messages.ts";

test("a new connection starts with the connection type of the chosen preset", () => {
  assert.equal(presetConnectionType("custom"), "api");
  assert.equal(presetConnectionType("minimax-agent"), "api");
  assert.equal(presetConnectionType("vllm-omni-video"), "self_hosted");
  for (const preset of PROVIDER_PRESETS)
    assert.equal(presetConnectionType(preset.id), preset.connectionType);
  // An unknown or missing preset is not evidence of a self-hosted deployment.
  assert.equal(presetConnectionType("no-such-preset"), "api");
  assert.equal(presetConnectionType(undefined), "api");
  // Every preset offered for chat is a provider API, so a new chat connection
  // is never self-hosted unless the user selects that type.
  for (const option of providerOptions("agent"))
    assert.equal(presetConnectionType(option.id), "api");
});

test("a draft opens on the stored connection type of a saved connection", () => {
  assert.equal(initialConnectionType({ connectionType: "self_hosted" }, "custom"), "self_hosted");
  assert.equal(initialConnectionType({ connectionType: "api" }, "vllm-omni-video"), "api");
  assert.equal(initialConnectionType(undefined, "custom"), "api");
  assert.equal(initialConnectionType(undefined, "vllm-omni-video"), "self_hosted");
});

test("saving writes the connection type the user selected", () => {
  assert.equal(savedConnectionType({ connectionType: "self_hosted" }), "self_hosted");
  assert.equal(savedConnectionType({ connectionType: "api" }), "api");
  // A value the backend does not accept is never stored as self-hosted.
  assert.equal(savedConnectionType({ connectionType: "" }), "api");
  assert.equal(savedConnectionType({}), "api");
});

test("both connection types are offered with a label in each display language", () => {
  assert.deepEqual(CONNECTION_TYPE_OPTIONS.map((option) => option.value), ["api", "self_hosted"]);
  const labels = new Map(CONNECTION_TYPE_OPTIONS.map((option) => [option.value, option.labelKey]));
  assert.equal(labels.get("api"), "models.service.providerApi");
  assert.equal(labels.get("self_hosted"), "models.service.selfHosted");
  for (const locale of ["zh-CN", "en-US"] as const) {
    const title = translate(locale, "models.service.connectionType");
    const provider = translate(locale, "models.service.providerApi");
    const selfHosted = translate(locale, "models.service.selfHosted");
    for (const label of [title, provider, selfHosted])
      assert.ok(label && !label.startsWith("models.service."), `${locale}: ${label}`);
    assert.notEqual(provider, selfHosted);
    assert.match(selfHosted, locale === "zh-CN" ? /自部署/ : /Self-hosted/);
    assert.match(provider, locale === "zh-CN" ? /服务商/ : /Provider API/);
  }
});
