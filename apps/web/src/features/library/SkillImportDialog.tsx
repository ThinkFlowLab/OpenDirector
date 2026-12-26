import { useState } from "react";
import { ApiError } from "../../backend/api";
import { useI18n } from "../../i18n/I18nProvider";
import { localizedSkillText, skillSourceLabel, skillSurfaceLabel } from "./skillLabels";
import {
  getSkill,
  importSkill,
  notifySkillsChanged,
  previewSkill,
  previewUpdateTarget,
  skillErrorText,
  type SkillMutationReceipt,
  type SkillPreviewResult,
} from "./skillClient";

type DocumentState = {
  content: string;
  encoding: "utf8" | "base64";
  format: "auto" | "text" | "zip";
};

const EMPTY_DOCUMENT: DocumentState = { content: "", encoding: "utf8", format: "text" };

function fileBytes(bytes: Uint8Array) {
  let binary = "";
  for (let index = 0; index < bytes.length; index += 0x8000)
    binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
  return btoa(binary);
}

async function readSkillFile(file: File): Promise<DocumentState> {
  const name = file.name.toLowerCase();
  if (name.endsWith(".zip"))
    return {
      content: fileBytes(new Uint8Array(await file.arrayBuffer())),
      encoding: "base64",
      format: "zip",
    };
  return {
    content: await file.text(),
    encoding: "utf8",
    format: name.endsWith(".md") || name.endsWith(".txt") ? "text" : "auto",
  };
}

