import type { useStagePlayback } from "./useStagePlayback";
import { captureStagePreviewFrame, type LocalStageDocument, type StageTransition } from "./stageDocument";
import { StageCameraMoveTrack } from "./StageCameraMoveTrack";
import type { useStageLayout } from "./useStageLayout";
import type { useStageMovement } from "./useStageMovement";
import { Fragment, useId, useEffect, useMemo, useRef, useState } from "react";
import { ControlSlider } from "../canvas/ControlSlider";
import type { DirectorStagePreviewMode } from "./directorStageViewState";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import {
  projectStageTimeline, stageTimelineIntervals, stageTimelineIntervalTransition,
  stageTimelineRuler, stageTimeToFrame, stageTimelineKeyframeTarget, stageTimelineTimeAtX,
  addStageTimelineKeyframeAt, removeStageTimelineKeyframe, setStageTimelineIntervalTransition,
  type StageTimelineChannel, type StageTimelineTrack, type StageTimelineIntervalTarget,
  type StageTimelineKeyframeAddTarget,
} from "./stageTimeline.ts";
import { StageStoryboardChooser } from "./StageStoryboardChooser.tsx";
import { StageStoryboardTrack } from "./StageStoryboardTrack.tsx";
import type { StageDraftController } from "./stageDraftController";
import type { StoryboardTimeline } from "./useStoryboardSession";
import type { StageEdit } from "./stageEditorTypes";

const DEFAULT_BEZIER_CONTROL_POINTS: [number, number, number, number] = [0.333, 0.333, 0.667, 0.667];
const channelLabels: Record<StageTimelineChannel, MessageKey> = {
  position: "editors.stage.ui.trackPosition",
  rotation: "editors.stage.ui.trackRotation",
  scale: "editors.stage.ui.trackScale",
  motion: "editors.stage.ui.trackMotion",
  target: "editors.stage.ui.trackTarget",
  roll: "editors.stage.ui.trackRoll",
  focalLength: "editors.stage.ui.trackFocalLength",
};

const tooltip = (title: string) => ({ title, "aria-label": title });

type Selection =
  | { kind: "point"; trackId: string; pointId: string }
  | { kind: "interval"; trackId: string; id: string; startPointId: string; endPointId: string;
      anchorLeft: number; anchorBottom: number };

function StageTransitionGraph({ transition }: { transition: StageTransition }) {
  const [x1, y1, x2, y2] =
    transition.kind === "bezier" ? transition.controlPoints : DEFAULT_BEZIER_CONTROL_POINTS;
  const size = 248;
  const inset = 8;
  const span = size - inset * 2;
  const point = (x: number, y: number) => `${inset + x * span},${inset + (1 - y) * span}`;
  return (
    <svg className="cw-stage-transition-graph" viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
      {[0, 0.25, 0.5, 0.75, 1].map((value) => (
        <Fragment key={value}>
          <line x1={inset + value * span} y1={inset} x2={inset + value * span} y2={size - inset} />
          <line x1={inset} y1={inset + value * span} x2={size - inset} y2={inset + value * span} />
        </Fragment>
      ))}
      {transition.kind === "bezier" && (
        <g className="cw-stage-transition-handles">
          <line x1={inset} y1={size - inset} x2={inset + x1 * span} y2={inset + (1 - y1) * span} />
          <line x1={size - inset} y1={inset} x2={inset + x2 * span} y2={inset + (1 - y2) * span} />
          <circle cx={inset + x1 * span} cy={inset + (1 - y1) * span} r="3" />
          <circle cx={inset + x2 * span} cy={inset + (1 - y2) * span} r="3" />
        </g>
      )}
      <path
        className="cw-stage-transition-curve"
        d={`M ${point(0, 0)} C ${point(x1, y1)} ${point(x2, y2)} ${point(1, 1)}`}
      />
      <circle className="cw-stage-transition-endpoint" cx={inset} cy={size - inset} r="3" />
      <circle className="cw-stage-transition-endpoint" cx={size - inset} cy={inset} r="3" />
      <text x="4" y={size - 2}>
        0.00
      </text>
      <text x="3" y="10">
        1.00
      </text>
    </svg>
  );
}

