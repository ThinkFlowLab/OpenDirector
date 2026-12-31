import { Fragment, useMemo, useRef, useState } from "react";
import { ControlSlider } from "../canvas/ControlSlider";
import type { DirectorStagePreviewMode } from "./directorStageViewState";
import { captureStagePreviewFrame, type LocalStageDocument } from "./stageConsoleDocument";
import type { StageDraftController } from "./stageDraftController";
import type { StageEdit } from "./stageEditorTypes";
import type { useStagePlayback } from "./useStagePlayback";
import type { useStageLayout } from "./useStageLayout";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import {
  groupStageTimelineTracks,
  projectStageTimeline,
  stageTimelineIntervals,
  stageTimelineRuler,
  stageTimeToFrame,
  stageTimelineTimeAtX,
  stageTimelineKeyframeTarget,
  addStageTimelineKeyframeAt,
  removeStageTimelineKeyframe,
  type StageTimelineChannel,
  type StageTimelineTrack,
} from "./stageTimeline.ts";
const STAGE_TIMELINE_RULER_HEIGHT = 27;
const STAGE_TIMELINE_GROUP_ROW_HEIGHT = 22;
const STAGE_TIMELINE_TRACK_ROW_HEIGHT = 20;
const STAGE_TIMELINE_SURFACE_PADDING = 0;

type Props = {
  stage: LocalStageDocument;
  previewMode: DirectorStagePreviewMode;
  transport: ReturnType<typeof useStagePlayback>["transport"];
  layoutResizer: ReturnType<typeof useStageLayout>;
  ready: boolean;
  saving: boolean;
  edit: StageEdit;
  draft: Pick<StageDraftController, "stage" | "previewSource">;
  getTime: () => number;
};

