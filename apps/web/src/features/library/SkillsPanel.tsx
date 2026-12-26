import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../backend/api";
import { useI18n } from "../../i18n/I18nProvider";
import { SkillDetailView } from "./SkillDetailView";
import { SkillImportDialog } from "./SkillImportDialog";
import { localizedSkillText, skillLayerLabel, skillSourceLabel, skillTrustLabel } from "./skillLabels";
import {
  listSkills,
  skillErrorText,
  type SkillMutationReceipt,
  type SkillSourceFilter,
  type SkillSummary,
} from "./skillClient";

const SOURCE_FILTERS: SkillSourceFilter[] = ["all", "builtin", "user", "project", "workspace"];

export function SkillsPanel({
  query,
  projectId,
  disabled = false,
  reloadKey,
  onNotice,
}: {
  query: string;
  projectId?: string;
  disabled?: boolean;
  reloadKey: number;
  onNotice: (message: string) => void;
}) {
  const { locale, t } = useI18n();
  const [source, setSource] = useState<SkillSourceFilter>("all");
  const [items, setItems] = useState<SkillSummary[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importTarget, setImportTarget] = useState<{ id: string; version: number } | null>(null);
  const [localReload, setLocalReload] = useState(0);
  const sequence = useRef(0);

  const fetchRows = useCallback(
    async (cursor: string | null, append: boolean, retried = false) => {
      const current = ++sequence.current;
      setLoading(true);
      setError("");
      try {
        const result = await listSkills({
          source,
          search: query,
          projectId,
          limit: 50,
          cursor,
        });
        if (current !== sequence.current) return;
        setItems((previous): SkillSummary[] =>
          append
            ? [...previous, ...result.items.filter((item) => !previous.some((row) => row.id === item.id))]
            : [...result.items],
        );
        setNextCursor(result.nextCursor);
      } catch (reason) {
        if (current !== sequence.current) return;
        if (!retried && reason instanceof ApiError && reason.code === "skill_cursor_stale") {
          onNotice(t("library.skills.error.cursorStale"));
          return fetchRows(null, false, true);
        }
        setError(skillErrorText(reason, t));
      } finally {
        if (current === sequence.current) setLoading(false);
      }
    },
    [projectId, query, source, t, onNotice],
  );

  useEffect(() => {
    void fetchRows(null, false);
  }, [fetchRows, reloadKey, localReload]);

  function refresh() {
    setLocalReload((value) => value + 1);
  }

  function openImport(target: { id: string; version: number } | null) {
    setImportTarget(target);
    setImportOpen(true);
  }

  function importDone(receipt: SkillMutationReceipt, updated: boolean) {
    setImportOpen(false);
    setImportTarget(null);
    onNotice(
      updated
        ? t("library.skills.updated", { name: receipt.item.name })
        : t("library.skills.imported", { name: receipt.item.name }),
    );
    setSelectedId(updated ? receipt.skillId : null);
    refresh();
  }

  function deleted(name: string) {
    setSelectedId(null);
    onNotice(t("library.skills.deleted", { name }));
    refresh();
  }

  if (importOpen) {
    return (
      <SkillImportDialog
        projectId={projectId}
        target={importTarget}
        onClose={() => {
          setImportOpen(false);
          setImportTarget(null);
        }}
        onDone={importDone}
      />
    );
  }

  if (selectedId) {
    return (
      <SkillDetailView
        skillId={selectedId}
        projectId={projectId}
        onBack={() => setSelectedId(null)}
        onDeleted={deleted}
        onUpdate={(target) => openImport(target)}
        onNotice={onNotice}
      />
    );
  }

  return (
    <div className="cw-lib-panel cw-skill-panel">
      <div className="cw-lib-tabs" role="group" aria-label={t("library.skills.filterLabel")}>
        {SOURCE_FILTERS.map((entry) => (
          <button
            key={entry}
            type="button"
            className={source === entry ? "cw-lib-tab cw-lib-tab-on" : "cw-lib-tab"}
            aria-pressed={source === entry}
            disabled={disabled}
            onClick={() => {
              setSelectedId(null);
              setItems([]);
              setNextCursor(null);
              setSource(entry);
            }}
          >
            {t(`library.skills.source.${entry}` as "library.skills.source.all")}
          </button>
        ))}
        <div className="cw-lib-tab-actions">
          <button type="button" onClick={refresh} disabled={disabled || loading}>
            {t("library.skills.refresh")}
          </button>
          <button type="button" onClick={() => openImport(null)} disabled={disabled || loading}>
            {t("library.skills.import")}
          </button>
        </div>
      </div>
      {error && (
        <p className="cw-skill-error" role="alert">
          {error}
        </p>
      )}
      {loading && !items.length && (
        <p role="status">{t("library.skills.loading")}</p>
      )}
      {!loading && !error && !items.length && (
        <p className="cw-lib-empty">{t("library.skills.empty")}</p>
      )}
      <div className="cw-skill-list">
        {items.map((item) => (
          <button
            key={item.id}
            type="button"
            className="cw-skill-row"
            data-skill-id={item.id}
            data-skill-name={item.name}
            disabled={disabled}
            onClick={() => setSelectedId(item.id)}
          >
            <span className="cw-skill-row-title">
              <strong>{localizedSkillText(item.contract, "displayName", locale, item.name)}</strong>
              <span>{t("library.skills.version", { version: item.version })}</span>
              <span className="cw-skill-badge">{skillSourceLabel(item.source, t)}</span>
              <span className="cw-skill-badge">{skillLayerLabel(item.layer, t)}</span>
              {item.readOnly && (
                <span className="cw-skill-badge">{t("library.skills.badge.readOnly")}</span>
              )}
              {item.scripts.length > 0 && (
                <span className="cw-skill-badge">{skillTrustLabel(item.scriptTrust, t)}</span>
              )}
              {item.shadowedSources.length > 0 && (
                <span className="cw-skill-badge">
                  {t("library.skills.badge.shadowed", {
                    sources: item.shadowedSources.map((value) => skillSourceLabel(value, t)).join(", "),
                  })}
                </span>
              )}
            </span>
            <span className="cw-skill-row-description">{localizedSkillText(item.contract, "description", locale, item.description)}</span>
          </button>
        ))}
      </div>
      {nextCursor && (
        <div className="cw-skill-actions">
          <button type="button" onClick={() => void fetchRows(nextCursor, true)} disabled={disabled || loading}>
            {t("library.skills.loadMore")}
          </button>
        </div>
      )}
    </div>
  );
}
