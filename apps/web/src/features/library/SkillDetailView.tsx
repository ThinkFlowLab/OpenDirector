import { useEffect, useState } from "react";
import { ApiError } from "../../backend/api";
import { useI18n } from "../../i18n/I18nProvider";
import {
  deleteSkill,
  downloadSkillExport,
  exportSkill,
  getSkill,
  latestSkillVersion,
  notifySkillsChanged,
  skillErrorText,
  skillVersionOptions,
  trustSkill,
  type SkillDetail,
} from "./skillClient";
import { localizedSkillText, skillLayerLabel, skillSourceLabel, skillSurfaceLabel, skillTrustLabel } from "./skillLabels";

export function SkillDetailView({
  skillId,
  projectId,
  mutationsDisabled = false,
  onBack,
  onDeleted,
  onUpdate,
  onNotice,
}: {
  skillId: string;
  projectId?: string;
  mutationsDisabled?: boolean;
  onBack: () => void;
  onDeleted: (name: string) => void;
  onUpdate: (target: { id: string; version: number }) => void;
  onNotice: (message: string) => void;
}) {
  const { locale, t } = useI18n();
  const [version, setVersion] = useState<number | null>(null);
  const [detail, setDetail] = useState<SkillDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    getSkill(skillId, { version, projectId })
      .then((value) => {
        if (!active) return;
        setDetail(value);
        if (version === null) setVersion(value.version);
      })
      .catch((reason) => {
        if (active) setError(skillErrorText(reason, t));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [skillId, version, projectId, reload]);

  async function refreshLatest() {
    try {
      const latest = await getSkill(skillId, { projectId });
      setDetail(latest);
      setVersion(latest.version);
    } catch {}
  }

  async function trust() {
    if (!detail) return;
    setBusy(true);
    setError("");
    try {
      const latest =
        detail.version === latestSkillVersion(detail)
          ? detail
          : await getSkill(skillId, { projectId });
      await trustSkill(detail.id, {
        operationId: crypto.randomUUID(),
        expectedVersion: latest.version,
        documentFingerprint: latest.documentFingerprint,
        projectId: projectId ?? null,
      });
      notifySkillsChanged();
      onNotice(t("library.skills.trustDone"));
      setVersion(latest.version);
      setReload((value) => value + 1);
    } catch (reason) {
      if (reason instanceof ApiError && reason.code === "skill_version_conflict") await refreshLatest();
      setError(skillErrorText(reason, t));
    } finally {
      setBusy(false);
    }
  }

  async function exportDownload() {
    if (!detail) return;
    setBusy(true);
    setError("");
    try {
      const file = await exportSkill(detail.id, { version: detail.version, projectId });
      downloadSkillExport(file);
      onNotice(t("library.skills.exportDone", { name: file.filename }));
    } catch (reason) {
      setError(skillErrorText(reason, t));
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!detail) return;
    setBusy(true);
    setError("");
    try {
      await deleteSkill(detail.id, {
        operationId: crypto.randomUUID(),
        expectedVersion: latestSkillVersion(detail),
      });
      notifySkillsChanged();
      onDeleted(detail.name);
    } catch (reason) {
      if (reason instanceof ApiError && reason.code === "skill_version_conflict") await refreshLatest();
      setError(skillErrorText(reason, t));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="cw-skill-detail" aria-label={t("library.skills.detail")}>
      <div className="cw-skill-detail-head">
        <button type="button" className="cw-lib-back" onClick={onBack} disabled={busy}>
          {t("library.skills.back")}
        </button>
        {detail && (
          <>
            <h3>{localizedSkillText(detail.contract, "displayName", locale, detail.name)}</h3>
            <span className="cw-skill-badge">{skillSourceLabel(detail.source, t)}</span>
            <span className="cw-skill-badge">{skillLayerLabel(detail.layer, t)}</span>
            {detail.readOnly && (
              <span className="cw-skill-badge">{t("library.skills.badge.readOnly")}</span>
            )}
          </>
        )}
      </div>
      {error && (
        <p className="cw-skill-error" role="alert">
          {error}
        </p>
      )}
      {loading && !detail && (
        <p role="status">{t("library.skills.loadingDetail")}</p>
      )}
      {detail && (
        <>
          <div className="cw-skill-toolbar">
            <label>
              <span>{t("library.skills.versionLabel")}</span>
              <select
                aria-label={t("library.skills.versionLabel")}
                value={detail.version}
                disabled={busy}
                onChange={(event) => {
                  setError("");
                  setVersion(Number(event.target.value));
                }}
              >
                {skillVersionOptions(detail).map((item) => (
                  <option key={item} value={item}>
                    v{item}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" onClick={() => void exportDownload()} disabled={busy}>
              {t("library.skills.export")}
            </button>
            {!detail.readOnly && !mutationsDisabled && (
              <button
                type="button"
                onClick={() => onUpdate({ id: detail.id, version: latestSkillVersion(detail) })}
                disabled={busy}
                title={t("library.skills.updateHint")}
              >
                {t("library.skills.update")}
              </button>
            )}
            {!mutationsDisabled &&
              detail.source !== "builtin" &&
              detail.scripts.length > 0 &&
              detail.scriptTrust === "untrusted" && (
              <button type="button" onClick={() => void trust()} disabled={busy}>
                {t("library.skills.trust")}
              </button>
            )}
            {!detail.readOnly && !mutationsDisabled && (
              <button
                type="button"
                className="cw-lib-danger"
                onClick={() => setConfirmDelete(true)}
                disabled={busy}
              >
                {t("library.skills.delete")}
              </button>
            )}
          </div>
          {detail.scripts.length > 0 && detail.scriptTrust === "untrusted" && (
            <p className="cw-skill-warning">{t("library.skills.trustHint")}</p>
          )}
          {confirmDelete && (
            <div className="cw-skill-confirm" role="alertdialog" aria-label={t("library.skills.deleteConfirmTitle")}>
              <strong>{t("library.skills.deleteConfirmTitle")}</strong>
              <p>{t("library.skills.deleteConfirmBody")}</p>
              <div className="cw-skill-actions">
                <button type="button" className="cw-lib-danger" onClick={() => void remove()} disabled={busy}>
                  {t("library.skills.deleteConfirm")}
                </button>
                <button type="button" onClick={() => setConfirmDelete(false)} disabled={busy}>
                  {t("library.skills.cancel")}
                </button>
              </div>
            </div>
          )}
          <dl className="cw-skill-facts">
            <dt>{t("library.skills.description")}</dt>
            <dd>{localizedSkillText(detail.contract, "description", locale, detail.description)}</dd>
            <dt>{t("library.skills.versionLabel")}</dt>
            <dd>
              v{detail.version} · {detail.createdAt} · {detail.documentFingerprint}
            </dd>
            {detail.shadowedSources.length > 0 && (
              <>
                <dt>{t("library.skills.shadowed")}</dt>
                <dd>{detail.shadowedSources.map((item) => skillSourceLabel(item, t)).join(", ")}</dd>
              </>
            )}
            <dt>{t("library.skills.scripts")}</dt>
            <dd>
              {detail.scripts.length ? (
                <>
                  <span className="cw-skill-badge">{skillTrustLabel(detail.scriptTrust, t)}</span>
                  <ul>
                    {detail.scripts.map((script) => (
                      <li key={script}>
                        <code>{script}</code>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                t("library.skills.noScripts")
              )}
            </dd>
            <dt>{t("library.skills.metadata")}</dt>
            <dd>
              <div>
                {t("library.skills.requiredTools")}:{" "}
                {detail.metadata.requiredTools.length
                  ? detail.metadata.requiredTools.join(", ")
                  : t("library.skills.none")}
              </div>
            </dd>
            <dt>{t("library.skills.resources")}</dt>
            <dd>
              {detail.resources.length ? (
                <table className="cw-skill-table">
                  <thead>
                    <tr>
                      <th>{t("library.skills.resourcePath")}</th>
                      <th>{t("library.skills.resourceSize")}</th>
                      <th>{t("library.skills.resourceDigest")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.resources.map((resource) => (
                      <tr key={resource.path}>
                        <td><code>{resource.path}</code></td>
                        <td>{resource.size}</td>
                        <td><code>{resource.digest}</code></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                t("library.skills.noResources")
              )}
            </dd>
            <dt>{t("library.skills.contract")}</dt>
            <dd>
              {detail.contract ? (
                <div className="cw-skill-contract">
                  <div>
                    {t("library.skills.contractVersion")} {detail.contract.version} ·{" "}
                    {t("library.skills.contractLicense")} {detail.contract.license} ·{" "}
                    {t("library.skills.contractSurface")} {skillSurfaceLabel(detail.contract.surface, t)}
                  </div>
                  <div>
                    {t("library.skills.contractRuntime")}: {detail.contract.compatibleRuntime.join(", ") || t("library.skills.none")}
                  </div>
                  <div>
                    {t("library.skills.contractChecksum")}: <code>{detail.contractDigest}</code>
                  </div>
                  <table className="cw-skill-table">
                    <thead>
                      <tr>
                        <th>{t("library.skills.resourcePath")}</th>
                        <th>{t("library.skills.resourceRole")}</th>
                        <th>{t("library.skills.resourceLoad")}</th>
                        <th>{t("library.skills.resourceExecutable")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {detail.contract.resources.map((resource) => (
                        <tr key={resource.path}>
                          <td><code>{resource.path}</code></td>
                          <td>{resource.role}</td>
                          <td>{resource.load}</td>
                          <td>{resource.executable ? t("library.skills.yes") : t("library.skills.no")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                t("library.skills.noContract")
              )}
            </dd>
            <dt>{t("library.skills.document")}</dt>
            <dd>
              <pre className="cw-skill-document">{detail.document}</pre>
            </dd>
          </dl>
        </>
      )}
    </section>
  );
}
