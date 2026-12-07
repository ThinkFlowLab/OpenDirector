import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errorMessage } from "../backend/api.ts";
import {
  connectLocalH3,
  installLocalH3,
  localH3Catalog,
  localH3Hardware,
  localH3Status,
  startLocalH3,
  stopLocalH3,
  type LocalH3Catalog,
  type LocalH3Hardware,
  type LocalH3Status,
} from "../backend/localH3.ts";
import type { BackendModels } from "../backend/models.ts";
import { useT } from "../i18n/I18nProvider";
import type { MessageKey } from "../i18n/types.ts";

const ABILITIES = [
  { id: "t2v", label: "models.localH3.abilityT2v", hint: "models.localH3.abilityDescT2v" },
  { id: "i2v", label: "models.localH3.abilityI2v", hint: "models.localH3.abilityDescI2v" },
  { id: "flf2v", label: "models.localH3.abilityFlf2v", hint: "models.localH3.abilityDescFlf2v" },
  { id: "r2v", label: "models.localH3.abilityR2v", hint: "models.localH3.abilityDescR2v" },
] as const;

const CHECK_KEYS: Record<string, MessageKey> = {
  os: "models.localH3.checkOs",
  gpu: "models.localH3.checkGpu",
  vram: "models.localH3.checkVram",
  ram: "models.localH3.checkRam",
  disk: "models.localH3.checkDisk",
  driver: "models.localH3.checkDriver",
};

function gigabytes(bytes: number) {
  return `${(bytes / 1000 ** 3).toFixed(1)} GB`;
}

