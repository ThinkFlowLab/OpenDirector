import assert from "node:assert/strict";
import test from "node:test";
import {
  creationJobs,
  creationJobPreview,
  applyCreationPreview,
} from "../../../apps/web/src/backend/creationJobs.ts";
import { creationClient } from "../../../apps/web/src/backend/creationClient.ts";
import type { GenerationFailure, Job, ProjectSnapshot } from "../../../apps/web/src/contracts/generated.ts";
import { videoIssuesByNode } from "../../../apps/web/src/features/canvas/generationActivity.ts";
import { generationTaskActions } from "../../../apps/web/src/features/canvas/generationHistory.ts";
import { getActiveLocale, setActiveLocale } from "../../../apps/web/src/i18n/messages.ts";
import projectFixture from "../../fixtures/creation-project.json" with { type: "json" };

function fixture() {
  const snapshot = structuredClone(projectFixture) as ProjectSnapshot;

  const active = {
    ...structuredClone(snapshot.jobs[0]!),
    id: crypto.randomUUID(),
    status: "running" as const,
    phase: "prepare" as const,
  };
  return {
    snapshot: {
      ...snapshot,
      project: { ...snapshot.project, id: crypto.randomUUID() },
      jobs: [...snapshot.jobs, active],
    },
    active,
  };
}

test("the history projection retains the execution revision used by confirmed recovery", () => {
  const { snapshot, active } = fixture();
  const job = { ...active, status: "failed" as const, revision: 17 };
  const projected = creationJobs({ ...snapshot, jobs: [job] })[0]!;
  assert.equal(projected.revision, 17);
  assert.equal(projected.status, "failed");
});

function videoFailure(patch: Partial<Job> = {}, error: Partial<GenerationFailure> = {}): Job {
  const { active } = fixture();
  return {
    ...active,
    originItemId: "video-node",
    status: "failed",
    phase: "poll",
    recovery: "retry",
    resumeAllowed: false,
    externalTaskId: "original-task",
    inputSnapshot: {
      ...active.inputSnapshot,
      spec: {
        ...active.inputSnapshot.spec,
        kind: "video",
        parameters: {
          generateAudio: true, videoMode: "first_frame", durationSeconds: 4,
          aspectRatio: "16:9", resolution: "480P",
        },
      },
    },
    execution: {
      kind: "video", durationSeconds: 4, size: "832x480", resolution: "480P",
      fps: 24, numFrames: 107, numInferenceSteps: 20, guidanceScale: null,
      seed: null, watermark: null, generateAudio: null,
    },
    errorDetails: {
      stage: "poll", category: "input", providerStatus: "failed",
      message: "生成服务拒绝了输入内容或参数。", suggestion: "private provider text",
      ...error,
    },
    ...patch,
  };
}

test("reopening a video node localizes its terminal failure and next step without exposing raw diagnostics", () => {
  const { snapshot } = fixture();
  const failed = videoFailure();
  const locale = getActiveLocale();
  try {
    for (const language of ["zh-CN", "en-US"] as const) {
      setActiveLocale(language);
      const rows = creationJobs({ ...snapshot, jobs: [structuredClone(failed)] });
      const row = videoIssuesByNode(rows).get("video-node")!;
      assert.equal(row.taskId, failed.id);
      assert.equal(row.videoIssue?.kind, "failed");
      assert.match(row.videoIssue!.detail, language === "zh-CN"
        ? /拒绝.*检查提示词/ : /rejected.*Check the prompt/);
      assert.doesNotMatch(row.videoIssue!.detail, /private provider text/);
      assert.equal(generationTaskActions(row, true).recover, false);
    }
  } finally {
    setActiveLocale(locale);
  }
});

