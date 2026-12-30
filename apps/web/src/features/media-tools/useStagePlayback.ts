import type { DirectorStagePreviewMode } from "./directorStageViewState";
import type { StageDraftController } from "./stageDraftController.ts";
import { useEffect, useRef, useState } from "react";

import { snapStageTimelineTime } from "./stageTimeline.ts";

export function useStagePlayback(
  draft: Pick<StageDraftController, "stage">,
  previewMode: DirectorStagePreviewMode,
  setPreviewMode: (mode: DirectorStagePreviewMode) => void,
  seekMovement: ((time: number) => void) | null,
) {
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const playhead = useRef(time);
  playhead.current = time;
  useEffect(() => {
    if (!playing || previewMode !== "dynamic") return;
    const initial = time,
      start = performance.now();
    let frame = 0;
    const tick = (now: number) => {
      const next = Math.min(draft.stage.duration, initial + (now - start) / 1000);
      setTime(next);
      if (next >= draft.stage.duration) {
        setPlaying(false);
        return;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, previewMode]);
  const setPlayhead = (value: number) => {
    const next = snapStageTimelineTime(draft.stage, value);
    if (seekMovement) return seekMovement(next);
    setPlaying(false);
    setTime(next);
  };
  const choosePreviewMode = (mode: DirectorStagePreviewMode) => {
    setPreviewMode(mode);
    setPlaying(false);
  };
  const togglePlayback = () => {
    setPreviewMode("dynamic");
    if (time >= draft.stage.duration) setTime(0);
    setPlaying((current) => !current);
  };
  const pauseAndClamp = (duration?: number) => {
    if (duration !== undefined) setTime((current) => Math.min(current, duration));
    setPlaying(false);
  };
  return {
    canSelectStatic: !seekMovement,
    choosePreviewMode,
    transport: { time, playing, togglePlayback, setPlayhead },
    pauseAndClamp,
    pause: () => setPlaying(false),
    pauseAt: (at: number) => {
      setPlaying(false);
      setTime(at);
    },
    getTime: () => playhead.current,
    setTime,
  };
}
