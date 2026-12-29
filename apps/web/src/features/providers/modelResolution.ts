import {
  backendModel,
  isGenerationModel,
  modelLabel,
  serviceGenerationSettings,
  type ModelConfig,
} from "../../backend/rules.ts";
import { generationDefaults } from "../canvas/generationCatalog.ts";
import type { GenerationSettings } from "./model.ts";

export type GenerationKind = "image" | "video" | "audio";

/** Per-kind model choices made in the assistant model picker. */
export type PreferredModels = Partial<Record<GenerationKind, string | null>>;

/**
 * How a node's stored model maps onto the configured service models.
 *
 * - `current`: the stored configuration still exists and matches the node kind.
 * - `default`: the node had no model, so it takes the project preference or the
 *   deterministic default.
 * - `orphaned`: the node names a configuration that no longer exists; switching
 *   silently would submit with a model the viewer never chose.
 * - `unconfigured`: no service model of this kind is configured at all.
 */
export type ModelResolution =
  | { status: "current"; model: string; modelConfigId: string }
  | { status: "default"; model: string; modelConfigId: string }
  | { status: "orphaned"; modelConfigId: string }
  | { status: "unconfigured" };

const UNAVAILABLE_AVAILABILITY_REASONS = new Set([
  "connection_failed",
  "authentication_failed",
  "quota_exceeded",
  "access_denied",
  "endpoint_not_found",
]);

/**
 * Provider-agnostic health tier:
 *   `0`: confirmed `available`
 *   `1`: `unknown` / unchecked
 *   `2`: confirmed `unavailable` (or probe/runtime transport/auth/quota failure)
 */
export function modelAvailabilityTier(
  model: Pick<ModelConfig, "availability">,
): 0 | 1 | 2 {
  const status = model.availability?.status;
  const reason = model.availability?.reasonCode ?? "";
  if (
    status === "unavailable" ||
    UNAVAILABLE_AVAILABILITY_REASONS.has(reason)
  ) {
    return 2;
  }
  if (status === "available") {
    return 0;
  }
  return 1;
}

export interface ProjectBoundNodeLike {
  readonly type?: string;
  readonly data?: {
    readonly settings?: {
      readonly modelConfigId?: string | null;
    };
  };
}

export function inferProjectBoundModelId(
  mode: GenerationKind,
  nodes: readonly ProjectBoundNodeLike[] | undefined,
  models: readonly ModelConfig[],
  filter?: (model: ModelConfig) => boolean,
): string | null {
  if (!nodes?.length) return null;
  const validById = new Map(
    models
      .filter(
        (m) =>
          m.kind === mode &&
          isGenerationModel(m) &&
          m.connectionType !== "harness" &&
          (!filter || filter(m)) &&
          modelAvailabilityTier(m) < 2,
      )
      .map((m) => [m.id, m]),
  );
  if (validById.size === 0) return null;
  for (let i = nodes.length - 1; i >= 0; i -= 1) {
    const node = nodes[i];
    if (!node || node.type !== mode) continue;
    const cid = node.data?.settings?.modelConfigId;
    if (cid && validById.has(cid)) {
      return cid;
    }
  }
  return null;
}

export interface ResolveDefaultModelOptions {
  readonly explicitId?: string | null;
  readonly projectNodes?: readonly ProjectBoundNodeLike[];
  readonly projectModelId?: string | null;
  readonly preferredModels?: PreferredModels;
  readonly filter?: (model: ModelConfig) => boolean;
}

