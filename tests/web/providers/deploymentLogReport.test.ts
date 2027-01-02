import assert from "node:assert/strict";
import test from "node:test";
import {
  buildDeploymentLogReport,
  type ReportDevice,
} from "../../../apps/web/src/features/providers/deploymentLogReport.ts";
import type { Stage } from "../../../apps/web/src/backend/deploymentLogs.ts";
import type { MessageKey } from "../../../apps/web/src/i18n/types.ts";

const device: ReportDevice = {
  platform: "Windows",
  arch: "AMD64",
  gpuName: "RTX 4090",
  memoryBytes: 32 * 1024 ** 3,
};

const labels: Record<Stage, string> = {
  waiting: "Waiting",
  environment: "Environment",
  download: "Download",
  start: "Start",
  check: "Check",
  register: "Register",
  service: "Service",
};

const translate = (key: MessageKey) =>
  key === "localLogs.device" ? "Device" : String(key);

test("DeploymentLogs copy report identifies MOSS and H3 with model-neutral local_model_python", () => {
  for (const scenario of [
    {
      recipe: "moss-image-sft-comfyui",
      engine: "MOSS",
      attemptId: "attempt-moss-1",
    },
    {
      recipe: "comfyui-h3-lite",
      engine: "ComfyUI",
      attemptId: "attempt-h3-1",
    },
  ]) {
    const parts = [
      {
        phase: "environment" as Stage,
        rows: [
          ["info", "[REDACTED]"],
          ["info", "Fetching [URL]"],
          ["error", "ERROR: wheel install failed"],
          ["error", "ERROR [local_model_python]"],
        ] as [string, string][],
      },
    ];
    const rows = parts.flatMap((p) =>
      p.rows.map(([severity, text]) => ({ phase: p.phase, severity, text })),
    );
    const report = buildDeploymentLogReport({
      recipe: scenario.recipe,
      engine: scenario.engine,
      device,
      selected: { id: scenario.attemptId, error: "local_model_runtime" },
      attempt: "",
      deployment: { errorCode: "local_model_runtime" },
      parts,
      rows,
      diagnosis: false,
      label: (phase) => labels[phase],
      date: (n) => new Date(n).toISOString(),
      t: translate,
    });

    assert.match(report, new RegExp(`^${scenario.recipe}\\n${scenario.engine}\\n`));
    assert.ok(report.includes("Device · Windows · AMD64 · RTX 4090 · 32 GiB"));
    assert.ok(report.includes("local_model_runtime"));
    assert.ok(report.includes("[Environment] [REDACTED]"));
    assert.ok(report.includes("[Environment] Fetching [URL]"));
    assert.ok(report.includes("[Environment] ERROR [local_model_python]"));
    assert.ok(!report.includes("local_h3_python"));
  }
});