export function SkillImportDialog({
  projectId,
  target,
  onClose,
  onDone,
}: {
  projectId?: string;
  target?: { id: string; version: number } | null;
  onClose: () => void;
  onDone: (receipt: SkillMutationReceipt, updated: boolean) => void;
}) {
  const { locale, t } = useI18n();
  const [document, setDocument] = useState<DocumentState>(EMPTY_DOCUMENT);
  const [fileName, setFileName] = useState("");
  const [preview, setPreview] = useState<SkillPreviewResult | null>(null);
  const [targetState, setTargetState] = useState<{ id: string; version: number } | null>(
    target ? { id: target.id, version: target.version } : null,
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  function changeDocument(next: DocumentState) {
    setDocument(next);
    setPreview(null);
    setError("");
  }

  async function runPreview() {
    if (!document.content.trim()) {
      setError(t("library.skills.importContentRequired"));
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await previewSkill({
        ...document,
        projectId: projectId ?? null,
        skillId: targetState?.id ?? null,
      });
      setPreview(result);
      const nextTarget = previewUpdateTarget(result);
      setTargetState(nextTarget ?? (target ? { id: target.id, version: target.version } : null));
    } catch (reason) {
      setError(skillErrorText(reason, t));
    } finally {
      setBusy(false);
    }
  }

  async function confirm(updated: boolean) {
    if (!preview) {
      setError(t("library.skills.previewRequired"));
      return;
    }
    if (updated && !targetState) return;
    setBusy(true);
    setError("");
    const operationId = crypto.randomUUID();
    try {
      const receipt = await importSkill({
        ...document,
        operationId,
        ...(updated && targetState
          ? { skillId: targetState.id, expectedVersion: targetState.version }
          : {}),
      });
      notifySkillsChanged();
      onDone(receipt, updated);
    } catch (reason) {
      if (
        updated &&
        targetState &&
        reason instanceof ApiError &&
        reason.code === "skill_version_conflict"
      ) {
        try {
          const latest = await getSkill(targetState.id, { projectId });
          setTargetState({ id: latest.id, version: latest.version });
        } catch {}
      }
      setError(skillErrorText(reason, t));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="cw-skill-import" role="region" aria-label={t("library.skills.importTitle")}>
      <div className="cw-skill-import-head">
        <h3>{t("library.skills.importTitle")}</h3>
        <button type="button" onClick={onClose} disabled={busy}>
          {t("library.skills.cancel")}
        </button>
      </div>
      <label className="cw-skill-file">
        <span>{t("library.skills.importFile")}</span>
        <input
          type="file"
          accept=".md,.txt,.json,.zip"
          disabled={busy}
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) {
              setFileName(file.name);
              void readSkillFile(file).then(changeDocument).catch((reason) => setError(skillErrorText(reason, t)));
            }
            event.target.value = "";
          }}
        />
      </label>
      <textarea
        aria-label={t("library.skills.importPlaceholder")}
        placeholder={t("library.skills.importPlaceholder")}
        value={document.encoding === "base64" ? "" : document.content}
        disabled={busy || document.encoding === "base64"}
        onChange={(event) =>
          changeDocument({ content: event.target.value, encoding: "utf8", format: event.target.value.trimStart().toLowerCase().startsWith("{") ? "auto" : "text" })
        }
      />
      {fileName && (
        <p className="cw-skill-note">{t("library.skills.selectedFile", { name: fileName })}</p>
      )}
      {error && (
        <p className="cw-skill-error" role="alert">
          {error}
        </p>
      )}
      <div className="cw-skill-actions">
        <button type="button" onClick={() => void runPreview()} disabled={busy}>
          {t("library.skills.preview")}
        </button>
      </div>
      {preview && (
        <section className="cw-skill-preview" aria-label={t("library.skills.previewTitle")}>
          <h4>{t("library.skills.previewTitle")}</h4>
          <p className="cw-skill-note">{t("library.skills.previewHint")}</p>
          <dl className="cw-skill-facts">
            <dt>{t("library.skills.metadata")}</dt>
            <dd>
              <strong>{preview.metadata.name}</strong>
              <p>{localizedSkillText(preview.contract, "description", locale, preview.metadata.description)}</p>
            </dd>
            <dt>{t("library.skills.resources")}</dt>
            <dd>
              {preview.resources.length ? (
                <ul>
                  {preview.resources.map((resource) => (
                    <li key={resource.path}>
                      <code>{resource.path}</code> · {resource.size} · {resource.digest}
                    </li>
                  ))}
                </ul>
              ) : (
                t("library.skills.noResources")
              )}
            </dd>
            <dt>{t("library.skills.contract")}</dt>
            <dd>
              {preview.contract ? (
                <>
                  <div>
                    {t("library.skills.contractVersion")} {preview.contract.version} ·{" "}
                    {t("library.skills.contractLicense")} {preview.contract.license} ·{" "}
                    {t("library.skills.contractSurface")}{" "}
                    {skillSurfaceLabel(preview.contract.surface, t)}
                  </div>
                  <div>
                    {t("library.skills.resourcesCount", { count: preview.contract.resources.length })} ·{" "}
                    {preview.contractDigest}
                  </div>
                </>
              ) : (
                t("library.skills.noContract")
              )}
            </dd>
            <dt>{t("library.skills.matches")}</dt>
            <dd>
              {preview.matches.length ? (
                <ul>
                  {preview.matches.map((match) => (
                    <li key={match.id}>
                      {match.name} · {skillSourceLabel(match.source, t)} · v{match.version} · {match.id}
                    </li>
                  ))}
                </ul>
              ) : (
                t("library.skills.noMatches")
              )}
            </dd>
            {targetState && (
              <>
                <dt>{t("library.skills.target")}</dt>
                <dd>
                  {targetState.id} · v{targetState.version}
                </dd>
              </>
            )}
          </dl>
          <div className="cw-skill-actions">
            <button type="button" onClick={() => void confirm(false)} disabled={busy}>
              {t("library.skills.importAsNew")}
            </button>
            {targetState && (
              <button type="button" onClick={() => void confirm(true)} disabled={busy}>
                {t("library.skills.updateExisting", { version: targetState.version })}
              </button>
            )}
          </div>
        </section>
      )}
    </div>
  );
}