export function stageTimelineActions(
  edit: StageEdit,
  draft: Pick<StageDraftController, "previewSource">,
  getTime: () => number,
) {
  return {
    addKeyframe: (target: StageTimelineKeyframeAddTarget) =>
      edit((current) => addStageTimelineKeyframeAt(current, target, getTime())),
    removeKeyframe: (target: StageTimelineKeyframeAddTarget, pointId: string) =>
      edit((current) => removeStageTimelineKeyframe(current, { ...target, pointId })),
    captureKeyframe: () =>
      edit((current) => captureStagePreviewFrame(current, draft.previewSource, getTime())),
    setTransition: (target: StageTimelineIntervalTarget, value: StageTransition) =>
      edit((current) => setStageTimelineIntervalTransition(current, target, value)),
  };
}

type Props = {
  stage: LocalStageDocument;
  previewMode: DirectorStagePreviewMode;
  movement: ReturnType<typeof useStageMovement>["timeline"];
  transport: ReturnType<typeof useStagePlayback>["transport"];
  actions: ReturnType<typeof stageTimelineActions>;
  layoutResizer: ReturnType<typeof useStageLayout>;
  ready: boolean;
  durationNotice: string;
  storyboard: StoryboardTimeline;
};
export function useStageTimeline({
  stage,
  previewMode,
  movement,
  transport: { time, playing, togglePlayback, setPlayhead },
  actions,
  layoutResizer,
  ready,
  durationNotice,
  storyboard,
}: Props) {
  const { t } = useI18n();
  const [expandedTimelineGroups, setExpandedTimelineGroups] = useState<Record<string, boolean>>({});
  const [durationInput, setDurationInput] = useState<string | null>(null);
  const storyboardAddRef = useRef<HTMLButtonElement | null>(null);
  const storyboardChooserId = useId();
  const storyboardReasonId = useId();
  const [selection, select] = useState<Selection | null>(null);
  const selectedTimelineInterval = selection?.kind === "interval" ? selection : null;
  const timelineRulerDrag = useRef<number | null>(null);
  const timeline = useMemo(() => projectStageTimeline(stage), [stage]);
  const storyboardTrackShown = previewMode === "dynamic" && (expandedTimelineGroups.shots ?? true);
  useEffect(() => {
    if (!storyboardTrackShown) storyboard.closeChooser();
  }, [storyboardTrackShown]);
  const timelineDuration = Math.max(stage.duration, Number.EPSILON);
  const timelineRuler = useMemo(() => stageTimelineRuler(timelineDuration), [timelineDuration]);
  const timelineTime = movement.preview?.time ?? time;
  const timelineProgress = timelineTime / timelineDuration;
  const timelineTrackLabel = (track: StageTimelineTrack): string =>
    track.kind === "shots"
      ? t("editors.stage.ui.trackShots")
      : `${track.name} · ${t(channelLabels[track.channel])}`;
  const isLocked = (track: StageTimelineTrack) => track.kind === "object-channel" &&
    stage.objects.find(item => item.id === track.sourceId)?.locked;
  const toggleTimelineGroup = (groupId: string): void => {
    setExpandedTimelineGroups((current) => ({ ...current, [groupId]: !(current[groupId] ?? true) }));
  };
  const setPlayheadFromTimelineX = (clientX: number, scale: HTMLElement) =>
    setPlayhead(stageTimelineTimeAtX(clientX, scale.getBoundingClientRect(), stage.duration));
  const selectedIntervalTrack = selectedTimelineInterval
    ? timeline.tracks.find((track) => track.id === selectedTimelineInterval.trackId)
    : undefined;
  const selectedInterval =
    selectedIntervalTrack && selectedTimelineInterval
      ? stageTimelineIntervals(selectedIntervalTrack).find(
          (interval) =>
            interval.id === selectedTimelineInterval.id &&
            interval.start.id === selectedTimelineInterval.startPointId &&
            interval.end.id === selectedTimelineInterval.endPointId,
        )
      : undefined;
  const target = selectedIntervalTrack && !isLocked(selectedIntervalTrack)
    ? stageTimelineKeyframeTarget(selectedIntervalTrack) : undefined;
  const selectedIntervalTarget = target && selectedInterval && {
    ...target, startPointId: selectedInterval.start.id, endPointId: selectedInterval.end.id,
  };
  const selectedTransition = selectedIntervalTarget
    ? stageTimelineIntervalTransition(stage, selectedIntervalTarget)
    : undefined;
  const setSelectedTransition = (value: StageTransition) => {
    if (!selectedIntervalTarget) return;
    actions.setTransition(selectedIntervalTarget, value);
  };
  return previewMode === "dynamic" ? (
    <footer className="cw-stage-bottom">
      {layoutResizer("timeline", "editors.stage.ui.timelineHeightAria")}
      <div className="cw-stage-timeline-shell">
        <div className="cw-stage-transport">
          <strong className="cw-stage-timeline-title">
            <span aria-hidden="true">▦</span>
            {t("editors.stage.ui.timelineTitle")}
          </strong>
          {!movement.preview && (
            <button
              className="cw-stage-transport-play"
              disabled={!ready}
              {...tooltip(playing ? t("editors.stage.ui.pause") : t("editors.stage.ui.playAction"))}
              onClick={togglePlayback}
            >
              <span aria-hidden="true">{playing ? "Ⅱ" : "▶"}</span>
            </button>
          )}
          <output>
            {t("editors.stage.ui.time", {
              time: timelineTime.toFixed(2),
              duration: stage.duration.toFixed(2),
            })}
          </output>
          <span className="cw-stage-transport-spacer" />
          <span className="cw-stage-transport-meta">
            {t("timeline.player.fps")} <b>{stage.fps}</b>
            <span className="cw-stage-unit">{t("editors.stage.ui.unit.fps")}</span>
          </span>
          <label className="cw-stage-duration-control">
            {t("editors.stage.ui.totalDuration")}
            <input
              aria-label={t("editors.stage.ui.stageDurationAria")}
              type="number"
              min={0.001}
              step="any"
              disabled={!storyboard.canChangeShots}
              value={durationInput ?? stage.duration}
              onChange={(event) => setDurationInput(event.target.value)}
              onBlur={(event) => {
                const duration = event.currentTarget.valueAsNumber;
                setDurationInput(null);
                storyboard.setDuration(duration);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") event.currentTarget.blur();
              }}
            />
            <span className="cw-stage-unit">{t("editors.stage.ui.unit.seconds")}</span>
          </label>
          {durationNotice && <output role="status">{durationNotice}</output>}
          <button
            className="cw-stage-record-keyframe" onClick={actions.captureKeyframe} disabled={!ready}
            {...tooltip(t("editors.stage.ui.recordKeyframe"))}
          >
            <span aria-hidden="true">◆</span>
          </button>
        </div>
        {!movement.preview && (
          <ControlSlider
            className="cw-stage-playhead-slider"
            aria-label={t("editors.stage.ui.playheadAria")}
            min={0}
            max={stage.duration}
            step={1 / stage.fps}
            value={Math.min(time, stage.duration)}
            onChange={(event) => {
              setPlayhead(Number(event.target.value));
            }}
          />
        )}
        <section
          className="cw-stage-track-surface"
          aria-label={t("editors.stage.ui.timelineAria")}
          data-testid="director-stage-timeline"
          onClick={(event) => {
            if (event.target !== event.currentTarget) return;
            setPlayheadFromTimelineX(event.clientX, event.currentTarget);
          }}
        >
          <div className="cw-stage-track-ruler">
            <span className="cw-stage-track-ruler-caption">{t("editors.stage.ui.timelineCurrentTime")}</span>
            <div className="cw-stage-track-ruler-scale">
              {timelineRuler.ticks.map((tick, index) => {
                const isStart = index === 0;
                const isEnd = index === timelineRuler.ticks.length - 1;
                const precision = timelineRuler.majorStep < 1 || tick.time % 1 !== 0 ? 1 : 0;
                return (
                  <span
                    className={`cw-stage-track-ruler-tick is-${tick.kind}${
                      isStart ? " is-start" : ""
                    }${isEnd ? " is-end" : ""}`}
                    data-tick-kind={tick.kind}
                    key={`${tick.kind}:${tick.time}`}
                    style={{ left: `${(tick.time / timelineDuration) * 100}%` }}
                  >
                    {tick.kind === "major" && (
                      <span className="cw-stage-track-ruler-label">
                        {t("editors.stage.ui.timelineTime", { time: tick.time.toFixed(precision) })}
                      </span>
                    )}
                  </span>
                );
              })}
              <span
                className="cw-stage-track-ruler-hit"
                data-testid="director-stage-ruler-playhead"
                title={t("editors.stage.ui.timelinePlayheadAria", { time: timelineTime.toFixed(2) })}
                style={{ left: `${timelineProgress * 100}%` }}
                onPointerDown={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  timelineRulerDrag.current = event.pointerId;
                  event.currentTarget.setPointerCapture(event.pointerId);
                  if (event.currentTarget.parentElement)
                    setPlayheadFromTimelineX(event.clientX, event.currentTarget.parentElement);
                }}
                onPointerMove={(event) => {
                  if (timelineRulerDrag.current !== event.pointerId || !event.currentTarget.parentElement)
                    return;
                  setPlayheadFromTimelineX(event.clientX, event.currentTarget.parentElement);
                }}
                onPointerUp={(event) => {
                  if (timelineRulerDrag.current === event.pointerId) timelineRulerDrag.current = null;
                  event.currentTarget.releasePointerCapture(event.pointerId);
                }}
                onPointerCancel={(event) => {
                  if (timelineRulerDrag.current === event.pointerId) timelineRulerDrag.current = null;
                }}
              />
            </div>
          </div>
          <div className="cw-stage-track-grid" aria-hidden="true">
            {timelineRuler.ticks.map((tick) => (
              <span
                className={`cw-stage-track-grid-line is-${tick.kind}`}
                data-grid-kind={tick.kind}
                key={`grid:${tick.kind}:${tick.time}`}
                style={{ left: `${(tick.time / timelineDuration) * 100}%` }}
              />
            ))}
          </div>
          {movement.preview && (
            <div
              className="cw-stage-track-row" data-track-kind="camera-move-draft"
              hidden={movement.preview.time === null}
            >
              <div className="cw-stage-track-label">{t("cameraMove.title")}</div>
              <div ref={movement.preview.mount} className="cw-stage-move-timeline-slot" />
            </div>
          )}
          {timeline.groups.map((group) => {
            const expanded = expandedTimelineGroups[group.id] ?? true;
            const groupLabel = group.kind === "shots" ? t("editors.stage.ui.trackShots") : group.name;
            return (
              <Fragment key={group.id}>
                <div
                  className="cw-stage-track-group-row" data-track-group-kind={group.kind}
                  {...(group.kind === "shots" ? {} : { "data-source-id": group.sourceId })}
                >
                  <button
                    className="cw-stage-track-group-toggle"
                    type="button"
                    aria-expanded={expanded}
                    aria-label={t(
                      expanded
                        ? "editors.stage.ui.timelineCollapseGroup"
                        : "editors.stage.ui.timelineExpandGroup",
                      { label: groupLabel },
                    )}
                    onClick={() => toggleTimelineGroup(group.id)}
                  >
                    <span
                      className="cw-stage-track-group-chevron" data-expanded={expanded} aria-hidden="true"
                    />
                    <span className={`cw-stage-track-group-icon is-${group.kind}`} aria-hidden="true">
                      {group.kind === "camera" ? "◉" : group.kind === "object" ? "●" : "▤"}
                    </span>
                    <span className="cw-stage-track-group-label">{groupLabel}</span>
                  </button>
                  <div className="cw-stage-track-group-lane" aria-hidden="true" />
                </div>
                {expanded && group.kind === "camera" && (
                  <div
                    className="cw-stage-track-row" data-track-kind="camera-moves"
                    data-source-id={group.sourceId}
                  >
                    <div className="cw-stage-track-label">{t("cameraMove.title")}</div>
                    <StageCameraMoveTrack
                      camera={stage.cameras.find((camera) => camera.id === group.sourceId)!}
                      shots={stage.shots} duration={timelineDuration} fps={stage.fps}
                      {...movement.track(group.sourceId)}
                    />
                  </div>
                )}
                {expanded &&
                  group.tracks.map((track) => {
                    const label = timelineTrackLabel(track);
                    const channel = track.kind === "shots" ? label : t(channelLabels[track.channel]);
                    const locked = isLocked(track);
                    const selectedPoint = selection?.kind === "point" && selection.trackId === track.id
                      ? selection.pointId : null;
                    const keyframeTarget = stageTimelineKeyframeTarget(track);
                    const intervals = stageTimelineIntervals(track);
                    const hasKeyframeAtPlayhead = track.points.some(
                      (point) =>
                        point.kind === "keyframe" &&
                        point.time <= stage.duration &&
                        stageTimeToFrame(stage, point.time) === stageTimeToFrame(stage, time),
                    );
                    return (
                      <div
                        className="cw-stage-track-row" data-track-kind={track.kind}
                        {...(track.sourceId ? { "data-source-id": track.sourceId } : {})} key={track.id}
                      >
                        <div className="cw-stage-track-label" title={label}>
                          <span className="cw-stage-track-label-text">{channel}</span>
                          {track.kind === "shots" && (
                            <>
                              <button
                                ref={storyboardAddRef}
                                className="cw-stage-storyboard-add"
                                type="button"
                                disabled={!storyboard.canAppend}
                                aria-haspopup="dialog"
                                aria-expanded={storyboard.chooserOpen}
                                aria-controls={storyboard.chooserOpen ? storyboardChooserId : undefined}
                                aria-label={t("editors.stage.ui.storyboardAdd")}
                                aria-describedby={storyboard.addReason ? storyboardReasonId : undefined}
                                title={storyboard.addReason ?? t("editors.stage.ui.storyboardAdd")}
                                onClick={(event) => {
                                  event.stopPropagation();
                                  storyboard.toggleChooser();
                                }}
                              >
                                <span className="cw-stage-storyboard-add-glyph" aria-hidden="true" />
                              </button>
                              {storyboard.addReason && (
                                <span id={storyboardReasonId} className="cw-stage-visually-hidden">
                                  {storyboard.addReason}
                                </span>
                              )}
                            </>
                          )}
                          {keyframeTarget && (
                            <button
                              className="cw-stage-track-add"
                              type="button"
                              aria-pressed={hasKeyframeAtPlayhead}
                              {...tooltip(t("editors.stage.ui.addTrackKeyframe", {
                                label,
                                time: time.toFixed(2),
                              }))}
                              onClick={(event) => {
                                event.stopPropagation();
                                actions.addKeyframe(keyframeTarget);
                              }}
                            >
                              <span
                                className={`cw-stage-track-add-glyph${
                                  hasKeyframeAtPlayhead ? " is-set" : ""
                                }`}
                                aria-hidden="true"
                              />
                            </button>
                          )}
                        </div>
                        <div
                          className="cw-stage-track-lane"
                          role="presentation"
                          onClick={(event) => {
                            setPlayheadFromTimelineX(event.clientX, event.currentTarget);
                          }}
                        >
                          {track.kind === "shots" && (
                            <StageStoryboardTrack
                              stage={stage}
                              blocks={track.intervals}
                              duration={timelineDuration}
                              activeBlockId={storyboard.activeBlockAt(time)} {...storyboard.track}
                              thumbnailReady={ready}
                            />
                          )}
                          {track.kind !== "shots" &&
                            intervals.filter((interval) => interval.start.time < stage.duration)
                              .map((interval) => (
                                <button
                                  className="cw-stage-track-interval"
                                  data-testid="director-stage-track-interval"
                                  disabled={locked}
                                  key={interval.id}
                                  type="button"
                                  style={{
                                    left: `${(interval.start.time / timelineDuration) * 100}%`,
                                    width: `${((Math.min(interval.end.time, stage.duration) - interval.start.time) / timelineDuration) * 100}%`,
                                  }}
                                  {...tooltip(t("editors.stage.ui.timelineIntervalAria", {
                                    label,
                                    start: interval.start.time.toFixed(2),
                                    end: interval.end.time.toFixed(2),
                                  }))}
                                  aria-pressed={selectedTimelineInterval?.id === interval.id}
                                  onClick={(event) => {
                                    event.stopPropagation();
                                    const intervalBounds = event.currentTarget.getBoundingClientRect();
                                    select({
                                      kind: "interval",
                                      id: interval.id,
                                      trackId: track.id,
                                      startPointId: interval.start.id,
                                      endPointId: interval.end.id,
                                      anchorLeft: Math.max(
                                        164,
                                        Math.min(
                                          window.innerWidth - 164,
                                          intervalBounds.left + intervalBounds.width / 2,
                                        ),
                                      ),
                                      anchorBottom: window.innerHeight - intervalBounds.top + 8,
                                    });
                                  }}
                                >
                                  {selectedTimelineInterval?.id === interval.id && (
                                    <span className="cw-stage-track-interval-curve" aria-hidden="true">
                                      ⌁
                                    </span>
                                  )}
                                </button>
                              ))}
                          {track.kind !== "shots" &&
                            track.points.filter((point) => point.time <= stage.duration)
                              .map((point) => (
                                <Fragment key={point.id}>
                                  <button
                                    className={`cw-stage-track-point is-${point.kind}`}
                                    type="button"
                                    style={{ left: `${(point.time / timelineDuration) * 100}%` }}
                                    {...tooltip(t("editors.stage.ui.timelinePointAria", {
                                      label,
                                      time: point.time.toFixed(2),
                                    }))}
                                    aria-pressed={
                                      selectedPoint === point.id
                                    }
                                    onClick={(event) => {
                                      event.stopPropagation();
                                      select({ kind: "point", trackId: track.id, pointId: point.id });
                                      setPlayhead(point.time);
                                    }}
                                  />
                                  {keyframeTarget &&
                                    selectedPoint === point.id && (
                                      <button
                                        className="cw-stage-track-point-delete"
                                        type="button"
                                        style={{
                                          left: `calc(${(point.time / timelineDuration) * 100}% + 9px)`,
                                        }}
                                        aria-label={t("editors.stage.ui.deleteTrackKeyframe", {
                                          label,
                                          time: point.time.toFixed(2),
                                        })}
                                        onClick={(event) => {
                                          event.stopPropagation();
                                          actions.removeKeyframe(keyframeTarget, point.id);
                                          select(null);
                                        }}
                                      >
                                        ×
                                      </button>
                                    )}
                                </Fragment>
                              ))}
                        </div>
                      </div>
                    );
                  })}
              </Fragment>
            );
          })}
          <span className="cw-stage-track-playhead-lane" aria-hidden="true">
            <span className="cw-stage-track-playhead" style={{ left: `${timelineProgress * 100}%` }} />
          </span>
        </section>
        {storyboard.chooserOpen && (
          <StageStoryboardChooser
            id={storyboardChooserId} anchor={storyboardAddRef} cameras={stage.cameras}
            onSelect={storyboard.appendCamera} onClose={storyboard.closeChooser}
          />
        )}
        {selectedTimelineInterval &&
          selectedIntervalTarget &&
          selectedIntervalTrack &&
          selectedInterval &&
          selectedTransition && (
            <section
              className="cw-stage-transition-editor"
              data-testid="director-stage-transition-editor"
              role="dialog"
              aria-label={t("editors.stage.ui.transitionEditorAria", {
                label: timelineTrackLabel(selectedIntervalTrack),
              })}
              style={{
                left: selectedTimelineInterval.anchorLeft,
                bottom: selectedTimelineInterval.anchorBottom,
              }}
            >
              <header>
                <div>
                  <strong>
                    {t("editors.stage.ui.transitionEditorTitle", {
                      label: timelineTrackLabel(selectedIntervalTrack),
                      start: stageTimeToFrame(stage, selectedInterval.start.time),
                      end: stageTimeToFrame(stage, selectedInterval.end.time),
                    })}
                  </strong>
                  <small>{t("editors.stage.ui.transitionFormula")}</small>
                </div>
                <button
                  type="button" aria-label={t("editors.stage.ui.transitionClose")}
                  onClick={() => select(null)}
                >
                  ×
                </button>
              </header>
              <label className="cw-stage-transition-select">
                <span>{t("editors.stage.ui.transitionLabel")}</span>
                <select
                  aria-label={t("editors.stage.ui.transitionLabel")}
                  value={selectedTransition.kind}
                  onChange={(event) =>
                    setSelectedTransition(
                      event.target.value === "bezier"
                        ? { kind: "bezier", controlPoints: [...DEFAULT_BEZIER_CONTROL_POINTS] }
                        : { kind: "linear" },
                    )
                  }
                >
                  <option value="linear">{t("editors.stage.ui.transitionLinear")}</option>
                  <option value="bezier">{t("editors.stage.ui.transitionBezier")}</option>
                </select>
              </label>
              <StageTransitionGraph transition={selectedTransition} />
              <fieldset
                className="cw-stage-transition-controls"
                disabled={selectedTransition.kind !== "bezier"}
              >
                <legend>{t("editors.stage.ui.transitionControlPoints")}</legend>
                {(selectedTransition.kind === "bezier"
                  ? selectedTransition.controlPoints
                  : DEFAULT_BEZIER_CONTROL_POINTS
                ).map((value, index) => (
                  <input
                    key={index}
                    type="number"
                    min="0"
                    max="1"
                    step="0.001"
                    aria-label={t("editors.stage.ui.transitionControlPoint", {
                      point: ["x1", "y1", "x2", "y2"][index],
                    })}
                    value={value}
                    onChange={(event) => {
                      if (selectedTransition.kind !== "bezier") return;
                      const controlPoints = [...selectedTransition.controlPoints] as [
                        number,
                        number,
                        number,
                        number,
                      ];
                      controlPoints[index] = Math.max(0, Math.min(1, Number(event.target.value) || 0));
                      setSelectedTransition({ kind: "bezier", controlPoints });
                    }}
                  />
                ))}
              </fieldset>
            </section>
          )}
      </div>
    </footer>
  ) : null;
}
