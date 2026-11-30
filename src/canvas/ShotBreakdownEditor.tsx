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
  BreakdownShot,
  ShotBreakdownDocument,
} from "../contracts/generated.ts";
import { useT } from "../i18n/I18nProvider.tsx";
import { CanvasIcon } from "./CanvasIcon";
import { EditorModal } from "./EditorModal";
import type { CanvasNode } from "./model";
import "./shot-breakdown-editor.css";

function validInterval(
  { startPts, endPts }: BreakdownShot["edit"],
  durationPts: number,
) {
  return (
    Number.isInteger(startPts) &&
    Number.isInteger(endPts) &&
    startPts >= 0 &&
    endPts > startPts &&
    endPts <= durationPts
  );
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
  const previousShot = draft?.shots[selectedIndex - 1];
  const joinsPrevious = selectedShot?.edit.joinPrevious === true;
  const nextJoins = draft?.shots[selectedIndex + 1]?.edit.joinPrevious === true;
  const canJoinPrevious =
    draft != null &&
    selectedShot != null &&
    previousShot != null &&
    validInterval(previousShot.edit, draft.durationPts) &&
    validInterval(selectedShot.edit, draft.durationPts) &&
    previousShot.edit.endPts === selectedShot.edit.startPts;
  let firstJoined = selectedIndex;
  let lastJoined = selectedIndex;
  while (draft?.shots[firstJoined]?.edit.joinPrevious) firstJoined--;
  while (draft?.shots[lastJoined + 1]?.edit.joinPrevious) lastJoined++;
  const canSeek = !!videoSrc && playbackOrigin !== null && timeScale !== null;
  const canSeekDraft =
    canSeek && selectedShot != null && draft != null &&
    validInterval(selectedShot.edit, draft.durationPts);

  const runAnalysis = async (action: "analysis" | "suggestions") => {
    const fillMissing = action === "suggestions";
    if (busy || pending || (fillMissing && (!modelConfigId || !missing))) return;
    setOperation(action);
    setError("");
    setNotice("");
    try {
      const value = await request<ShotBreakdownDocument>(
        fillMissing ? `${path}/suggestions` : path,
        json("POST", modelConfigId ? { modelConfigId } : {}),
      );
      const total = value.data.shots.length;
      const described = value.data.shots.filter((shot) => shot.frameSuggestion).length;
      if (!mounted.current) return;
      if (fillMissing) {
        const remaining = total - described;
        if (remaining === 0) {
          setNotice(t("editors.shotBreakdown.notice.suggestionsComplete"));
        } else if (remaining >= missing) {
          setNotice(t("editors.shotBreakdown.notice.noProgress"));
        } else {
          setNotice(t("editors.shotBreakdown.notice.batchPartial", { described, total }));
        }
      } else if (modelConfigId && described < total) {
        setNotice(t("editors.shotBreakdown.notice.partial", { described, total }));
      } else {
        setNotice(t("editors.shotBreakdown.notice.analyzed"));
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

  const editShot = (patch: (shot: BreakdownShot) => BreakdownShot) => {
    if (!document || !draft || !selectedShot) return;
    setPending((current) => {
      const data = current?.data ?? draft;
      return {
        base: current?.base ?? document,
        data: {
          ...data,
          shots: data.shots.map((shot) =>
            shot.id === selectedShot.id ? patch(shot) : shot,
          ),
        },
      };
    });
    setNotice(t("editors.shotBreakdown.notice.draft"));
    setError("");
  };

  const editRange = (value: string): number =>
    value.trim() === "" ? Number.NaN : Number(value);

  const seek = (pts: number) => {
    const element = video.current;
    const scale = timeScale;
    if (!element || !scale || playbackOrigin === null || !Number.isFinite(pts))
      return;
    const seconds = Math.max(0, playbackOrigin + pts * scale);
    element.currentTime = Number.isFinite(element.duration)
      ? Math.min(seconds, element.duration)
      : seconds;
    element.pause();
  };

  const invalidShot = draft?.shots.findIndex(
    (shot) => !validInterval(shot.edit, draft.durationPts),
  ) ?? -1;

  const save = async () => {
    if (!draft || !document || busy) return;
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
      setNotice(t("editors.shotBreakdown.notice.saved"));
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
      disabled={busy || !document}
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
                  count: draft.shots.filter((shot) => !shot.edit.joinPrevious).length,
                })}
              </span>
              <span>
                {t("editors.shotBreakdown.summary.duration")} ·{" "}
                {formatPts(draft.durationPts)} ·{" "}
                {formatSeconds(draft.durationPts, timeScale)}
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
                      onClick={() => setSelectedShotId(shot.id)}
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
                          {formatPts(shot.measured.startPts)} –{" "}
                          {formatPts(shot.measured.endPts)} ·{" "}
                          {formatSeconds(shot.measured.startPts, timeScale)} –{" "}
                          {formatSeconds(shot.measured.endPts, timeScale)}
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
            {selectedShot && draft && (
              <section
                className="cw-shot-breakdown-detail"
                aria-label={t("editors.shotBreakdown.detailAria", {
                  number: selectedIndex + 1,
                })}
              >
                <div className="cw-shot-breakdown-detail-head">
                  <h3>
                    {t("editors.shotBreakdown.shotNumber", {
                      number: selectedIndex + 1,
                    })}
                  </h3>
                  <span>{t("editors.shotBreakdown.detailHint")}</span>
                </div>
                <div className="cw-shot-breakdown-columns">
                  <div className="cw-shot-breakdown-block">
                    <h4>
                      <span className="cw-shot-breakdown-badge is-detected">
                        {t("editors.shotBreakdown.badge.detected")}
                      </span>
                      {t("editors.shotBreakdown.measured.title")}
                    </h4>
                    <dl>
                      <div>
                        <dt>{t("editors.shotBreakdown.measured.start")}</dt>
                        <dd>
                          {formatSeconds(
                            selectedShot.measured.startPts,
                            timeScale,
                          )}{" "}
                          · PTS {formatPts(selectedShot.measured.startPts)}
                        </dd>
                      </div>
                      <div>
                        <dt>{t("editors.shotBreakdown.measured.end")}</dt>
                        <dd>
                          {formatSeconds(
                            selectedShot.measured.endPts,
                            timeScale,
                          )}{" "}
                          · PTS {formatPts(selectedShot.measured.endPts)}
                        </dd>
                      </div>
                      <div>
                        <dt>
                          {t("editors.shotBreakdown.measured.representative")}
                        </dt>
                        <dd>
                          {formatSeconds(
                            selectedShot.measured.representativePts,
                            timeScale,
                          )}{" "}
                          · PTS{" "}
                          {formatPts(selectedShot.measured.representativePts)}
                        </dd>
                      </div>
                    </dl>
                    <div className="cw-domain-row">
                      <button
                        type="button"
                        aria-label={t(
                          "editors.shotBreakdown.locate.measuredStartAria",
                        )}
                        disabled={!canSeek}
                        onClick={() => seek(selectedShot.measured.startPts)}
                      >
                        <CanvasIcon name="clock" size={14} />
                        {t("editors.shotBreakdown.locate.measuredStart")}
                      </button>
                      <button
                        type="button"
                        aria-label={t(
                          "editors.shotBreakdown.locate.measuredEndAria",
                        )}
                        disabled={!canSeek}
                        onClick={() => seek(selectedShot.measured.endPts)}
                      >
                        <CanvasIcon name="clock" size={14} />
                        {t("editors.shotBreakdown.locate.measuredEnd")}
                      </button>
                      <button
                        type="button"
                        aria-label={t(
                          "editors.shotBreakdown.locate.representativeAria",
                        )}
                        disabled={!canSeek}
                        onClick={() =>
                          seek(selectedShot.measured.representativePts)
                        }
                      >
                        <CanvasIcon name="image" size={14} />
                        {t("editors.shotBreakdown.locate.representative")}
                      </button>
                    </div>
                  </div>
                  {selectedShot.frameSuggestion ? (
                    <div className="cw-shot-breakdown-block is-model">
                      <h4>
                        <span className="cw-shot-breakdown-badge is-model">
                          {t("editors.shotBreakdown.badge.model")}
                        </span>
                        {t("editors.shotBreakdown.suggestion.title", {
                          model: selectedShot.frameSuggestion.modelId,
                        })}
                      </h4>
                      <p className="cw-domain-note">
                        {t("editors.shotBreakdown.suggestion.note")}
                      </p>
                      <dl>
                        <div>
                          <dt>
                            {t("editors.shotBreakdown.suggestion.subject")}
                          </dt>
                          <dd>{selectedShot.frameSuggestion.subject}</dd>
                        </div>
                        <div>
                          <dt>{t("editors.shotBreakdown.suggestion.scene")}</dt>
                          <dd>{selectedShot.frameSuggestion.scene}</dd>
                        </div>
                        <div>
                          <dt>
                            {t("editors.shotBreakdown.suggestion.framing")}
                          </dt>
                          <dd>{selectedShot.frameSuggestion.framing}</dd>
                        </div>
                      </dl>
                    </div>
                  ) : (
                    <div className="cw-shot-breakdown-block is-muted">
                      <h4>
                        {t("editors.shotBreakdown.suggestion.titleEmpty")}
                      </h4>
                      <p className="cw-domain-note">
                        {t("editors.shotBreakdown.suggestion.empty")}
                      </p>
                    </div>
                  )}
                  <div className="cw-shot-breakdown-block is-draft">
                    <h4>
                      <span className="cw-shot-breakdown-badge is-draft">
                        {t("editors.shotBreakdown.badge.draft")}
                      </span>
                      {t("editors.shotBreakdown.edit.title")}
                    </h4>
                    {firstJoined !== lastJoined && (
                      <p className="cw-domain-note">
                        {t("editors.shotBreakdown.edit.joinedRange", {
                          first: firstJoined + 1,
                          last: lastJoined + 1,
                          start: formatSeconds(draft.shots[firstJoined]!.edit.startPts, timeScale),
                          end: formatSeconds(draft.shots[lastJoined]!.edit.endPts, timeScale),
                        })}
                      </p>
                    )}
                    {previousShot && (
                      <div className="cw-domain-row">
                        <button
                          type="button"
                          disabled={busy || (!joinsPrevious && !canJoinPrevious)}
                          onClick={() =>
                            editShot((shot) => ({
                              ...shot,
                              edit: { ...shot.edit, joinPrevious: !joinsPrevious },
                            }))
                          }
                        >
                          {t(joinsPrevious
                            ? "editors.shotBreakdown.edit.restoreCut"
                            : "editors.shotBreakdown.edit.joinPrevious")}
                        </button>
                        {!joinsPrevious && !canJoinPrevious && (
                          <small>{t("editors.shotBreakdown.edit.joinHint")}</small>
                        )}
                      </div>
                    )}
                    <label className="cw-domain-field">
                      <span>{t("editors.shotBreakdown.edit.start")}</span>
                      <input
                        type="number"
                        disabled={busy || joinsPrevious}
                        aria-label={t("editors.shotBreakdown.edit.startAria", {
                          number: selectedIndex + 1,
                        })}
                        value={
                          Number.isFinite(selectedShot.edit.startPts)
                            ? selectedShot.edit.startPts
                            : ""
                        }
                        step={1}
                        onChange={(event) =>
                          editShot((shot) => ({
                            ...shot,
                            edit: {
                              ...shot.edit,
                              startPts: editRange(event.target.value),
                            },
                          }))
                        }
                      />
                      <small>
                        {formatSeconds(selectedShot.edit.startPts, timeScale)}
                      </small>
                    </label>
                    <label className="cw-domain-field">
                      <span>{t("editors.shotBreakdown.edit.end")}</span>
                      <input
                        type="number"
                        disabled={busy || nextJoins}
                        aria-label={t("editors.shotBreakdown.edit.endAria", {
                          number: selectedIndex + 1,
                        })}
                        value={
                          Number.isFinite(selectedShot.edit.endPts)
                            ? selectedShot.edit.endPts
                            : ""
                        }
                        step={1}
                        onChange={(event) =>
                          editShot((shot) => ({
                            ...shot,
                            edit: {
                              ...shot.edit,
                              endPts: editRange(event.target.value),
                            },
                          }))
                        }
                      />
                      <small>
                        {formatSeconds(selectedShot.edit.endPts, timeScale)}
                      </small>
                    </label>
                    <label className="cw-domain-field">
                      <span>{t("editors.shotBreakdown.edit.description")}</span>
                      <textarea
                        disabled={busy}
                        maxLength={2000}
                        aria-label={t(
                          "editors.shotBreakdown.edit.descriptionAria",
                          { number: selectedIndex + 1 },
                        )}
                        rows={3}
                        value={selectedShot.edit.description}
                        onChange={(event) =>
                          editShot((shot) => ({
                            ...shot,
                            edit: {
                              ...shot.edit,
                              description: event.target.value,
                            },
                          }))
                        }
                      />
                    </label>
                    <div className="cw-domain-row">
                      <button
                        type="button"
                        aria-label={t(
                          "editors.shotBreakdown.locate.editStartAria",
                        )}
                        disabled={!canSeekDraft}
                        onClick={() => seek(selectedShot.edit.startPts)}
                      >
                        <CanvasIcon name="clock" size={14} />
                        {t("editors.shotBreakdown.locate.editStart")}
                      </button>
                      <button
                        type="button"
                        aria-label={t(
                          "editors.shotBreakdown.locate.editEndAria",
                        )}
                        disabled={!canSeekDraft}
                        onClick={() => seek(selectedShot.edit.endPts)}
                      >
                        <CanvasIcon name="clock" size={14} />
                        {t("editors.shotBreakdown.locate.editEnd")}
                      </button>
                      <button
                        type="button"
                        aria-label={t("editors.shotBreakdown.edit.resetAria")}
                        disabled={busy || joinsPrevious || nextJoins}
                        onClick={() =>
                          editShot((shot) => ({
                            ...shot,
                            edit: {
                              ...shot.edit,
                              startPts: shot.measured.startPts,
                              endPts: shot.measured.endPts,
                            },
                          }))
                        }
                      >
                        <CanvasIcon name="rotate" size={14} />
                        {t("editors.shotBreakdown.edit.reset")}
                      </button>
                    </div>
                    <p className="cw-domain-note">
                      {t("editors.shotBreakdown.edit.note")}
                    </p>
                  </div>
                </div>
                <div className="cw-domain-field cw-shot-breakdown-duration">
                  <span>{t("editors.shotBreakdown.durationLabel")}</span>
                  <output aria-label={t("editors.shotBreakdown.durationAria")}>
                    PTS {formatPts(draft.durationPts)} ·{" "}
                    {formatSeconds(draft.durationPts, timeScale)}
                  </output>
                </div>
              </section>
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

function formatSeconds(pts: number, scale: number | null): string {
  if (!scale || !Number.isFinite(pts)) return "—";
  return `${(pts * scale).toFixed(3)} s`;
}

function formatPts(pts: number): string {
  return Number.isFinite(pts) ? String(pts) : "—";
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