export function LocalModelSettings({ catalog }: { catalog: BackendModels }) {
  const t = useT();
  const [modelCatalog, setModelCatalog] = useState<LocalH3Catalog | null>(null);
  const [status, setStatus] = useState<LocalH3Status | null>(null);
  const [hardware, setHardware] = useState<LocalH3Hardware | null>(null);
  const [dialog, setDialog] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const synced = useRef("");

  const refresh = useCallback(async () => {
    try {
      setStatus(await localH3Status());
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        const [catalogValue, statusValue, hardwareValue] = await Promise.all([
          localH3Catalog(),
          localH3Status(),
          localH3Hardware(["t2v", "i2v", "flf2v", "r2v"]),
        ]);
        setModelCatalog(catalogValue);
        setStatus(statusValue);
        setHardware(hardwareValue);
      } catch (failure) {
        setError(errorMessage(failure));
      }
    })();
  }, []);

  const installedKey = Object.entries(status?.capabilities ?? {}).filter(([, ok]) => ok)
    .map(([id]) => id).sort().join(",");
  useEffect(() => {
    if (!status?.installed || !installedKey || synced.current === installedKey) return;
    synced.current = installedKey;
    void connectLocalH3(installedKey.split(","), true)
      .then(() => catalog.refresh())
      .catch(() => { synced.current = ""; });
  }, [status?.installed, installedKey, catalog]);

  useEffect(() => {
    if (!status?.install.running) return;
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [status?.install.running, refresh]);

  const model = modelCatalog?.models[0];
  const installed = Boolean(status?.installed);
  const running = Boolean(status?.running);
  const size = status?.modelsBytes ?? model?.totalBytes ?? 0;
  const installError = status?.install.error;
  const banner = error || installError || "";

  const stop = async () => {
    setBusy(true);
    setError("");
    try {
      await stopLocalH3();
      await refresh();
      await catalog.refresh();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="cw-local-models" aria-label={t("models.localH3.heading")}>
      <header className="cw-local-models-header">
        <div>
          <h3>{t("models.localH3.heading")}</h3>
          <p>{t("models.localH3.hint")}</p>
        </div>
      </header>
      {banner && (
        <p className="cw-settings-notice" role="alert">{banner}</p>
      )}
      <div className="cw-local-models-filters" role="tablist">
        <button type="button" aria-pressed="true">{t("models.localH3.filterAll")}</button>
        <button type="button">{t("models.localH3.filterVideo")}</button>
      </div>
      {!model ? (
        <p role="status">{t("models.localH3.loading")}</p>
      ) : (
        <div className="cw-local-model-grid">
          <article className="cw-local-model-card">
            <div className="cw-local-model-card-top">
              <span className="cw-local-model-icon">H3</span>
              <div>
                <h4>
                  {t("models.localH3.liteName")}
                  <span className="cw-local-model-badge">{t("models.localH3.tierLite")}</span>
                </h4>
                <p>{t("models.localH3.kindVideo")}</p>
              </div>
            </div>
            <p className="cw-local-model-source">Comfy-Org/minimax-H3</p>
            <div className="cw-local-model-meta">
              <span className={`cw-local-model-dot${running ? " is-running" : installed ? " is-installed" : ""}`} />
              <span>
                {running
                  ? t("models.localH3.statusRunning", { port: status?.port ?? "" })
                  : installed
                    ? t("models.localH3.statusInstalled")
                    : t("models.localH3.statusUndeployed")}
              </span>
              <span>{gigabytes(size)}</span>
            </div>
            <div className="cw-local-model-actions">
              {!installed ? (
                <button
                  className="cw-settings-button cw-settings-button-primary"
                  disabled={busy || status?.install.running}
                  onClick={() => setDialog(true)}
                >
                  {t("models.localH3.deploy")}
                </button>
              ) : running ? (
                <button
                  className="cw-settings-button cw-settings-button-primary"
                  disabled={busy}
                  onClick={() => void stop()}
                >
                  {t("models.localH3.stopModel")}
                </button>
              ) : (
                <button
                  className="cw-settings-button cw-settings-button-primary"
                  disabled={busy}
                  onClick={() => setDialog(true)}
                >
                  {t("models.localH3.startEnvironment")}
                </button>
              )}
              <button className="cw-settings-button" onClick={() => setDialog(true)}>
                {t("models.localH3.details")}
              </button>
              <button className="cw-settings-button cw-settings-button-quiet" disabled>
                {t("models.localH3.remove")}
              </button>
            </div>
          </article>
        </div>
      )}
      <p className="cw-local-models-footer">{t("models.localH3.footer")}</p>
      <details className="cw-local-models-storage">
        <summary>{t("models.localH3.storageLogs")}</summary>
        <code>{status?.root ?? ""}</code>
      </details>
      {dialog && model && (
        <LocalModelDialog
          t={t}
          model={model}
          status={status}
          hardware={hardware}
          busy={busy}
          setBusy={setBusy}
          setError={setError}
          onClose={() => setDialog(false)}
          refresh={refresh}
          onRefreshCatalog={() => void catalog.refresh()}
        />
      )}
    </section>
  );
}

function LocalModelDialog({
  t, model, status, hardware, busy, setBusy, setError, onClose, refresh, onRefreshCatalog,
}: {
  t: ReturnType<typeof useT>;
  model: LocalH3Catalog["models"][number];
  status: LocalH3Status | null;
  hardware: LocalH3Hardware | null;
  busy: boolean;
  setBusy: (value: boolean) => void;
  setError: (value: string) => void;
  onClose: () => void;
  refresh: () => Promise<void>;
  onRefreshCatalog: () => void;
}) {
  const installed = new Set(Object.entries(status?.capabilities ?? {}).filter(([, ok]) => ok).map(([id]) => id));
  const initial = useMemo(
    () => new Set(model.capabilities.filter((item) => !installed.has(item.id))
      .map((item) => item.id as (typeof ABILITIES)[number]["id"])),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const [selected, setSelected] = useState<Set<string>>(initial);
  const [accepted, setAccepted] = useState(false);
  const [localHardware, setLocalHardware] = useState(hardware);
  const [connected, setConnected] = useState(false);
  const running = Boolean(status?.running);
  const installing = Boolean(status?.install.running);
  const progress = status?.install.progress;
  const percent = progress?.percent ?? 0;
  const currentArtifact = progress?.artifact ?? "";

  useEffect(() => {
    const ids = [...selected];
    if (!ids.length) return;
    void localH3Hardware(ids).then(setLocalHardware).catch(() => undefined);
  }, [selected]);

  const toggle = (id: string) => {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const selectedCaps = [...selected].filter((id) => !installed.has(id));
  const capabilityProgress = (capabilityId: string) => {
    const capability = model.capabilities.find((item) => item.id === capabilityId);
    if (!capability || !status) return 0;
    if (installed.has(capabilityId)) return 100;
    const paths = new Set([...model.commonArtifacts, ...capability.artifacts]);
    const artifacts = status.artifacts.filter((item) => paths.has(item.path));
    const total = artifacts.reduce((sum, item) => sum + item.bytes, 0) || 1;
    const done = artifacts.reduce((sum, item) => sum + (item.installed ? item.bytes : 0), 0);
    const active = artifacts.some((item) => item.path === currentArtifact);
    return Math.min(99, Math.round((done / total) * 100) + (active && progress?.percent ? 1 : 0));
  };

  const install = async () => {
    setBusy(true);
    setError("");
    try {
      await installLocalH3(true, selectedCaps);
      await refresh();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const start = async () => {
    setBusy(true);
    setError("");
    try {
      await startLocalH3();
      await refresh();
      onRefreshCatalog();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const connect = async () => {
    setBusy(true);
    setError("");
    try {
      await connectLocalH3([...installed]);
      setConnected(true);
      onRefreshCatalog();
      await refresh();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const ready = installed.size > 0 && selectedCaps.length === 0;
  const checks = localHardware?.checks ?? [];
  const nextUninstalled = model.capabilities.filter((item) => !installed.has(item.id));

  return (
    <div className="cw-local-dialog-backdrop" role="presentation" onClick={onClose}>
      <div className="cw-local-dialog" role="dialog" aria-modal="true"
           aria-label={t("models.localH3.dialogTitle")} onClick={(event) => event.stopPropagation()}>
        <header>
          <div>
            <h3>{t("models.localH3.liteName")}</h3>
            <p>{t("models.localH3.dialogHint")}</p>
          </div>
          <button type="button" className="cw-settings-button" onClick={onClose}>
            {t("models.localH3.close")}
          </button>
        </header>
        <ol className="cw-local-steps">
          <li className="is-active">{t("models.localH3.stepAbility")}</li>
          <li>{t("models.localH3.stepConfirm")}</li>
          <li>{t("models.localH3.stepInstall")}</li>
        </ol>
        <div className="cw-local-dialog-body">
          <div className="cw-local-abilities">
            {ABILITIES.map((ability) => {
              const capability = model.capabilities.find((item) => item.id === ability.id);
              const isInstalled = installed.has(ability.id);
              const isSelected = selected.has(ability.id);
              return (
                <label key={ability.id} className={`cw-local-ability${isSelected ? " is-selected" : ""}`}>
                  {isInstalled ? (
                    <span className="cw-local-ability-check" aria-hidden="true">{"\u2713"}</span>
                  ) : (
                    <input type="checkbox" checked={isSelected} onChange={() => toggle(ability.id)}
                           disabled={installing} />
                  )}
                  <span>
                    <strong>{t(ability.label as MessageKey)}</strong>
                    <em>{t(ability.hint as MessageKey)}</em>
                  </span>
                  <span className={`cw-local-ability-state${isInstalled ? " is-installed" : ""}`}>
                    {isInstalled ? t("models.localH3.installed")
                      : capability ? gigabytes(capability.totalBytes) : ""}
                  </span>
                  {isInstalled && <span className="cw-local-ability-bar is-done" />}
                  {!isInstalled && capabilityProgress(ability.id) > 0 && (
                    <span className="cw-local-ability-bar">
                      <i style={{ width: `${capabilityProgress(ability.id)}%` }} />
                    </span>
                  )}
                </label>
              );
            })}
          </div>
          <aside className="cw-local-hardware">
            <h4>{t("models.localH3.recommendTable")}</h4>
            <table>
              <thead>
                <tr><th>{t("models.localH3.checkItem")}</th><th>{t("models.localH3.detected")}</th><th>{t("models.localH3.need")}</th></tr>
              </thead>
              <tbody>
                {checks.map((check) => (
                  <tr key={check.id}>
                    <td>{t(CHECK_KEYS[check.id] ?? "models.localH3.checkItem")}</td>
                    <td>{check.detected}</td>
                    <td>{check.required}</td>
                    <td className={check.ok ? "cw-check-ok" : "cw-check-fail"} aria-label={check.ok ? "ok" : "fail"}>
                      {check.ok ? "\u2713" : "\u2715"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {installing && (
              <div className="cw-local-progress">
                <p>{t("models.localH3.progress", { percent })}</p>
                <span className="cw-local-progress-bar"><i style={{ width: `${percent}%` }} /></span>
              </div>
            )}
            <label className="cw-local-license">
              <input type="checkbox" checked={accepted} onChange={(event) => setAccepted(event.target.checked)} />
              {t("models.localH3.license")}
            </label>
            <div className="cw-local-dialog-actions">
              {!ready && (
                <button className="cw-settings-button cw-settings-button-primary"
                        disabled={busy || installing || !accepted || !selectedCaps.length}
                        onClick={() => void install()}>
                  {installing ? t("models.localH3.installing")
                    : nextUninstalled.length && installed.size ? t("models.localH3.installRest")
                      : t("models.localH3.installSelected")}
                </button>
              )}
              {ready && !running && (
                <button className="cw-settings-button cw-settings-button-primary" disabled={busy}
                        onClick={() => void start()}>
                  {busy ? t("models.localH3.starting") : t("models.localH3.startEnvironment")}
                </button>
              )}
              {ready && running && (
                <button className="cw-settings-button cw-settings-button-primary"
                        disabled={busy || connected} onClick={() => void connect()}>
                  {connected ? t("models.localH3.connected") : t("models.localH3.useModel")}
                </button>
              )}
              {installing && (
                <button className="cw-settings-button" onClick={onClose}>
                  {t("models.localH3.backgroundInstall")}
                </button>
              )}
            </div>
          </aside>
        </div>
      </div>
    </div>
  );
}