test("video recovery follows the receipt even when polling and downloading use the same remote ID", () => {
  const { snapshot } = fixture();
  const project = (job: Job) => creationJobs({ ...snapshot, jobs: [job] })[0]!;
  const remote = { status: "interrupted", recovery: "remote", resumeAllowed: true } as const;
  const transport = { category: "temporary", providerStatus: null, message: "生成服务连接超时或中断。" } as const;
  const poll = videoFailure(remote, transport);
  const download = videoFailure(remote, { ...transport, stage: "download" });
  for (const [job, kind] of [
    [poll, "waiting"],
    [download, "download"],
    [{ ...download, recovery: "download", externalTaskId: null }, "download"],
    [{ ...poll, runningHubSucceededAt: "2026-12-14T10:00:00Z" }, "download"],
    [{ ...poll, recovery: "local" }, "interrupted"],
  ] as const) {
    const row = project(job);
    assert.equal(row.videoIssue?.kind, kind);
    assert.equal(row.taskId, job.id);
    assert.equal(generationTaskActions(row, true).recover, true);
  }
  const unknown = project(videoFailure(
    { status: "interrupted", phase: "submit", externalTaskId: null, recovery: "review" },
    { ...transport, category: "submission_unknown", stage: "submit" },
  ));
  assert.equal(unknown.videoIssue?.kind, "unknown");
  assert.equal(generationTaskActions(unknown, true).recover, false);
  assert.equal(generationTaskActions(project({ ...download, resumeAllowed: false }), true).recover, false);
  assert.equal(generationTaskActions(project({
    ...poll, cancelRequested: true, remoteCancellation: "confirmed",
  }), true).recover, false);
  const timeout = project(videoFailure(remote, { ...transport, httpStatus: 504 }));
  assert.match(timeout.videoIssue!.title, /超时|timed out/i);
  const blocked = project(videoFailure(remote, {
    ...transport, stage: "download", message: "生成结果地址解析为非公网地址，下载已停止。",
  }));
  assert.match(blocked.videoIssue!.detail, /域名解析|DNS/);
  const denied = project(videoFailure(remote, {
    ...transport, category: "authentication", message: "生成服务鉴权失败。",
  }));
  assert.match(denied.videoIssue!.detail, /API key/i);
});

test("video download keeps a structured access failure actionable in the node and history", () => {
  const { snapshot } = fixture();
  const locale = getActiveLocale();
  try {
    for (const language of ["zh-CN", "en-US"] as const) {
      setActiveLocale(language);
      for (const category of ["authentication", "permission"] as const) {
        const job = videoFailure(
          { status: "interrupted", recovery: "remote", resumeAllowed: true },
          { stage: "download", providerStatus: null, category, message: "生成结果下载失败。" },
        );
        const [row] = creationJobs({ ...snapshot, jobs: [job] });
        assert.equal(row!.videoIssue?.kind, "download");
        const reason = category === "authentication" ? /鉴权失败|authentication failed/i : /拒绝了访问|denied access/i;
        assert.match(row!.videoIssue!.detail, reason);
        assert.match(row!.videoIssue!.detail, /API key/i);
        assert.equal(row!.message, row!.videoIssue!.detail);
        assert.equal(generationTaskActions(row!, true).recover, true);
      }
    }
  } finally {
    setActiveLocale(locale);
  }
});

test("only the latest video attempt can flag a node, independently of other jobs or old previews", () => {
  const { snapshot, active } = fixture();
  const failed = videoFailure();
  const other = videoFailure({ originItemId: "other-video" });
  for (const status of ["queued", "running", "succeeded", "cancelled"] as const) {
    const next = { ...failed, id: crypto.randomUUID(), status, errorDetails: null };
    const rows = creationJobs({ ...snapshot, jobs: [failed, other, next] });
    assert.deepEqual([...videoIssuesByNode(rows).keys()], ["other-video"]);
  }
  const rows = creationJobs({
    ...snapshot, jobs: [failed, { ...active, originItemId: failed.originItemId }],
  });
  assert.equal(videoIssuesByNode(rows).get("video-node")?.id, failed.id);
});

