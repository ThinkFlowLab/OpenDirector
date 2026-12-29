import type { MessageKey } from "../i18n/types.ts";
import type {
  LocalDeployment,
  LocalModelsSnapshot,
  LocalSubmission,
} from "./localModels.ts";

const errorKeys: Record<string, MessageKey> = {
  local_moss_cuda: "localModels.error.cuda",
  local_qwen_image_license: "localModels.error.qwenLicense",
  local_model_platform: "localModels.error.platform",
  local_runtime_in_use: "localModels.error.runtimeInUse",
  local_model_busy: "localModels.error.busy",
  local_framework_busy: "localModels.error.frameworkBusy",
  local_model_disk: "localModels.error.disk",
  local_model_runtime: "localModels.error.runtime",
  local_model_download: "localModels.error.download",
  local_cuda_memory: "localModels.cuda.memory",
  local_cuda_probe: "localModels.cuda.probe",
  local_cuda_weights: "localModels.cuda.weights",
  local_model_start: "localModels.error.start",
  local_model_unstable: "localModels.error.unstable",
};

const phaseKeys: Record<string, MessageKey> = {
  waiting_runtime: "localModels.phase.waitingRuntime",
  creating_environment: "localModels.phase.creatingEnvironment",
  installing_dependencies: "localModels.phase.installingDependencies",
  checking_environment: "localModels.phase.checkingEnvironment",
  resolving_files: "localModels.phase.resolvingFiles",
  downloading_weights: "localModels.phase.downloadingWeights",
  downloading_dependency: "localModels.phase.downloadingDependency",
  downloading_package: "localModels.phase.downloadingPackage",
  merging_adapter: "localModels.phase.mergingAdapter",
  finalizing_download: "localModels.phase.finalizingDownload",
  launching_process: "localModels.phase.launchingProcess",
  waiting_service: "localModels.phase.waitingService",
  checking_service: "localModels.phase.checkingService",
  registering_model: "localModels.phase.registeringModel",
};

function localStateKey(deployment: LocalDeployment): MessageKey {
  if (deployment.progress?.phase === "merging_adapter")
    return "localModels.state.preparingWeights";
  if (
    deployment.state === "downloading" &&
    deployment.progress?.phase === "downloading_package"
  )
    return "localModels.state.preparing";
  return `localModels.state.${deployment.state}`;
}

export function localDeploymentStatusKey(deployment: LocalDeployment): MessageKey {
  if (deployment.state === "failed") return "localLogs.setupFailed";
  const phase = deployment.progress?.phase;
  return (phase && phaseKeys[phase]) || localStateKey(deployment);
}

export function localDeploymentErrorKey(
  errorCode: string | null | undefined,
): MessageKey | null {
  if (!errorCode) return null;
  return errorKeys[errorCode] ?? "localModels.error.generic";
}

export function mergeLocalDeployment(
  snapshot: LocalModelsSnapshot | null,
  deployment: LocalDeployment,
): LocalModelsSnapshot | null {
  if (!snapshot) return null;
  const existing = snapshot.deployments.find(
    (item) => item.recipeId === deployment.recipeId,
  );
  if (!existing)
    return { ...snapshot, deployments: [...snapshot.deployments, deployment] };
  if (
    existing.id === deployment.id &&
    compareLocalDeployments(deployment, existing) === "stale"
  )
    return snapshot;
  return {
    ...snapshot,
    deployments: snapshot.deployments.map((item) =>
      item.recipeId === deployment.recipeId ? deployment : item,
    ),
  };
}

export interface LocalDeploymentBaseline {
  id?: string;
  attempt?: number;
  statusRevision?: number;
  state?: LocalDeployment["state"];
  errorCode?: string | null;
}

export function localDeploymentBaseline(
  deployment: LocalDeployment | undefined,
): LocalDeploymentBaseline | undefined {
  if (!deployment) return undefined;
  return {
    id: deployment.id,
    attempt: deployment.attempt,
    statusRevision: deployment.statusRevision,
    state: deployment.state,
    errorCode: deployment.errorCode,
  };
}

function deploymentOrder(
  deployment: Pick<LocalDeployment, "attempt" | "statusRevision">,
) {
  return [deployment.attempt ?? 0, deployment.statusRevision ?? 0] as const;
}

function deploymentContent(deployment: LocalDeployment) {
  return JSON.stringify([
    deployment.id,
    deployment.recipeId,
    deployment.state,
    deployment.errorCode,
    deployment.installed,
    deployment.revision ?? null,
    deployment.totalBytes ?? null,
    deployment.accelerated ?? null,
    deployment.configId ?? null,
    deployment.progress ?? null,
  ]);
}