export function resolveDefaultModelConfigId(
  mode: GenerationKind,
  models: readonly ModelConfig[],
  options: ResolveDefaultModelOptions = {},
): string | null {
  const eligible = models.filter(
    (m) =>
      m.kind === mode &&
      isGenerationModel(m) &&
      (!options.filter || options.filter(m)),
  );
  if (eligible.length === 0) return null;

  if (options.explicitId) {
    const explicit = eligible.find((m) => m.id === options.explicitId);
    if (explicit) return explicit.id;
  }

  const nonHarness = eligible.filter((m) => m.connectionType !== "harness");
  const bestTier =
    nonHarness.length > 0
      ? Math.min(...nonHarness.map((m) => modelAvailabilityTier(m)))
      : 2;

  const continuityId =
    options.projectModelId ??
    inferProjectBoundModelId(mode, options.projectNodes, eligible);
  if (continuityId) {
    const bound = eligible.find((m) => {
      if (m.id !== continuityId || m.connectionType === "harness") return false;
      const tier = modelAvailabilityTier(m);
      return tier < 2 && tier <= bestTier;
    });
    if (bound) return bound.id;
  }

  const preferredId = options.preferredModels?.[mode];
  if (preferredId) {
    const pref = eligible.find(
      (m) => m.id === preferredId && modelAvailabilityTier(m) < 2,
    );
    if (pref) return pref.id;
  }

  const ranked = eligible
    .map((model, index) => ({ model, index }))
    .sort(
      (a, b) =>
        Number(a.model.connectionType === "harness") -
          Number(b.model.connectionType === "harness") ||
        modelAvailabilityTier(a.model) - modelAvailabilityTier(b.model) ||
        a.index - b.index,
    );
  return ranked[0]?.model.id ?? null;
}

function candidates(mode: GenerationKind, models: readonly ModelConfig[]) {
  return models
    .filter((model) => model.kind === mode && isGenerationModel(model))
    .sort(
      (a, b) =>
        Number(a.connectionType === "harness") -
          Number(b.connectionType === "harness") ||
        modelAvailabilityTier(a) - modelAvailabilityTier(b) ||
        a.modelId.localeCompare(b.modelId) ||
        a.id.localeCompare(b.id),
    );
}

/**
 * Resolve only; persisting the outcome is the caller's decision.
 *
 * `preferred` carries the model the assistant picker or project continuity is
 * using for this kind unless that configuration is currently `unavailable`.
 */
export function resolveGenerationModel(
  settings: Pick<GenerationSettings, "modelConfigId">,
  mode: GenerationKind,
  models: readonly ModelConfig[],
  preferred?: PreferredModels,
): ModelResolution {
  const available = candidates(mode, models);
  const id = settings.modelConfigId;
  if (id) {
    const current = available.find((model) => model.id === id);
    return current
      ? {
          status: "current",
          model: modelLabel(current),
          modelConfigId: current.id,
        }
      : { status: "orphaned", modelConfigId: id };
  }
  const rawChosen = available.find((model) => model.id === preferred?.[mode]);
  const chosen =
    rawChosen && modelAvailabilityTier(rawChosen) < 2 ? rawChosen : undefined;
  const fallback = chosen ?? available[0];
  return fallback
    ? {
        status: "default",
        model: modelLabel(fallback),
        modelConfigId: fallback.id,
      }
    : { status: "unconfigured" };
}

/** Apply a usable resolution; orphaned and unconfigured keep the stored value. */
export function applyModelResolution<
  T extends Pick<GenerationSettings, "model" | "modelConfigId">,
>(settings: T, resolution: ModelResolution): T {
  if (resolution.status === "current" || resolution.status === "default")
    return {
      ...settings,
      model: resolution.model,
      modelConfigId: resolution.modelConfigId,
    };
  return settings;
}

/**
 * Settings for a node created on the canvas. The catalog defaults describe no
 * particular service, so once a configured model is chosen its published
 * outputs decide the ratio and size, exactly as picking that model in the
 * composer would. Otherwise a new image node could save a ratio the adapter
 * cannot produce.
 */
export function newNodeGenerationSettings(
  mode: GenerationKind,
  models: readonly ModelConfig[],
  preferred?: PreferredModels,
): GenerationSettings {
  const defaults = generationDefaults(mode);
  const settings = applyModelResolution(defaults, resolveGenerationModel(defaults, mode, models, preferred));
  const config = backendModel(settings, [...models]);
  if (
    (config?.protocol === "higgsfield_open" || config?.protocol === "openrouter") &&
    config.inputRules.videoCapabilities
  )
    settings.durationSeconds = config.inputRules.videoCapabilities.defaultDuration;
  return config
    ? serviceGenerationSettings(settings, config, [], true)
    : settings;
}