test("a slow old preview cannot delay preparation or cancellation metadata", async () => {
  const { snapshot, active } = fixture();
  const asset = snapshot.assets.find(
    (a) => a.id === snapshot.results[0]!.asset.assetId,
  )!;
  let release!: (src: string) => void;
  creationClient(snapshot.project.id).mediaUrl = () =>
    new Promise((resolve) => {
      release = resolve;
    });
  const pending = creationJobPreview(snapshot.project.id, asset);
  let rows = creationJobs(snapshot);
  assert.equal(
    rows.find((j) => j.id === active.id)!.activityPhase,
    "preparing",
  );
  rows = creationJobs(
    { ...snapshot, jobs: [snapshot.jobs[0]!, { ...active, phase: "submit" }] },
    rows,
  );
  assert.equal(
    rows.find((j) => j.id === active.id)!.activityPhase,
    "submitting",
  );
  rows = creationJobs(
    {
      ...snapshot,
      jobs: [snapshot.jobs[0]!, { ...active, status: "cancelled" }],
    },
    rows,
  );
  assert.equal(rows.find((j) => j.id === active.id)!.status, "cancelled");
  assert.equal(rows.find((j) => j.id === active.id)!.activityPhase, undefined);
  release("blob:history");
  const preview = await pending;
  const historical = rows.find((j) => j.id !== active.id)!;
  const changed = {
    ...historical,
    message: "结果已保留为候选",
    serviceTask: { cancelRequested: true },
  };
  const hydrated = applyCreationPreview(changed, preview);
  assert.equal(hydrated.message, changed.message);
  assert.equal(hydrated.serviceTask?.cancelRequested, true);
  assert.equal(hydrated.outputs?.[0]?.kind, "image");
  assert.equal(
    hydrated.outputs?.[0] && "src" in hydrated.outputs[0]
      ? hydrated.outputs[0].src
      : undefined,
    "blob:history",
  );
  assert.equal(
    applyCreationPreview(
      { ...changed, preview: { assetId: "replacement", state: "pending" } },
      preview,
    ).outputs,
    undefined,
  );
});

test("a missing preview preserves the successful execution and available previews survive newer snapshots", async () => {
  const { snapshot } = fixture();
  const asset = snapshot.assets.find(
    (a) => a.id === snapshot.results[0]!.asset.assetId,
  )!;
  creationClient(snapshot.project.id).mediaUrl = async () => {
    throw Error("missing media");
  };
  const rows = creationJobs(snapshot);
  const history = rows.find((row) => row.status === "succeeded")!;
  const hydrated = applyCreationPreview(
    history,
    await creationJobPreview(snapshot.project.id, asset),
  );
  assert.equal(hydrated.status, "succeeded");
  assert.equal(hydrated.preview?.state, "unavailable");
  assert.match(hydrated.message!, /文件缺失/);
  assert.equal(
    creationJobs({ ...snapshot, eventCursor: snapshot.eventCursor + 1 }, [
      hydrated,
    ]).find((j) => j.id === hydrated.id)?.preview?.state,
    "pending",
  );
  const ready = {
    ...hydrated,
    preview: { assetId: asset.id, state: "ready" as const },
    outputs: [
      {
        kind: "image" as const,
        src: "blob:cached",
        title: "result",
        mimeType: "image/png",
      },
    ],
  };
  const refreshed = creationJobs(snapshot, [ready]).find(
    (j) => j.id === ready.id,
  )!;
  assert.equal(refreshed.outputs, ready.outputs);
});

test("a failed job carries its service reason so the toast can show it", () => {
  const { snapshot, active } = fixture();
  const failure = {
    code: "provider_error",
    message: "远端模型返回 500，请稍后重试。",
    category: "provider" as const,
    suggestion: "稍后重试或更换模型。",
    stage: "submit" as const,
  };
  const failed = {
    ...active,
    status: "failed" as const,
    errorDetails: failure,
  };
  const row = creationJobs({ ...snapshot, jobs: [failed] }).find(
    (j) => j.id === active.id,
  )!;
  assert.equal(row.status, "failed");
  assert.equal(row.failure, failure.message);
  // A succeeded job has no failure text, so nothing announces a phantom error.
  const done = creationJobs({
    ...snapshot,
    jobs: [{ ...active, status: "succeeded" as const }],
  }).find((j) => j.id === active.id)!;
  assert.equal(done.failure, undefined);
});