export function compareLocalDeployments(
  candidate: LocalDeployment,
  existing: LocalDeployment,
): "newer" | "same" | "stale" | "different" {
  if (candidate.id !== existing.id) return "different";
  const [candidateAttempt, candidateRevision] = deploymentOrder(candidate);
  const [existingAttempt, existingRevision] = deploymentOrder(existing);
  if (candidateAttempt !== existingAttempt)
    return candidateAttempt > existingAttempt ? "newer" : "stale";
  if (candidateRevision !== existingRevision)
    return candidateRevision > existingRevision ? "newer" : "stale";
  return deploymentContent(candidate) === deploymentContent(existing)
    ? "same"
    : "stale";
}

export function snapshotAdvances(
  previous: LocalModelsSnapshot | null,
  next: LocalModelsSnapshot,
): boolean {
  if (!previous) return true;
  return (
    next.revision > previous.revision ||
    next.catalogRevision > previous.catalogRevision
  );
}

export interface RetiredLocalDeployment {
  deployment: LocalDeployment;
  supersededBy?: string;
}

export type LocalRetiredDeployments = Record<string, RetiredLocalDeployment>;

function retireLocalDeployment(
  retired: LocalRetiredDeployments,
  deployment: LocalDeployment | undefined,
  supersededBy?: string,
) {
  if (!deployment) return;
  const previous = retired[deployment.id];
  const keep =
    previous &&
    compareLocalDeployments(deployment, previous.deployment) !== "newer"
      ? previous.deployment
      : deployment;
  const replacement = supersededBy ?? previous?.supersededBy;
  retired[deployment.id] = replacement
    ? { deployment: keep, supersededBy: replacement }
    : { deployment: keep };
}

export function applyLocalSnapshot(
  previous: LocalModelsSnapshot | null,
  next: LocalModelsSnapshot,
  receipts: Record<string, LocalDeployment>,
  retired: LocalRetiredDeployments,
): {
  snapshot: LocalModelsSnapshot;
  receipts: Record<string, LocalDeployment>;
  retired: LocalRetiredDeployments;
} {
  const authoritative = snapshotAdvances(previous, next);
  const nextRetired: LocalRetiredDeployments = { ...retired };
  const nextReceipts: Record<string, LocalDeployment> = {};
  const finalByRecipe = new Map<string, LocalDeployment>();
  const nextByRecipe = new Map(
    next.deployments.map((item) => [item.recipeId, item] as const),
  );
  const previousByRecipe = new Map(
    (previous?.deployments ?? []).map(
      (item) => [item.recipeId, item] as const,
    ),
  );
  const recipes = new Set([
    ...nextByRecipe.keys(),
    ...previousByRecipe.keys(),
    ...Object.keys(receipts),
  ]);
  for (const recipe of recipes) {
    const rawCandidate = nextByRecipe.get(recipe);
    const existing = previousByRecipe.get(recipe);
    const receipt = receipts[recipe];
    let candidate = rawCandidate;
    if (candidate) {
      const entry = nextRetired[candidate.id];
      if (entry) {
        if (
          entry.supersededBy !== undefined ||
          compareLocalDeployments(candidate, entry.deployment) !== "newer"
        )
          candidate = undefined;
        else delete nextRetired[candidate.id];
      }
    }
    let base: LocalDeployment | undefined;
    if (rawCandidate) {
      if (!candidate) base = existing;
      else if (!existing) base = candidate;
      else if (candidate.id === existing.id) {
        base =
          compareLocalDeployments(candidate, existing) === "stale"
            ? existing
            : candidate;
      } else if (authoritative) {
        retireLocalDeployment(nextRetired, existing, candidate.id);
        base = candidate;
      } else base = existing;
    } else if (existing) {
      if (authoritative) retireLocalDeployment(nextRetired, existing);
      else base = existing;
    }
    let final = base;
    let keepReceipt = false;
    if (receipt && !nextRetired[receipt.id]) {
      if (base) {
        if (receipt.id === base.id) {
          if (compareLocalDeployments(receipt, base) === "newer") {
            final = receipt;
            keepReceipt = true;
          } else {
            final = base;
            const confirmed =
              candidate !== undefined &&
              candidate.id === receipt.id &&
              compareLocalDeployments(candidate, receipt) !== "stale";
            keepReceipt = !confirmed;
          }
        } else if (authoritative) {
          retireLocalDeployment(nextRetired, receipt, base.id);
        }
      } else if (rawCandidate) {
        final = receipt;
        keepReceipt = true;
      } else if (authoritative) {
        retireLocalDeployment(nextRetired, receipt);
      } else {
        final = receipt;
        keepReceipt = true;
      }
    }
    if (final) finalByRecipe.set(recipe, final);
    if (keepReceipt && receipt) nextReceipts[recipe] = receipt;
  }
  const deployments: LocalDeployment[] = [];
  const added = new Set<string>();
  for (const item of next.deployments) {
    if (added.has(item.recipeId)) continue;
    added.add(item.recipeId);
    const resolved = finalByRecipe.get(item.recipeId);
    if (resolved) deployments.push(resolved);
  }
  for (const [recipe, resolved] of finalByRecipe) {
    if (added.has(recipe)) continue;
    added.add(recipe);
    deployments.push(resolved);
  }
  const unchanged =
    deployments.length === next.deployments.length &&
    deployments.every((item, index) => item === next.deployments[index]);
  return {
    snapshot: unchanged ? next : { ...next, deployments },
    receipts: nextReceipts,
    retired: nextRetired,
  };
}

