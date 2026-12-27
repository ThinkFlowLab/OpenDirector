import { useEffect, useState } from "react";
import { useT } from "../../i18n/I18nProvider.tsx";
import { generationFailureMessage } from "../canvas/generationFailureText.ts";
import { readEvidence, type EvidenceJob, type EvidenceRead } from "./turnEvidence.ts";

export default function TraceEvidence({ project, turn, live }: { project: string; turn: string; live: boolean }) {
  const [read, setRead] = useState<EvidenceRead | null>(null);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    const url = `/api/creation/projects/${encodeURIComponent(project)}/assistant/turns/${encodeURIComponent(turn)}/evidence`;
    let timer: number | undefined;
    async function load() {
      const result: EvidenceRead = await fetch(url, {
        headers: { "X-OpenDirector-Request": "1" }, signal: controller.signal, cache: "no-store",
      }).then((response) => readEvidence(response, turn), () => ({ state: "unavailable" } as const));
      if (controller.signal.aborted) return;
      setRead(result);
      const pending = (job: EvidenceJob) => job.status === "running" || job.status === "queued";
      if (live || (result.state === "ready" && (result.data.standaloneJobs.some(pending)
        || result.data.operations.some((op) => op.jobs.some(pending))))) {
        timer = window.setTimeout(() => {
          if (!document.hidden) void load();
        }, 5000);
      }
    }
    function resume() {
      if (!document.hidden) setRefresh((n) => n + 1);
    }
    document.addEventListener("visibilitychange", resume);
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", resume);
    };
  }, [project, turn, live, refresh]);

  return <EvidencePanel read={read} onRefresh={() => setRefresh((n) => n + 1)} />;
}

export function EvidencePanel({ read, onRefresh }: { read: EvidenceRead | null; onRefresh: () => void }) {
  const t = useT();
  const data = read?.state === "ready" ? read.data : null;
  return (
    <section className="cw-trace-jobs cw-trace-evidence" aria-label={t("trace.evidence.title")}>
      <h2>{t("trace.evidence.title")}
        <button type="button" onClick={onRefresh}>{t("trace.evidence.refresh")}</button>
      </h2>
      {!read && <p role="status">{t("trace.loading")}</p>}
      {read && read.state !== "ready" && <p role="status">{t(`trace.evidence.${read.state}`)}</p>}
      {data && <>
        {!data.gaps.includes("history") &&
          <p>{t(data.operations.length ? "trace.evidence.partial" : "trace.evidence.empty")}</p>}
        {data.gaps.map((gap) => <p key={gap}>{t(`trace.evidence.gap.${gap}`)}</p>)}
        {data.standaloneJobs.map((job) => <JobRow key={job.jobId} job={job} turn={data.turnId} />)}
        {data.operations.map((op) => (
          <article key={op.commandId}>
            <strong>{op.commandType ?? t("trace.command")}</strong> · {t(`trace.evidence.receipt.${op.receiptStatus}`)}
            {op.jobs.map((job) => <JobRow key={job.jobId} job={job} turn={data.turnId} />)}
            {op.assetIds.map((asset) => <p key={asset}>{t("trace.evidence.asset")} · <code>{asset}</code></p>)}
            {op.missingJobIds.map((id) => <p key={id}>{t("trace.evidence.missingJob", { id })}</p>)}
            <details>
              <summary>{op.sources.map((s) => t(`trace.evidence.source.${s}`)).join(" · ")}</summary>
              <p>{t("trace.command")} · <code>{op.commandId}</code></p>
              {op.callIds.map((id) => <p key={id}>{t("trace.evidence.call")} · <code>{id}</code></p>)}
            </details>
          </article>
        ))}
      </>}
    </section>
  );
}

function JobRow({ job, turn }: { job: EvidenceJob; turn: string }) {
  const t = useT();
  const { failure, asset } = job;
  const reason = failure?.reason ? t(`errors.generationFailure.${failure.reason}`)
    : failure && generationFailureMessage({ ...failure, message: "", suggestion: "" }, t);
  return (
    <div className="cw-trace-row cw-trace-job">
      <span className={`cw-trace-badge is-job-${job.status}`}>{t(`trace.jobs.status.${job.status}`)}</span>
      <div className="cw-trace-preview">
        {job.evidence && <strong>{t(`trace.evidence.hint.${job.evidence}`)} · </strong>}
        {reason && job.evidence !== "unknown" && <>{reason} · </>}
        <code>{job.jobId}</code>
        {job.cancelRequested && <> · {t("trace.jobs.cancelRequested")}</>}
        {job.remoteCancellation !== "not_requested" && <> · {t(`trace.evidence.cancel.${job.remoteCancellation}`)}</>}
        {job.originTurnId && job.originTurnId !== turn && <p>{t("trace.evidence.origin", { turn: job.originTurnId })}</p>}
        {asset && <p>{t("trace.evidence.jobRecord")} · {t(job.adopted ? "trace.jobs.adopted" : "trace.jobs.notAdopted")}
          {" · "}{t("trace.jobs.asset", asset)}</p>}
        {job.results.map((r) => <p key={r.resultId}>
          {t(r.selected ? "trace.evidence.selected" : "trace.evidence.unselected")}
          {(!asset || asset.assetId !== r.assetId || asset.revision !== r.revision) &&
            <> · {t("trace.jobs.asset", { kind: r.kind, assetId: r.assetId, revision: r.revision })}</>}
        </p>)}
      </div>
    </div>
  );
}