export function useStageTimeline({
  stage,
  previewMode,
  transport,
  layoutResizer,
  ready,
  saving,
  edit,
  draft,
  getTime,
}: Props) {
  const { t } = useI18n();
  const { time, playing, togglePlayback, setPlayhead } = transport;
  const [selectedTimelinePoint, setSelectedTimelinePoint] = useState<{
    trackId: string;
    pointId: string;
  } | null>(null);

  const [expandedTimelineGroups, setExpandedTimelineGroups] = useState<Record<string, boolean>>({});
  const [durationInput, setDurationInput] = useState<string | null>(null);
  const timelineRulerDrag = useRef<number | null>(null);
  const timeline = useMemo(() => projectStageTimeline(stage), [stage]);
  const timelineGroups = useMemo(
    () => groupStageTimelineTracks(timeline).filter((group) => group.kind !== "shots"),
    [timeline],
  );
  const timelineDuration = Math.max(timeline.duration, Number.EPSILON);
  const timelineRuler = useMemo(() => stageTimelineRuler(timelineDuration), [timelineDuration]);
  const timelineTime = time;
  const timelineProgress = timelineTime / timelineDuration;
  const timelineTrackSurfaceHeight = useMemo(
    () =>
      timelineGroups.reduce(
        (height, group) =>
          height +
          STAGE_TIMELINE_GROUP_ROW_HEIGHT +
          ((expandedTimelineGroups[group.id] ?? true)
            ? (group.kind === "camera" ? STAGE_TIMELINE_TRACK_ROW_HEIGHT : 0) +
              group.tracks.length * STAGE_TIMELINE_TRACK_ROW_HEIGHT
            : 0),
        STAGE_TIMELINE_RULER_HEIGHT + STAGE_TIMELINE_SURFACE_PADDING,
      ),
    [expandedTimelineGroups, timelineGroups],
  );
  const setPlayheadFromTimelineX = (clientX: number, scale: HTMLElement): void => {
    setPlayhead(stageTimelineTimeAtX(clientX, scale.getBoundingClientRect(), timeline.duration));
  };
  const timelineChannelLabel = (channel: StageTimelineChannel): string => {
    const keys: Record<StageTimelineChannel, MessageKey> = {
      position: "editors.stage.ui.trackPosition",
      rotation: "editors.stage.ui.trackRotation",
      scale: "editors.stage.ui.trackScale",
      motion: "editors.stage.ui.trackMotion",
      target: "editors.stage.ui.trackTarget",
      roll: "editors.stage.ui.trackRoll",
      focalLength: "editors.stage.ui.trackFocalLength",
    };
    return t(keys[channel]);
  };
  const isTimelineGroupExpanded = (groupId: string): boolean => expandedTimelineGroups[groupId] ?? true;
  const toggleTimelineGroup = (groupId: string): void => {
    setExpandedTimelineGroups((current) => ({
      ...current,
      [groupId]: !(current[groupId] ?? true),
    }));
  };
  const addTimelineKeyframe = (track: StageTimelineTrack): void => {
    const target = stageTimelineKeyframeTarget(track);
    if (!target) return;
    edit((current) => addStageTimelineKeyframeAt(current, target, getTime()));
  };
  const removeTimelineKeyframe = (track: StageTimelineTrack, pointId: string): void => {
    const target = stageTimelineKeyframeTarget(track);
    if (!target) return;
    edit((current) => removeStageTimelineKeyframe(current, { ...target, pointId }));
    setSelectedTimelinePoint(null);
  };
  const captureKeyframe = () =>
    edit((current) => captureStagePreviewFrame(current, draft.previewSource, getTime()));
  return previewMode === "dynamic" ? (
    <footer className="cw-stage-bottom">
      {layoutResizer("timeline", "editors.stage.ui.timelineHeightAria")}
      <div className="cw-stage-timeline-shell">
        <div className="cw-stage-transport">
          <strong className="cw-stage-timeline-title">
            <span aria-hidden="true">▦</span>
            {t("editors.stage.ui.timelineTitle")}
          </strong>
          {
            <button
              className="cw-stage-transport-play"
              disabled={!ready}
              aria-label={playing ? t("editors.stage.ui.pause") : t("editors.stage.ui.playAction")}
              title={playing ? t("editors.stage.ui.pause") : t("editors.stage.ui.playAction")}
              onClick={togglePlayback}
            >
              <span aria-hidden="true">{playing ? "Ⅱ" : "▶"}</span>
            </button>
          }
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
              disabled={saving}
              value={durationInput ?? stage.duration}
              onChange={(event) => setDurationInput(event.target.value)}
              onBlur={(event) => {
                const duration = event.currentTarget.valueAsNumber;
                setDurationInput(null);
                if (Number.isFinite(duration) && duration > 0 && duration !== draft.stage.duration) {
                  edit((current) => ({ ...current, duration }));
                }
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter") event.currentTarget.blur();
              }}
            />
            <span className="cw-stage-unit">{t("editors.stage.ui.unit.seconds")}</span>
          </label>
          <button
            className="cw-stage-record-keyframe"
            onClick={captureKeyframe}
            disabled={!ready}
            aria-label={t("editors.stage.ui.recordKeyframe")}
            title={t("editors.stage.ui.recordKeyframe")}
          >
            <span aria-hidden="true">◆</span>
          </button>
        </div>
        {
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
        }
        <section
          className="cw-stage-track-surface"
          aria-label={t("editors.stage.ui.timelineAria")}
          data-testid="director-stage-timeline"
          style={{
            flexBasis: timelineTrackSurfaceHeight,
            height: timelineTrackSurfaceHeight,
          }}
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
                        {t("editors.stage.ui.timelineTime", {
                          time: tick.time.toFixed(precision),
                        })}
                      </span>
                    )}
                  </span>
                );
              })}
              <span
                className="cw-stage-track-ruler-hit"
                data-testid="director-stage-ruler-playhead"
                title={t("editors.stage.ui.timelinePlayheadAria", {
                  time: timelineTime.toFixed(2),
                })}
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

          {timelineGroups.map((group) => {
            const expanded = isTimelineGroupExpanded(group.id);
            const groupLabel = group.label.name;
            return (
              <Fragment key={group.id}>
                <div
                  className="cw-stage-track-group-row"
                  data-track-group-kind={group.kind}
                  data-source-id={group.sourceId}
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
                      className="cw-stage-track-group-chevron"
                      data-expanded={expanded}
                      aria-hidden="true"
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
                    className="cw-stage-track-row"
                    data-track-kind="camera-moves"
                    data-source-id={group.sourceId}
                  >
                    <div className="cw-stage-track-label">{t("cameraMove.title")}</div>
                    <div className="cw-stage-track-lane" />
                  </div>
                )}
                {expanded &&
                  group.tracks.map((track) => {
                    if (track.label.kind !== "source") return null;
                    const channelLabel = timelineChannelLabel(track.label.channel);
                    const trackLabel = `${track.label.name} · ${channelLabel}`;
                    const intervals = stageTimelineIntervals(track);
                    const hasKeyframeAtPlayhead = track.points.some(
                      (point) =>
                        point.kind === "keyframe" &&
                        point.time <= stage.duration &&
                        stageTimeToFrame(stage, point.time) === stageTimeToFrame(stage, time),
                    );
                    return (
                      <div
                        className="cw-stage-track-row"
                        data-track-kind={track.kind}
                        {...(track.sourceId ? { "data-source-id": track.sourceId } : {})}
                        key={track.id}
                      >
                        <div className="cw-stage-track-label" title={trackLabel}>
                          <span className="cw-stage-track-label-text">{channelLabel}</span>
                          {track.kind !== "shots" && track.channel !== "motion" && (
                            <button
                              className="cw-stage-track-add"
                              type="button"
                              aria-pressed={hasKeyframeAtPlayhead}
                              aria-label={t("editors.stage.ui.addTrackKeyframe", {
                                label: trackLabel,
                                time: time.toFixed(2),
                              })}
                              title={t("editors.stage.ui.addTrackKeyframe", {
                                label: trackLabel,
                                time: time.toFixed(2),
                              })}
                              onClick={(event) => {
                                event.stopPropagation();
                                addTimelineKeyframe(track);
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
                          {track.kind !== "shots" &&
                            intervals
                              .filter((interval) => interval.start.time < stage.duration)
                              .map((interval) => (
                                <span
                                  className="cw-stage-track-interval"
                                  data-testid="director-stage-track-interval"
                                  key={interval.id}
                                  style={{
                                    left: `${(interval.start.time / timelineDuration) * 100}%`,
                                    width: `${((Math.min(interval.end.time, stage.duration) - interval.start.time) / timelineDuration) * 100}%`,
                                  }}
                                  title={t("editors.stage.ui.timelineIntervalAria", {
                                    label: trackLabel,
                                    start: interval.start.time.toFixed(2),
                                    end: interval.end.time.toFixed(2),
                                  })}
                                  aria-label={t("editors.stage.ui.timelineIntervalAria", {
                                    label: trackLabel,
                                    start: interval.start.time.toFixed(2),
                                    end: interval.end.time.toFixed(2),
                                  })}
                                />
                              ))}
                          {track.kind !== "shots" &&
                            track.points
                              .filter((point) => point.time <= stage.duration)
                              .map((point) => (
                                <Fragment key={point.id}>
                                  <button
                                    className={`cw-stage-track-point is-${point.kind}`}
                                    type="button"
                                    style={{ left: `${(point.time / timelineDuration) * 100}%` }}
                                    title={t("editors.stage.ui.timelinePointAria", {
                                      label: trackLabel,
                                      time: point.time.toFixed(2),
                                    })}
                                    aria-label={t("editors.stage.ui.timelinePointAria", {
                                      label: trackLabel,
                                      time: point.time.toFixed(2),
                                    })}
                                    aria-pressed={
                                      selectedTimelinePoint?.trackId === track.id &&
                                      selectedTimelinePoint?.pointId === point.id
                                    }
                                    onClick={(event) => {
                                      event.stopPropagation();

                                      setSelectedTimelinePoint({ trackId: track.id, pointId: point.id });
                                      setPlayhead(point.time);
                                    }}
                                  />
                                  {selectedTimelinePoint?.trackId === track.id &&
                                    selectedTimelinePoint?.pointId === point.id && (
                                      <button
                                        className="cw-stage-track-point-delete"
                                        type="button"
                                        style={{
                                          left: `calc(${(point.time / timelineDuration) * 100}% + 9px)`,
                                        }}
                                        aria-label={t("editors.stage.ui.deleteTrackKeyframe", {
                                          label: trackLabel,
                                          time: point.time.toFixed(2),
                                        })}
                                        onClick={(event) => {
                                          event.stopPropagation();
                                          removeTimelineKeyframe(track, point.id);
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
      </div>
    </footer>
  ) : null;
}