export function applyLocalReceipt(
  snapshot: LocalModelsSnapshot | null,
  deployment: LocalDeployment,
  receipts: Record<string, LocalDeployment>,
  retired: LocalRetiredDeployments,
  allowDifferentId = false,
): {
  accepted: boolean;
  snapshot: LocalModelsSnapshot | null;
  receipts: Record<string, LocalDeployment>;
  retired: LocalRetiredDeployments;
} {
  if (retired[deployment.id])
    return { accepted: false, snapshot, receipts, retired };
  const existing = snapshot?.deployments.find(
    (item) => item.recipeId === deployment.recipeId,
  );
  if (existing && existing.id !== deployment.id && !allowDifferentId)
    return { accepted: false, snapshot, receipts, retired };
  if (
    existing &&
    existing.id === deployment.id &&
    compareLocalDeployments(deployment, existing) === "stale"
  )
    return { accepted: false, snapshot, receipts, retired };
  const nextRetired = { ...retired };
  if (existing && existing.id !== deployment.id) {
    const previousReceipt = receipts[deployment.recipeId];
    const previous =
      previousReceipt &&
      previousReceipt.id === existing.id &&
      compareLocalDeployments(previousReceipt, existing) === "newer"
        ? previousReceipt
        : existing;
    retireLocalDeployment(nextRetired, previous, deployment.id);
  }
  return {
    accepted: true,
    snapshot: mergeLocalDeployment(snapshot, deployment),
    receipts: { ...receipts, [deployment.recipeId]: deployment },
    retired: nextRetired,
  };
}

export function isNewDeploymentAttempt(
  deployment: LocalDeployment,
  baseline: LocalDeploymentBaseline | undefined,
): boolean {
  if (!baseline) return true;
  if (baseline.id !== undefined && deployment.id !== baseline.id) return true;
  return (deployment.attempt ?? 0) > (baseline.attempt ?? 0);
}

export function localSubmissionAtBaseline(
  deployment: LocalDeployment | undefined,
  submission: LocalSubmission,
): boolean {
  const baseline = submission.baseline;
  if (!deployment) return baseline === undefined;
  if (!baseline) return false;
  if (baseline.id !== undefined && deployment.id !== baseline.id) return false;
  const [attempt, revision] = deploymentOrder(deployment);
  const [baselineAttempt, baselineRevision] = deploymentOrder(baseline);
  return attempt <= baselineAttempt && revision <= baselineRevision;
}

export function localSubmissionObservedProgress(
  deployment: LocalDeployment | undefined,
  submission: LocalSubmission,
): boolean {
  return (
    deployment !== undefined &&
    !localSubmissionAtBaseline(deployment, submission)
  );
}

export function localSubmissionDeadlineOutcome(
  deployment: LocalDeployment | undefined,
  submission: LocalSubmission,
  now: number,
): "unknown" | "wait" {
  if (submission.state === "unknown") return "wait";
  if (
    submission.reconcileDeadline === undefined ||
    now < submission.reconcileDeadline
  )
    return "wait";
  if (localSubmissionObservedProgress(deployment, submission)) return "wait";
  return "unknown";
}

