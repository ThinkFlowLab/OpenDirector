import { folderTitles } from "../../backend/folders";
import "./themes.css";
import "./settings.css";
import { useEffect, useState } from "react";
import { FolderPicker } from "./FolderPicker";
import { json, request } from "../../backend/api";
import type { FolderKey } from "../../backend/folders";
import { useI18n, type Translate } from "../../i18n/I18nProvider";
import type { DesktopBridge, DesktopRestartResult } from "../../desktop";

const endpoint = "/settings/folders/unavailable";

export type FolderSaveResult = { saved: boolean; token?: string; custom?: boolean };
export type RestartState = "idle" | "restarting" | "failed";

export async function performDesktopRestart(
  bridge: Pick<DesktopBridge, "restart"> | undefined,
): Promise<RestartState> {
  if (typeof bridge?.restart !== "function") return "idle";
  try {
    const result: DesktopRestartResult = await bridge.restart();
    if (result === "cancelled") return "idle";
    return result === "restarted" ? "restarting" : "failed";
  } catch {
    return "failed";
  }
}
export type FolderRecoveryState = {
  issues: Partial<Record<FolderKey | "APP_CONFIG", string>>;
  custom: Partial<Record<FolderKey, boolean>>;
  saved: Partial<Record<FolderKey, boolean>>;
};

export function applyFolderSave(
  current: FolderRecoveryState,
  key: FolderKey,
  path: string | null,
  result: FolderSaveResult | undefined,
): FolderRecoveryState {
  return {
    issues: {
      ...current.issues,
      [key]: typeof result?.token === "string" ? result.token : current.issues[key] ?? "",
    },
    custom: {
      ...current.custom,
      [key]: typeof result?.custom === "boolean" ? result.custom : path !== null,
    },
    saved: { ...current.saved, [key]: true },
  };
}

type FolderRecoveryViewProps = {
  issues: Partial<Record<FolderKey | "APP_CONFIG", string>>;
  custom: Partial<Record<FolderKey, boolean>>;
  saved: Partial<Record<FolderKey, boolean>>;
  editing: FolderKey | null;
  busy: boolean;
  failed: boolean;
  canRestart: boolean;
  restartState: RestartState;
  t: Translate;
  onChoose: (key: FolderKey) => void;
  onClear: (key: FolderKey) => void;
  onRestart: () => void;
  onSelect: (path: string) => void;
  onClosePicker: () => void;
};

function RestartAction({ canRestart, restartState, busy, t, onRestart }: {
  canRestart: boolean;
  restartState: RestartState;
  busy: boolean;
  t: Translate;
  onRestart: () => void;
}) {
  if (!canRestart) return null;
  return (
    <div className="cw-workspace-field">
      <button
        className="cw-settings-button"
        disabled={busy || restartState === "restarting"}
        onClick={onRestart}
      >
        {t(restartState === "restarting" ? "settings.restarting" : "settings.restartApp")}
      </button>
      {restartState === "failed" && <p role="alert">{t("settings.restartFailed")}</p>}
    </div>
  );
}

export function FolderRecoveryView({
  issues, custom, saved, editing, busy, failed, canRestart, restartState, t,
  onChoose, onClear, onRestart, onSelect, onClosePicker,
}: FolderRecoveryViewProps) {
  if (issues.APP_CONFIG) {
    return (
      <main className="cw-folder-recovery cw-model-editor">
        <h2>{t("settings.configurationUnavailable")}</h2>
        <p>{t("settings.configurationRecovery")}</p>
        <code style={{ overflowWrap: "anywhere" }}>{issues.APP_CONFIG}</code>
        <RestartAction canRestart={canRestart} restartState={restartState} busy={busy} t={t} onRestart={onRestart} />
      </main>
    );
  }

  return (
    <main className="cw-folder-recovery cw-model-editor">
      <h2>{t("settings.folderUnavailable")}</h2>
      <p>{t("settings.folderRecovery")}</p>
      {(["OPENDIRECTOR_ROOT", "HF_HOME"] as const).map(key => {
        const token = issues[key];
        if (token === undefined) return null;
        const keepCustom = custom[key] ?? token !== "missing";
        return (
          <div className="cw-workspace-field" key={key}>
            <div className="cw-folder-recovery-row">
              <strong>{t(folderTitles[key])}</strong>
              <div>
                <button className="cw-settings-button" disabled={busy} onClick={() => onChoose(key)}>
                  {t("settings.workspaceChoose")}
                </button>
                {keepCustom && (
                  <button className="cw-settings-button cw-settings-button-quiet" disabled={busy} onClick={() => onClear(key)}>
                    {t("settings.workspaceReset")}
                  </button>
                )}
              </div>
            </div>
            {saved[key] && <span className="cw-folder-recovery-status" role="status">{t("settings.folderCleared")}</span>}
          </div>
        );
      })}
      {editing && <FolderPicker folderKey={editing} busy={busy} saveError={failed ? t("settings.folderConflict") : ""}
        onSelect={path => onSelect(path)} onClose={onClosePicker} />}
      {!editing && failed && <p role="alert">{t("settings.folderConflict")}</p>}
      <RestartAction canRestart={canRestart} restartState={restartState} busy={busy} t={t} onRestart={onRestart} />
    </main>
  );
}

export default function FolderRecovery() {
  const { t } = useI18n();
  const [state, setState] = useState<FolderRecoveryState>({ issues: {}, custom: {}, saved: {} });
  const [failed, setFailed] = useState(false);
  const [editing, setEditing] = useState<FolderKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [restartState, setRestartState] = useState<RestartState>("idle");
  const canRestart = typeof globalThis.window?.opendirectorDesktop?.restart === "function";

  useEffect(() => {
    const controller = new AbortController();
    request<FolderRecoveryState["issues"]>(endpoint, { signal: controller.signal })
      .then(issues => setState(current => ({ ...current, issues })))
      .catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, []);

  async function save(key: FolderKey, path: string | null) {
    setBusy(true);
    setFailed(false);
    try {
      const result = await request<FolderSaveResult>(
        "/settings/folders",
        json("PUT", { key, path }, { "If-Match": state.issues[key] ?? "" }),
      );
      setEditing(null);
      setState(current => applyFolderSave(current, key, path, result));
    } catch {
      setFailed(true);
      setState(current => ({ ...current, saved: { ...current.saved, [key]: false } }));
    } finally {
      setBusy(false);
    }
  }

  async function restart() {
    const bridge = globalThis.window?.opendirectorDesktop;
    if (typeof bridge?.restart !== "function" || restartState === "restarting") return;
    setRestartState("restarting");
    setRestartState(await performDesktopRestart(bridge));
  }

  return (
    <FolderRecoveryView
      issues={state.issues}
      custom={state.custom}
      saved={state.saved}
      editing={editing}
      busy={busy}
      failed={failed}
      canRestart={canRestart}
      restartState={restartState}
      t={t}
      onChoose={key => { setFailed(false); setEditing(key); }}
      onClear={key => void save(key, null)}
      onRestart={() => void restart()}
      onSelect={path => { if (editing) void save(editing, path); }}
      onClosePicker={() => { setEditing(null); setFailed(false); }}
    />
  );
}
