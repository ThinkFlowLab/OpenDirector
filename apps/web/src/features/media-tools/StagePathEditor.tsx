import { useRef, useState, type PointerEvent } from "react";
import { useT } from "../../i18n/I18nProvider.tsx";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import { cameraChannelsOf } from "./stageCameraSampling.ts";
import { sampleStageCamera, snapStageTime, type LocalStageDocument, type StageCameraRig, type Vector3Value } from "./stageDocument.ts";
import { applyStageCameraPath } from "./stageTimeline.ts";

type Track = "position" | "target";
type Paths = Record<Track, Vector3Value[]>;
const tracks = ["position", "target"] as const;

export function StagePathEditor({ stage, camera, time, disabled, edit, record }: {
  stage: LocalStageDocument;
  camera: StageCameraRig;
  time: number;
  disabled: boolean;
  record: (mode: Track | "both") => void;
  edit: (operation: (stage: LocalStageDocument) => LocalStageDocument) => void;
}) {
  const t = useT();
  const [draft, setDraft] = useState<{ paths: Paths; extent: number; source: StageCameraRig }>();
  const [track, setTrack] = useState<Track>("position");
  const [start, setStart] = useState(0);
  const [duration, setDuration] = useState(3);
  const [changed, setChanged] = useState<Partial<Paths>>({});
  const drag = useRef<number | null>(null);
  const open = (from: number, span: number) => {
    const at = snapStageTime(stage, from);
    const pose = sampleStageCamera(stage, camera.id, at);
    const channels = cameraChannelsOf(camera);
    const read = (key: Track) => {
      const values = channels[key].filter(k => k.time >= at && k.time <= snapStageTime(stage, from + span)).map(k => k.value);
      return values.length ? values : [pose[key]];
    };
    const paths = { position: read("position"), target: read("target") };
    const extent = Object.values(paths).flat().reduce((max, p) => Math.max(max, Math.abs(p.x), Math.abs(p.z)), 5);
    setStart(from);
    setDuration(span);
    setDraft({ paths, extent: extent * 1.25, source: camera });
    setChanged({});
  };
  if (!draft || draft.source !== camera) return (
    <fieldset className="cw-stage-path-controls" disabled={disabled}>
      <p>{t("editors.stage.ui.recordPathHint")}</p>
      <div className="cw-stage-path-pair">
        {tracks.map(key => <button key={key} type="button" data-track={key}
          aria-label={t(`editors.stage.ui.recordPath.${key}`)} onClick={() => record(key)}>
          {t(key === "position" ? "editors.stage.ui.position" : "editors.stage.ui.viewpoint")}
        </button>)}
      </div>
      <button type="button" onClick={() => record("both")}>{t("editors.stage.ui.recordPath.both")}</button>
      <button type="button" className="cw-stage-draw-path"
        onClick={() => open(time < stage.duration ? time : 0, Math.min(3, time < stage.duration ? stage.duration - time : stage.duration))}>
        <CanvasIcon name="pencil" size={13} />{t("editors.stage.ui.drawPath")}
      </button>
    </fieldset>
  );
  const points = changed[track] ?? draft.paths[track];
  const factor = 100 / draft.extent;
  const project = (n: number) => 100 + n * factor;
  const move = (event: PointerEvent<SVGSVGElement>) => {
    if (disabled || drag.current === null) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const coord = (v: number) => (Math.max(0, Math.min(1, v)) * 200 - 100) / factor;
    const x = coord((event.clientX - rect.left) / rect.width);
    const z = coord((event.clientY - rect.top) / rect.height);
    const next = [...points];
    const last = next.at(-1)!;
    if (drag.current === -1) {
      if (event.type === "pointermove" && Math.hypot(last.x - x, last.z - z) * factor < 10) return;
      next.push({ x, y: last.y, z });
    } else next[drag.current] = { ...next[drag.current]!, x, z };
    setChanged({ ...changed, [track]: next });
  };
  const dirty = Object.keys(changed).length > 0;
  return <fieldset className="cw-stage-path-controls" disabled={disabled}>
    <p>{t("editors.stage.ui.drawPathHint")}</p>
    <label>{t("cameraMove.start")}<input type="number" value={start} min={0} max={stage.duration} step="any"
      disabled={dirty} onChange={e => open(Number(e.target.value), duration)} /></label>
    <label>{t("cameraMove.duration")}<input type="number" value={duration} min={0} max={stage.duration-start} step="any"
      disabled={dirty} onChange={e => open(start, Number(e.target.value))} /></label>
    <div className="cw-stage-path-pair">
      {tracks.map(key => <button type="button" key={key} data-track={key}
        aria-pressed={key === track} onClick={() => setTrack(key)}>
        {t(key === "position" ? "editors.stage.ui.position" : "editors.stage.ui.viewpoint")}
      </button>)}
    </div>
    <svg className="cw-stage-path-map" viewBox="0 0 200 200"
      onPointerDown={event => {
        if (event.button !== 0 || disabled) return;
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = Number((event.target as Element).getAttribute("data-index") ?? -1);
        if (drag.current < 0) move(event);
      }}
      onPointerMove={move} onLostPointerCapture={() => { drag.current = null; }}>
      <path d="M 0 100 H 200 M 100 0 V 200" stroke="#555" />
      {tracks.map(key => {
        const path = changed[key] ?? draft.paths[key];
        return <g key={key} color={key === "position" ? "#8dbbff" : "#ffbf71"} pointerEvents={key === track ? "auto" : "none"}>
          <polyline stroke="currentColor" fill="none" strokeWidth="2" points={path.map(p => [project(p.x), project(p.z)].join(",")).join(" ")} />
          {path.map((p, index) => <circle key={index} data-index={index} fill="currentColor"
            cx={project(p.x)} cy={project(p.z)} r={key === track ? 5 : 3} />)}
        </g>;
      })}
    </svg>
    <button type="button" disabled={points.length < 2}
      onClick={() => setChanged({ ...changed, [track]: points.slice(0, -1) })}>
      <CanvasIcon name="undo" size={13} />{t("editors.stage.ui.pathRemove")}
    </button>
    <div className="cw-stage-path-pair">
      <button type="button" onClick={() => setDraft(undefined)}>{t("cameraMove.cancel")}</button>
      <button type="button" className="cw-stage-apply-path" disabled={!dirty} onClick={() =>
        edit(current => applyStageCameraPath(current, camera.id, start, start + duration, changed))}>
        {t("editors.stage.ui.pathApply")}
      </button>
    </div>
  </fieldset>;
}
