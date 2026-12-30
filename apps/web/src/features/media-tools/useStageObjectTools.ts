import { useEffect, useEffectEvent } from "react";
import {
  editStageObjectAt, transformStageObject, type Vector3Value, type LocalStageDocument,
  type StageTransform, type StageMotionClip, type StageObject,
} from "./stageDocument";
import { editStageObjectClipAt, editStageObjectMotionAt } from "./stageTimeline";
import type { StageValueEdits } from "./stageEditorTypes";
import type { DirectorStageGizmo } from "./directorStageViewState";

export const transformTools = [
  { id: "translate", key: "1", icon: "swapHorizontal", label: "editors.stage.ui.gizmoMove" },
  { id: "rotate", key: "2", icon: "rotate", label: "editors.stage.ui.gizmoRotate" },
  { id: "scale", key: "3", icon: "expand", label: "editors.stage.ui.gizmoScale" },
] as const;

type Movement = "ground" | { x: number; z: number };

export function useStageShortcuts(
  consoleRef: React.RefObject<HTMLDivElement | null>,
  disabled: boolean,
  navigate: (direction: "undo" | "redo") => void,
  setGizmo: (tool: DirectorStageGizmo) => void,
  moveSelected: ((delta: Movement) => void) | undefined,
) {
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    const target = event.target;
    if (
      !(target instanceof HTMLElement) ||
      target.closest(".cw-stage-console") !== consoleRef.current ||
      disabled ||
      target.closest(".cw-stage-move-editor,.cw-stage-lightbox,.cw-stage-confirm") ||
      target.matches("input:not([type=range]),textarea,select,[contenteditable=true]")
    )
      return;
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") {
      event.preventDefault();
      event.stopPropagation();
      navigate(event.shiftKey ? "redo" : "undo");
      return;
    }
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const arrows = event.key.startsWith("Arrow");
    if (
      arrows &&
      ((target instanceof HTMLInputElement && target.type === "range") ||
        target.closest('.cw-stage-pip-drag, [role="separator"]'))
    )
      return;
    const tool = transformTools.find(({ key }) => key === event.key);
    if (tool) {
      setGizmo(tool.id);
      return;
    }
    if (event.key.toLowerCase() === "g") {
      moveSelected?.("ground");
      return;
    }
    if (!arrows) return;
    event.preventDefault();
    const step = event.shiftKey ? 0.5 : 0.1;
    const delta = {
      ArrowLeft: { x: -step, z: 0 },
      ArrowRight: { x: step, z: 0 },
      ArrowUp: { x: 0, z: -step },
      ArrowDown: { x: 0, z: step },
    }[event.key as "ArrowLeft" | "ArrowRight" | "ArrowUp" | "ArrowDown"];
    if (delta) moveSelected?.(delta);
  });
  useEffect(() => {
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);
}

export function stageObjectActions(
  id: string,
  edits: StageValueEdits & { canApply: boolean },
  draft: { readonly stage: LocalStageDocument; readonly committed: { readonly stage: LocalStageDocument } },
  getTime: () => number,
  applyUnlock: (stage: LocalStageDocument) => void,
  locate: (time: number) => void,
  objectPose: (id: string, grounded: boolean) => StageTransform | undefined,
) {
  const { edit, bindValue, canApply } = edits;
  const move = (delta: Movement) => {
    const pose = objectPose(id, delta === "ground");
    if (!pose) return;
    if (delta !== "ground") {
      pose.position.x += delta.x;
      pose.position.z += delta.z;
    }
    edit(current => transformStageObject(current, id, getTime(), pose));
  };
  const bindObject = <T,>(patch: (value: T) => Partial<StageObject>) =>
    bindValue<T>((current, value) => editStageObjectAt(current, id, getTime(), patch(value)));
  const savedLock = draft.committed.stage.objects.some((item) => item.id === id && item.locked);
  const toggleLock = () => {
    if (!canApply) return;
    const toggle = (current: LocalStageDocument) => ({
      ...current,
      objects: current.objects.map((item) => (item.id === id ? { ...item, locked: !item.locked } : item)),
    });
    if (savedLock && draft.stage.objects.some((item) => item.id === id && item.locked))
      applyUnlock(toggle(draft.stage));
    else edit(toggle);
  };
  return {
    move,
    canToggleLock: canApply,
    savedLock,
    toggleLock,
    updateProperties: (patch: Partial<Pick<StageObject, "name" | "visible" | "color">>) =>
      edit((current) => editStageObjectAt(current, id, getTime(), patch)),
    vector: (field: "position" | "rotation" | "scale") =>
      bindObject<Vector3Value>((value) => ({ [field]: value })),
    opacity: bindObject<number>((value) => ({ opacity: value / 100 })),
    addMotion: () =>
      edit((current) =>
        editStageObjectMotionAt(current, id, getTime(), { preset: "walk", speed: 1, amount: 1 }),
      ),
    clearMotion: () => edit((current) => editStageObjectAt(current, id, getTime(), { motionClips: [] })),
    removeClip: (clipId: string) =>
      edit((current) => {
        const clips = current.objects.find((item) => item.id === id)?.motionClips;
        if (!clips) return current;
        return editStageObjectAt(current, id, getTime(), {
          motionClips: clips.filter((clip) => clip.id !== clipId),
        });
      }),
    setMotionPreset: (clipId: string, preset: StageMotionClip["motion"]["preset"]) =>
      edit(current => editStageObjectClipAt(current, id, clipId, { motion: { preset } })),
    clipNumber: (clipId: string, field: "start" | "duration" | "speed" | "amount") =>
      bindValue<number>((current, value) => {
        const patch = field === "start" || field === "duration" ? { [field]: value } : { motion: { [field]: value } };
        return editStageObjectClipAt(current, id, clipId, patch);
      }),
    locate,
  };
}