test("video history shows measured duration separately before the preview loads", () => {
  const { snapshot } = fixture();
  const job = snapshot.jobs[0]!;
  const assetId = snapshot.results[0]!.asset.assetId;
  const completed = {
    ...snapshot,
    jobs: [{
      ...job,
      inputSnapshot: {
        ...job.inputSnapshot,
        spec: {
          ...job.inputSnapshot.spec,
          kind: "video" as const,
          parameters: {
            generateAudio: true, videoMode: "first_frame" as const,
            durationSeconds: 4, aspectRatio: "16:9", resolution: "480P",
          },
        },
      },
      execution: {
        kind: "video" as const, durationSeconds: 4,
        size: "832x480", resolution: "480P", fps: 24, numFrames: 107,
        numInferenceSteps: 20, guidanceScale: null, seed: null,
        watermark: null, generateAudio: null,
      },
    }],
    assets: snapshot.assets.map((asset) => asset.id === assetId ? {
      ...asset,
      kind: "video" as const,
      metadata: { ...asset.metadata, mimeType: "video/mp4", durationSeconds: 107 / 24 },
    } : asset),
  };
  const [row] = creationJobs(completed);
  assert.equal(row?.preview?.state, "pending");
  assert.deepEqual(row?.videoDuration, { requestedSeconds: 4, resultSeconds: 107 / 24 });
  const [withoutResult] = creationJobs({ ...completed, results: [] });
  assert.deepEqual(withoutResult?.videoDuration, { requestedSeconds: 4, resultSeconds: undefined });
});

test("a succeeded job names the result its origin node now shows", () => {
  const { snapshot } = fixture();
  const job = { ...snapshot.jobs[0]!, originItemId: "00000000-0000-0000-0000-000000000033" };
  const delivered = (value: ProjectSnapshot) =>
    creationJobs({ ...value, jobs: [job] })[0]!.deliveredAssetId;
  assert.equal(delivered(snapshot), "00000000-0000-0000-0000-00000000000f");
  // Another current result, or a running job, has nothing delivered yet.
  assert.equal(
    delivered({
      ...snapshot,
      generationSpecs: snapshot.generationSpecs.map((spec) => ({ ...spec, currentResultId: null })),
    }),
    undefined,
  );
  assert.equal(
    creationJobs({ ...snapshot, jobs: [{ ...job, status: "running" as const }] })[0]!.deliveredAssetId,
    undefined,
  );
});

test("only 480p RunningHub drafts expose a 14-day deadline based on remote success", () => {
  const { snapshot, active } = fixture();
  const job = {
    ...active,
    status: "succeeded" as const,
    externalTaskId: "draft",
    runningHubSucceededAt: "2026-12-02T12:00:00Z",
    inputSnapshot: {
      ...active.inputSnapshot,
      model: { ...active.inputSnapshot.model, protocol: "runninghub" as const },
    },
    execution: {
      kind: "video" as const, durationSeconds: 3, size: null, resolution: "480P",
      fps: null, numFrames: null, numInferenceSteps: null, guidanceScale: null,
      seed: null, watermark: false, generateAudio: null,
    },
  };
  const eligibility = (entry: ProjectSnapshot["jobs"][number]) =>
    creationJobs({ ...snapshot, jobs: [entry] })[0]!.serviceTask?.draftExpiresAt;
  assert.equal(eligibility(job), Date.parse("2026-12-16T12:00:00Z"));
  assert.equal(eligibility({ ...job, externalTaskId: null }), undefined);
  assert.equal(eligibility({ ...job, status: "failed" }), undefined);
  assert.equal(eligibility({ ...job, execution: { ...job.execution, resolution: "1080P" } }), undefined);
  assert.equal(eligibility({ ...job, inputSnapshot: active.inputSnapshot }), undefined);
});
