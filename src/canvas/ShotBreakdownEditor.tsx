import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";

import { errorMessage, json, request } from "../backend/api.ts";
import { creationClient, objectVersion } from "../backend/creationClient.ts";
import type { ModelConfig } from "../backend/rules.ts";
import type {
  AssetRef,
  ShotEdit,
  ShotBreakdownDocument,
} from "../contracts/generated.ts";
import { useT } from "../i18n/I18nProvider.tsx";
import { CanvasIcon } from "./CanvasIcon";
import { ShotBreakdownDetail } from "./ShotBreakdownDetail";
import { formatShotSeconds, validShotEdit } from "./shotDraft.ts";
import { EditorModal } from "./EditorModal";
import type { CanvasNode } from "./model";
import "./shot-breakdown-editor.css";

function sameEdit(a: ShotEdit, b: ShotEdit) {
  const aCuts = a.cuts ?? [], bCuts = b.cuts ?? [];
  return a.startPts === b.startPts && a.endPts === b.endPts && a.description === b.description &&
    !!a.joinPrevious === !!b.joinPrevious && aCuts.length === bCuts.length &&
    aCuts.every((cut, i) => cut.startPts === bCuts[i]!.startPts && cut.description === bCuts[i]!.description);
}

export function ShotBreakdownEditor({
  node,
  projectId,
  onClose,
}: {
  node: CanvasNode;
  projectId: string;
  onClose: () => void;
}) {
  const t = useT();
  const assetId = node.data.backendAssetId!;
  const path = `/creation/projects/${projectId}/assets/${assetId}/shot-breakdown`;
  const client = useMemo(() => creationClient(projectId), [projectId]);
  const subscribe = useCallback(
    (notify: () => void) => client.listen(notify),
    [client],
  );
  const readDocument = useCallback(
    () =>
      client.snapshot?.editorDocuments.find(
        (document): document is ShotBreakdownDocument =>
          document.kind === "shot_breakdown" &&
          document.data.source.assetId === assetId,
      ) ?? null,
    [client, assetId],
  );
  const savedDocument = useSyncExternalStore(subscribe, readDocument);
  const [pending, setPending] = useState<{
    base: ShotBreakdownDocument;
    data: ShotBreakdownDocument["data"];
  } | null>(null);
  const document = pending?.base ?? savedDocument;
  const draft = pending?.data ?? savedDocument?.data;
  const totalShots = savedDocument?.data.shots.length ?? 0;
  const missing =
    savedDocument?.data.shots.filter((shot) => !shot.frameSuggestion).length ?? 0;
  const [operation, setOperation] = useState<
    "analysis" | "suggestions" | "save" | "reload" | null
  >(null);
  const busy = operation !== null;
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const conflict =
    pending &&
    (pending.base.id !== savedDocument?.id ||
      pending.base.revision !== savedDocument.revision);
  const [models, setModels] = useState<ModelConfig[]>([]);
  const [modelConfigId, setModelConfigId] = useState("");
  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [videoSrc, setVideoSrc] = useState("");
  const [videoTime, setVideoTime] = useState(0);
  const [playbackOrigin, setPlaybackOrigin] = useState<number | null>(null);
  const video = useRef<HTMLVideoElement>(null);
  const representativePtsBeforePlaybackReady = useRef<number | null>(null);
  const mounted = useRef(true);

  const attachVideo = useCallback((element: HTMLVideoElement | null) => {
    video.current = element;
    if (!element) return;
    setVideoTime(0);
    if (typeof element.requestVideoFrameCallback !== "function") {
      setPlaybackOrigin(0);
      return;
    }
    setPlaybackOrigin(null);
    const callback = element.requestVideoFrameCallback((_, frame) => {
      setPlaybackOrigin(frame.mediaTime);
    });
    return () => {
      element.cancelVideoFrameCallback(callback);
      video.current = null;
    };
  }, []);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    request<ModelConfig[]>("/model-configs", { signal: controller.signal })
      .then((value) => {
        if (!controller.signal.aborted) setModels(value);
      })
      .catch(() => {
        if (!controller.signal.aborted) setModels([]);
      });
    return () => controller.abort();
  }, []);

  const timeScale = useMemo(
    () => (draft ? parseTimeBase(draft.timeBase) : null),
    [draft],
  );
  const agentModels = useMemo(
    () =>
      models.filter(
        (model) =>
          model.kind === "agent" &&
          (model.inputModalities ?? []).includes("image"),
      ),
    [models],
  );

  const sourceId = document?.data.source.assetId;
  useEffect(() => {
    if (!sourceId) {
      setVideoSrc("");
      return;
    }
    let active = true;
    client
      .mediaUrl(sourceId)
      .then((url) => {
        if (active) setVideoSrc(url);
      })
      .catch(() => {
        if (active) setVideoSrc("");
      });
    return () => {
      active = false;
    };
  }, [client, sourceId]);

  const selectedIndex = draft
    ? Math.max(
        0,
        draft.shots.findIndex((shot) => shot.id === selectedShotId),
      )
    : 0;
  const selectedShot = draft?.shots[selectedIndex] ?? null;
  const canSeek = !!videoSrc && playbackOrigin !== null && timeScale !== null;
  const playheadPts = canSeek ? Math.round((videoTime - playbackOrigin) / timeScale) : null;
  const readPlayhead = () => {
    if (!canSeek || !video.current) return null;
    video.current.pause();
    return Math.round((video.current.currentTime - playbackOrigin) / timeScale);
  };

  const runAnalysis = async (action: "analysis" | "suggestions") => {
    const fillMissing = action === "suggestions";
    if (busy || pending || (fillMissing && (!modelConfigId || !missing))) return;
    setOperation(action);
    setError("");
    setNotice("");
    try {
      let stopReason: string | null | undefined;
      const value = await request<ShotBreakdownDocument>(
        fillMissing ? `${path}/suggestions` : path,
        {
          ...json("POST", modelConfigId ? { modelConfigId } : {}),
          onResponseHeaders: (headers) => { stopReason = headers.get("X-OpenDirector-Shot-Stop"); },
        },
      );
      const total = value.data.shots.length;
      const described = value.data.shots.filter((shot) => shot.frameSuggestion).length;
      if (!mounted.current) return;
      const remaining = total - described;
      if (!modelConfigId) {
        setNotice(t("editors.shotBreakdown.notice.analyzed"));
      } else if (remaining === 0) {
        setNotice(t("editors.shotBreakdown.notice.suggestionsComplete"));
      } else {
        const reason = stopReason === "rate_limited" ? "editors.shotBreakdown.notice.rateLimited"
          : stopReason === "invalid_response" ? "editors.shotBreakdown.notice.invalidResponse"
          : stopReason === "model_error" ? "editors.shotBreakdown.notice.modelError" : null;
        if (reason) {
          setNotice(t("editors.shotBreakdown.notice.partial", { described, total }) + " " + t(reason));
        } else if (fillMissing && remaining >= missing) {
          setNotice(t("editors.shotBreakdown.notice.noProgress"));
        } else {
          setNotice(t("editors.shotBreakdown.notice.batchPartial", { described, total }));
        }
      }
    } catch (failure) {
      if (mounted.current)
        setError(t(fillMissing
          ? "editors.shotBreakdown.error.suggestions"
          : "editors.shotBreakdown.error.analyze", { reason: errorMessage(failure) }));
    }
    try {
      await client.refresh();
    } catch (failure) {
      if (mounted.current)
        setError((error) => error || t("editors.shotBreakdown.error.load", { reason: errorMessage(failure) }));
    } finally {
      if (mounted.current) setOperation(null);
    }
  };

  const reload = async () => {
    if (pending && !window.confirm(t("editors.shotBreakdown.discardReload"))) return;
    setOperation("reload");
    setError("");
    try {
      await client.refresh();
      if (!mounted.current) return;
      setPending(null);
      setNotice(
        readDocument()
          ? t("editors.shotBreakdown.notice.reloaded")
          : t("editors.shotBreakdown.notice.empty"),
      );
    } catch (failure) {
      if (mounted.current)
        setError(
          t("editors.shotBreakdown.error.load", {
            reason: errorMessage(failure),
          }),
        );
    } finally {
      if (mounted.current) setOperation(null);
    }
  };

  const editShot = (edit: ShotEdit) => {
    if (!document || !selectedShot || busy) return;
    setPending((current) => {
      const base = current?.base ?? document;
      const data = current?.data ?? base.data;
      const shots = data.shots.map((shot, i) => {
        if (shot.id !== selectedShot.id) return shot;
        const original = base.data.shots[i]!;
        return sameEdit(edit, original.edit) ? original : { ...shot, edit };
      });
      return shots.every((shot, i) => shot === base.data.shots[i])
        ? null : { base, data: { ...data, shots } };
    });
    setNotice("");
    setError("");
  };

  const seek = useCallback((pts: number) => {
    const element = video.current;
    const scale = timeScale;
    if (!element || !scale || playbackOrigin === null || !Number.isFinite(pts))
      return;
    const seconds = Math.max(0, playbackOrigin + pts * scale);
    element.currentTime = Number.isFinite(element.duration)
      ? Math.min(seconds, element.duration)
      : seconds;
    element.pause();
  }, [timeScale, playbackOrigin]);

  useEffect(() => {
    if (canSeek && representativePtsBeforePlaybackReady.current !== null) {
      seek(representativePtsBeforePlaybackReady.current);
      representativePtsBeforePlaybackReady.current = null;
    }
  }, [canSeek, seek]);

  const invalidShot = draft?.shots.findIndex(
    (shot) => !validShotEdit(shot.edit, draft.durationPts),
  ) ?? -1;

  const save = async () => {
    if (!pending || !draft || !document || busy) return;
    if (invalidShot !== -1) {
      setError(t("editors.shotBreakdown.error.interval", { number: invalidShot + 1 }));
      return;
    }
    setOperation("save");
    setError("");
    setNotice("");
    try {
      await client.command(
        "editor.save",
        { document: { ...document, data: draft } },
        [objectVersion("editor_document", document)],
      );
      if (!mounted.current) return;
      setPending(null);
      setNotice("");
    } catch (failure) {
      if (!mounted.current) return;
      setError(
        t("editors.shotBreakdown.error.save", {
          reason: errorMessage(failure),
        }),
      );
    } finally {
      if (mounted.current) setOperation(null);
    }
  };

  const close = () => {
    if (busy) return;
    if (pending && !window.confirm(t("editors.shotBreakdown.discardClose"))) return;
    onClose();
  };

  const modelPicker = (
    <label className="cw-domain-field">
      <span>{t(document
        ? "editors.shotBreakdown.model.aria"
        : "editors.shotBreakdown.model.label")}</span>
      <select
        aria-label={t("editors.shotBreakdown.model.aria")}
        value={modelConfigId}
        disabled={busy || !agentModels.length}
        onChange={(event) => {
          setModelConfigId(event.target.value);
          setError("");
        }}
      >
        <option value="">
          {t(document
            ? "editors.shotBreakdown.model.choose"
            : "editors.shotBreakdown.model.detectionOnly")}
        </option>
        {agentModels.map((model) => (
          <option key={model.id} value={model.id}>
            {model.modelId}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <EditorModal
      title={t("editors.shotBreakdown.title", { title: node.data.title })}
      subtitle={t("editors.shotBreakdown.subtitle")}
      onClose={close}
      onApply={document ? () => void save() : undefined}
      applyLabel={t("editors.shotBreakdown.save")}
      applyStatus={document && (
        <span className="cw-shot-breakdown-save-state" data-dirty={!!pending} role="status">
          {t(operation === "save" ? "editors.shotBreakdown.notice.saving"
            : pending ? "editors.shotBreakdown.notice.draft" : "editors.shotBreakdown.notice.saved")}
        </span>
      )}
      disabled={busy || !pending}
      error={error}
      className="cw-shot-breakdown-dialog"
      actions={
        document ? (
          <button
            type="button"
            aria-label={t("editors.shotBreakdown.reloadAria")}
            disabled={busy}
            onClick={() => void reload()}
          >
            <CanvasIcon name="rotate" size={14} />
            {t("editors.shotBreakdown.reload")}
          </button>
        ) : undefined
      }
    >
      <div className="cw-shot-breakdown">
        {!document || !draft ? (
          <section
            className="cw-shot-breakdown-start"
            aria-label={t("editors.shotBreakdown.startAria")}
          >
            <CanvasIcon name="clapperboard" size={34} />
            <h3>{t("editors.shotBreakdown.empty.title")}</h3>
            <p>{t("editors.shotBreakdown.empty.body")}</p>
            {modelPicker}
            <p className="cw-domain-note">
              {modelConfigId
                ? t("editors.shotBreakdown.model.selectedHint")
                : t("editors.shotBreakdown.model.defaultHint")}
            </p>
            <button
              type="button"
              className="cw-domain-primary"
              aria-label={t("editors.shotBreakdown.analyzeAria")}
              disabled={busy}
              onClick={() => void runAnalysis("analysis")}
            >
              <CanvasIcon name="clapperboard" size={16} />
              {busy
                ? t("editors.shotBreakdown.analyzing")
                : t("editors.shotBreakdown.analyze")}
            </button>
          </section>
        ) : (
          <>
            <div className="cw-shot-breakdown-summary">
              <span className="cw-shot-breakdown-badge is-detected">
                {t("editors.shotBreakdown.badge.detected")}
              </span>
              <span>
                {t("editors.shotBreakdown.summary.shots", {
                  count: draft.shots.length,
                })}
              </span>
              <span>
                {t("editors.shotBreakdown.summary.draftShots", {
                  count: draft.shots.reduce((n, { edit }) => n + (edit.joinPrevious ? 0 : 1) + (edit.cuts?.length ?? 0), 0),
                })}
              </span>
              <span>
                {t("editors.shotBreakdown.summary.duration")} ·{" "}
                {String(draft.durationPts)} ·{" "}
                {formatShotSeconds(draft.durationPts, timeScale)}
              </span>
              <span>
                {t("editors.shotBreakdown.summary.timeBase")} · {draft.timeBase}
              </span>
              <span>
                {t(missing
                  ? "editors.shotBreakdown.summary.suggestionsMissing"
                  : "editors.shotBreakdown.summary.suggestionsComplete", {
                  described: totalShots - missing, total: totalShots, missing,
                })}
              </span>
            </div>
            {missing > 0 && (
              <div className="cw-shot-breakdown-suggestions">
                {agentModels.length > 0 && (
                  <div className="cw-domain-row">
                    {modelPicker}
                    <button
                      type="button"
                      disabled={busy || !!pending || !modelConfigId}
                      onClick={() => void runAnalysis("suggestions")}
                    >
                      {t(operation === "suggestions" || operation === "analysis"
                        ? "editors.shotBreakdown.suggestion.filling"
                        : "editors.shotBreakdown.suggestion.fill")}
                    </button>
                  </div>
                )}
                <p className="cw-domain-note">
                  {t(!agentModels.length
                    ? "editors.shotBreakdown.model.configure"
                    : pending
                      ? "editors.shotBreakdown.suggestion.saveFirst"
                      : "editors.shotBreakdown.suggestion.batchHint")}
                </p>
              </div>
            )}
            {notice && (
              <p className="cw-shot-breakdown-notice" role="status">
                {notice}
              </p>
            )}
            {conflict && (
              <p className="cw-shot-breakdown-conflict" role="alert">
                {t("editors.shotBreakdown.conflict")}
              </p>
            )}
            <div className="cw-shot-breakdown-layout">
              <div className="cw-shot-breakdown-player">
                {videoSrc ? (
                  <video
                    key={videoSrc}
                    ref={attachVideo}
                    src={videoSrc}
                    controls
                    preload="auto"
                    playsInline
                    aria-label={t("editors.shotBreakdown.videoAria")}
                    onTimeUpdate={(event) =>
                      setVideoTime(event.currentTarget.currentTime)
                    }
                    onSeeked={(event) =>
                      setVideoTime(event.currentTarget.currentTime)
                    }
                  />
                ) : (
                  <div className="cw-shot-breakdown-video-empty">
                    <CanvasIcon name="video" size={28} />
                    <span>{t("editors.shotBreakdown.videoUnavailable")}</span>
                  </div>
                )}
                <p className="cw-shot-breakdown-playhead">
                  {t("editors.shotBreakdown.playhead", {
                    seconds: Math.max(0, videoTime - (playbackOrigin ?? 0)).toFixed(3),
                  })}
                </p>
              </div>
              <ol
                className="cw-shot-breakdown-list"
                aria-label={t("editors.shotBreakdown.listAria")}
              >
                {draft.shots.map((shot, index) => (
                  <li key={shot.id}>
                    <button
                      type="button"
                      className={`cw-shot-breakdown-card${shot.id === selectedShot?.id ? " is-selected" : ""}`}
                      aria-pressed={shot.id === selectedShot?.id}
                      aria-label={t("editors.shotBreakdown.shotAria", {
                        number: index + 1,
                      })}
                      onClick={() => {
                        if (shot.id === selectedShot?.id) return;
                        if (canSeek) seek(shot.measured.representativePts);
                        else representativePtsBeforePlaybackReady.current = shot.measured.representativePts;
                        setSelectedShotId(shot.id);
                      }}
                    >
                      <RepresentativeThumbnail
                        projectId={projectId}
                        asset={shot.measured.representative}
                        label={t("editors.shotBreakdown.representativeAria", {
                          number: index + 1,
                        })}
                      />
                      <span className="cw-shot-breakdown-card-text">
                        <strong>
                          {t("editors.shotBreakdown.shotNumber", {
                            number: index + 1,
                          })}
                        </strong>
                        <small>
                          {String(shot.measured.startPts)} –{" "}
                          {String(shot.measured.endPts)} ·{" "}
                          {formatShotSeconds(shot.measured.startPts, timeScale)} –{" "}
                          {formatShotSeconds(shot.measured.endPts, timeScale)}
                        </small>
                        <span className="cw-shot-breakdown-card-tags">
                          <span className="cw-shot-breakdown-badge is-detected">
                            {t("editors.shotBreakdown.badge.detected")}
                          </span>
                          {shot.frameSuggestion && (
                            <span className="cw-shot-breakdown-badge is-model">
                              {t("editors.shotBreakdown.badge.model")}
                            </span>
                          )}
                          {shot.edit.joinPrevious && (
                            <span className="cw-shot-breakdown-badge is-draft">
                              {t("editors.shotBreakdown.badge.joined")}
                            </span>
                          )}
                        </span>
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
            </div>
            {selectedShot && (
              <ShotBreakdownDetail key={selectedShot.id} shots={draft.shots} index={selectedIndex}
                durationPts={draft.durationPts} timeScale={timeScale} busy={busy}
                playheadPts={playheadPts} readPlayhead={readPlayhead} onSeek={seek} onEdit={editShot} />
            )}
          </>
        )}
      </div>
    </EditorModal>
  );
}

function parseTimeBase(value: string): number | null {
  const match = /^\s*(\d+)\s*\/\s*(\d+)\s*$/.exec(value);
  if (!match) return null;
  const numerator = Number(match[1]);
  const denominator = Number(match[2]);
  if (
    !Number.isFinite(numerator) ||
    !Number.isFinite(denominator) ||
    numerator <= 0 ||
    denominator <= 0
  )
    return null;
  return numerator / denominator;
}

function RepresentativeThumbnail({
  projectId,
  asset,
  label,
}: {
  projectId: string;
  asset: AssetRef;
  label: string;
}) {
  const [src, setSrc] = useState("");
  useEffect(() => {
    let active = true;
    creationClient(projectId)
      .mediaUrl(asset.assetId)
      .then((url) => {
        if (active) setSrc(url);
      })
      .catch(() => {
        if (active) setSrc("");
      });
    return () => {
      active = false;
    };
  }, [projectId, asset.assetId, asset.revision]);
  return src ? (
    <img src={src} alt={label} draggable={false} />
  ) : (
    <span className="cw-shot-breakdown-thumb-empty" aria-label={label}>
      <CanvasIcon name="image" size={18} />
    </span>
  );
}
