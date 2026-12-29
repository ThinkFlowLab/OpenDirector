import assert from "node:assert/strict";
import { registerDramaHooks } from "./dramaDom.ts";
import test from "node:test";

const hooks = registerDramaHooks();
const { sanitizeRestoredDramaStyleModelIds } = await import("../../../apps/web/src/features/drama/dramaStreamTelemetry.ts");
const { resolveDefaultModelConfigId } = await import("../../../apps/web/src/features/providers/modelResolution.ts");
hooks.deregister();

test("model selection respects availability and preserves deliberate user choices", () => {
  const baseImageRules = {
    profile: "openai-images",
    allowedKinds: ["text", "image"],
    maxImages: 4,
    maxVideos: 0,
    maxAudios: 0,
    videoModes: [],
  };
  const makeAvailability = (
    configId: string,
    modelId: string,
    status: "available" | "unknown" | "unavailable",
    reasonCode: string,
  ) => ({
    configId,
    modelId,
    identity: `id:${configId}`,
    autoCheck: false,
    status,
    reasonCode,
    checkedAt: Date.now(),
    expiresAt: Date.now() + 600_000,
    revision: `rev:${configId}:${status}`,
    operations: [],
  });

  const cloudId = "11111111-1111-4111-8111-111111111111";
  const localId = "22222222-2222-4222-8222-222222222222";
  const makeCloud = (status: "available" | "unknown" | "unavailable", reasonCode: string) => ({
    id: cloudId,
    kind: "image" as const,
    url: "https://api.example.com/v1",
    modelId: "cloud-image-alpha",
    connectionType: "api" as const,
    protocol: "openrouter" as const,
    authMode: "bearer" as const,
    proxyMode: "system" as const,
    storageReady: true,
    inputRules: baseImageRules,
    availability: makeAvailability(cloudId, "cloud-image-alpha", status, reasonCode),
  });
  const makeLocal = (status: "available" | "unknown" | "unavailable", reasonCode: string) => ({
    id: localId,
    kind: "image" as const,
    url: "http://127.0.0.1:18099/v1",
    modelId: "local-image-beta",
    connectionType: "self_hosted" as const,
    protocol: "openai" as const,
    authMode: "none" as const,
    proxyMode: "direct" as const,
    storageReady: true,
    inputRules: baseImageRules,
    availability: makeAvailability(localId, "local-image-beta", status, reasonCode),
  });

  assert.equal(
    resolveDefaultModelConfigId("image", [
      makeCloud("unavailable", "quota_exceeded"),
      makeLocal("unknown", "not_checked"),
    ] as never),
    localId,
  );

  assert.equal(
    resolveDefaultModelConfigId("image", [
      makeLocal("unavailable", "connection_failed"),
      makeCloud("available", "supported"),
    ] as never),
    cloudId,
  );

  const bothAvailableLocalFirst = [
    makeLocal("available", "supported"),
    makeCloud("available", "supported"),
  ] as never;
  assert.equal(
    resolveDefaultModelConfigId("image", bothAvailableLocalFirst, {
      explicitId: cloudId,
    }),
    cloudId,
  );
  assert.equal(
    resolveDefaultModelConfigId("image", bothAvailableLocalFirst, {
      projectNodes: [
        {
          type: "image",
          data: { settings: { modelConfigId: cloudId } },
        },
      ],
    }),
    cloudId,
  );
  assert.equal(
    resolveDefaultModelConfigId("image", [
      makeCloud("available", "supported"),
      makeLocal("available", "supported"),
    ] as never),
    cloudId,
  );
  assert.equal(resolveDefaultModelConfigId("image", bothAvailableLocalFirst), localId);

  const modelsAfter402 = [
    makeCloud("unavailable", "quota_exceeded"),
    makeLocal("available", "supported"),
  ] as never;
  const baseInitialStyle = {
    aspectRatio: "9:16" as const,
    stylePreset: "none" as const,
    stylePrompt: "",
    imageModelConfigId: localId,
    videoModelConfigId: null,
    speechModelConfigId: null,
  };
  const restoredStyle = {
    cachedStyle: { ...baseInitialStyle, imageModelConfigId: cloudId },
    initialStyle: baseInitialStyle,
    hasCachedScenes: true,
    serviceModels: modelsAfter402,
  };
  const healedStaleDraft = sanitizeRestoredDramaStyleModelIds({
    ...restoredStyle,
    userChangedModelFields: {},
  });
  assert.equal(healedStaleDraft.style?.imageModelConfigId, localId);
  assert.deepEqual(healedStaleDraft.restoredUserChangedFields, {});

  const preservedUserChoice = sanitizeRestoredDramaStyleModelIds({
    ...restoredStyle,
    userChangedModelFields: { imageModelConfigId: true },
  });
  assert.equal(preservedUserChoice.style?.imageModelConfigId, cloudId);
  assert.deepEqual(preservedUserChoice.restoredUserChangedFields, {
    imageModelConfigId: true,
  });
});
