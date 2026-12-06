import { useCallback, useEffect, useState } from "react";
import { errorMessage } from "../backend/api.ts";
import {
  connectLocalH3,
  installLocalH3,
  localH3Status,
  startLocalH3,
  stopLocalH3,
  type LocalH3Status,
} from "../backend/localH3.ts";
import type { BackendModels } from "../backend/models.ts";
import { useT } from "../i18n/I18nProvider";

function gigabytes(bytes: number) {
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

export function LocalH3Panel({ catalog }: { catalog: BackendModels }) {
  const t = useT();
  const [status, setStatus] = useState<LocalH3Status | null>(null);
  const [accepted, setAccepted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      setStatus(await localH3Status());
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    if (!status?.install.running) return;
    const timer = window.setInterval(() => void refresh(), 2000);
    return () => window.clearInterval(timer);
  }, [status?.install.running, refresh]);

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await action();
      await refresh();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const connect = async () => {
    await run(async () => {
      await connectLocalH3();
      setConnected(true);
      await catalog.refresh();
    });
  };

  const progress = status?.install.progress;
  const percent = progress?.percent ?? 0;
  return (
    <section className="cw-local-h3" aria-label={t("models.localH3.title")}>
      <div className="cw-local-h3-heading">
        <strong>{t("models.localH3.title")}</strong>
        <span className="cw-local-h3-state">
          {status?.running
            ? t("models.localH3.running", { port: status.port ?? "" })
            : status?.installed
              ? t("models.localH3.stopped")
              : t("models.localH3.notInstalled")}
        </span>
      </div>
      <p>{t("models.localH3.hint")}</p>
      <p className="cw-local-h3-meta">
        {t("models.localH3.gpu")} · {t("models.localH3.size", {
          size: gigabytes(status?.modelsBytes ?? 0),
        })}
      </p>
      {status?.install.running && (
        <p className="cw-local-h3-progress">
          {t("models.localH3.progress", { percent })} · {progress?.step ?? ""}
          <span className="cw-local-h3-bar">
            <span style={{ width: `${percent}%` }} />
          </span>
        </p>
      )}
      {status?.install.error && (
        <p className="cw-settings-notice" role="alert">{status.install.error}</p>
      )}
      {!status?.installed && (
        <label className="cw-local-h3-license">
          <input
            type="checkbox"
            checked={accepted}
            onChange={(event) => setAccepted(event.target.checked)}
          />
          {t("models.localH3.license")}
        </label>
      )}
      <div className="cw-local-h3-actions">
        {!status?.installed && (
          <button
            className="cw-settings-button cw-settings-button-primary"
            disabled={busy || !accepted || status?.install.running}
            onClick={() => void run(() => installLocalH3(true))}
          >
            {status?.install.running
              ? t("models.localH3.installing")
              : t("models.localH3.install")}
          </button>
        )}
        {status?.installed && !status.running && (
          <button
            className="cw-settings-button cw-settings-button-primary"
            disabled={busy}
            onClick={() => void run(startLocalH3)}
          >
            {t("models.localH3.start")}
          </button>
        )}
        {status?.running && (
          <button
            className="cw-settings-button"
            disabled={busy}
            onClick={() => void run(stopLocalH3)}
          >
            {t("models.localH3.stop")}
          </button>
        )}
        {status?.running && (
          <button
            className="cw-settings-button"
            disabled={busy || connected}
            onClick={() => void connect()}
          >
            {connected
              ? t("models.localH3.connected")
              : t("models.localH3.connect")}
          </button>
        )}
      </div>
      {error && (
        <p className="cw-settings-notice" role="alert">{error}</p>
      )}
    </section>
  );
}