export function localSubmissionSnapshotOutcome(
  deployment: LocalDeployment | undefined,
  submission: LocalSubmission,
  options: { now: number; manual?: boolean },
): "settled" | "release" | "unknown" | "reconcile" | "wait" {
  if (localSubmissionSettled(deployment, submission)) return "settled";
  const baseline = localSubmissionAtBaseline(deployment, submission);
  if (submission.state === "submitting" || submission.state === "accepted") {
    return localSubmissionDeadlineOutcome(deployment, submission, options.now) ===
      "unknown"
      ? "unknown"
      : "wait";
  }
  if (submission.state === "reconciling") {
    if (baseline) {
      if (submission.releaseOnBaseline || options.manual) return "release";
      return localSubmissionDeadlineOutcome(
        deployment,
        submission,
        options.now,
      ) === "unknown"
        ? "unknown"
        : "wait";
    }
    return options.manual ? "reconcile" : "wait";
  }
  if (submission.state === "unknown" && options.manual) {
    if (submission.requestPending) return "wait";
    return baseline ? "release" : "reconcile";
  }
  return "wait";
}

const newAttemptConsistentStates = new Set<LocalDeployment["state"]>([
  "preparing",
  "downloading",
  "starting",
  "running",
  "ready",
  "failed",
]);

export function localSubmissionSettled(
  deployment: LocalDeployment | undefined,
  submission: LocalSubmission,
): boolean {
  const baseline = submission.baseline;
  const replaced =
    baseline?.id !== undefined &&
    (!deployment || deployment.id !== baseline.id);
  if (submission.action === "remove")
    return deployment === undefined || replaced;
  if (!deployment) return replaced;
  if (replaced) return true;
  if (submission.action === "stop") {
    if (deployment.state !== "stopped") return false;
    if (!baseline) return true;
    const [attempt, revision] = deploymentOrder(deployment);
    const [baselineAttempt, baselineRevision] = deploymentOrder(baseline);
    return (
      attempt > baselineAttempt ||
      (attempt === baselineAttempt && revision > baselineRevision)
    );
  }
  if (submission.action === "deploy") {
    if (!baseline) return true;
    return (
      isNewDeploymentAttempt(deployment, baseline) &&
      deployment.state !== "stopping"
    );
  }
  return (
    isNewDeploymentAttempt(deployment, baseline) &&
    newAttemptConsistentStates.has(deployment.state)
  );
}

export function localSubmissionWaiting(
  submission: LocalSubmission | undefined,
  deployment: LocalDeployment | undefined,
): LocalSubmission | undefined {
  if (!submission) return undefined;
  if (deployment && localSubmissionSettled(deployment, submission))
    return undefined;
  return submission;
}

export function comfySetupStage(deployment: LocalDeployment) {
  if (deployment.installed) return null;
  const phase = deployment.progress?.phase;
  if (deployment.state === "preparing" || (deployment.state === "downloading" && phase === "downloading_package"))
    return 1;
  if (deployment.state === "downloading" && phase === "downloading_weights") return 2;
  if (deployment.state === "starting" && phase === "launching_process") return 3;
  return null;
}

export function formatTransferBytes(bytes: number): string {
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  const value = Math.max(0, Number.isFinite(bytes) ? bytes : 0);
  const unit =
    value > 0
      ? Math.max(
          0,
          Math.min(
            units.length - 1,
            Math.floor(Math.log(value) / Math.log(1024)),
          ),
        )
      : 0;
  const scaled = value / 1024 ** unit;
  return `${scaled.toFixed(unit === 0 ? 0 : scaled < 10 ? 2 : 1)} ${units[unit]}`;
}

export function localProgressMetrics(
  deployment: LocalDeployment,
  now = Date.now(),
) {
  const progress = deployment.progress;
  const valid = (value: unknown): value is number =>
    typeof value === "number" && Number.isFinite(value) && value >= 0;
  const total =
    valid(progress?.totalBytes) && progress.totalBytes > 0
      ? progress.totalBytes
      : null;
  const completed = valid(progress?.completedBytes)
    ? Math.min(progress.completedBytes, total ?? Infinity)
    : null;
  const speed = valid(progress?.bytesPerSecond)
    ? valid(progress?.sampledAt) && now - progress.sampledAt > 6000
      ? 0
      : progress.bytesPerSecond
    : null;
  const seconds = valid(progress?.phaseStartedAt)
    ? Math.max(0, Math.floor((now - progress.phaseStartedAt) / 1000))
    : null;
  const elapsed =
    seconds === null
      ? null
      : `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return {
    total,
    completed,
    speed,
    elapsed,
    percent:
      total !== null && completed !== null
        ? Math.floor((completed / total) * 100)
        : null,
  };
}
