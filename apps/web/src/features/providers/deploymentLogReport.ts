import type { Stage } from "../../backend/deploymentLogs.ts";
import type {
  LocalDeployment,
  LocalModelsSnapshot,
} from "../../backend/localModels.ts";
import type { MessageKey } from "../../i18n/types.ts";

export type LogRow = {
  phase: Stage;
  severity: string;
  text: string;
};

export type ReportPart = {
  phase: Stage;
  time?: number;
};

export type ReportDevice = Pick<
  LocalModelsSnapshot["device"],
  "platform" | "arch" | "gpuName" | "memoryBytes"
>;

export function diagnosticHint(text: string): MessageKey | undefined {
  if (/no module named ['"]?uv\b/i.test(text)) return "localLogs.uv";
  if (/no module named/i.test(text)) return "localLogs.module";
  if (/out of memory|memoryerror|cannot allocate memory/i.test(text))
    return "localLogs.memory";
  if (/no space left|disk full/i.test(text)) return "localModels.error.disk";
  if (
    /connection (refused|reset)|timed? ?out|network is unreachable|failed to connect/i.test(
      text,
    )
  )
    return "localLogs.network";
  if (/permission denied|access denied|403 forbidden/i.test(text))
    return "localLogs.access";
  if (/address already in use/i.test(text)) return "localLogs.port";
}

export function buildDeploymentLogReport(input: {
  recipe: string;
  engine: string;
  device: ReportDevice;
  selected?: { id: string; started?: number; error?: string };
  attempt: string;
  deployment?: Pick<LocalDeployment, "errorCode">;
  parts: readonly ReportPart[];
  rows: readonly LogRow[];
  diagnosis?: MessageKey | false;
  label: (phase: Stage) => string;
  date: (n: number) => string;
  t: (key: MessageKey) => string;
}): string {
  const {
    recipe,
    engine,
    device,
    selected,
    attempt,
    deployment,
    parts,
    rows,
    diagnosis,
    label,
    date,
    t,
  } = input;
  return [
    recipe,
    engine,
    t("localLogs.device") +
      " · " +
      [
        device.platform,
        device.arch,
        device.gpuName,
        device.memoryBytes &&
          Math.round(device.memoryBytes / 1024 ** 3) + " GiB",
      ]
        .filter(Boolean)
        .join(" · "),
    selected?.started && date(selected.started),
    selected?.id,
    ...parts
      .filter((p) => p.time)
      .map((p) => date(p.time!) + " · " + label(p.phase)),
    selected?.error || (!attempt && deployment?.errorCode),
    diagnosis && t(diagnosis),
    ...rows.slice(-80).map((r) => "[" + label(r.phase) + "] " + r.text),
  ]
    .filter(Boolean)
    .join("\n");
}
