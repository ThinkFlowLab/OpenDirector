import { renderStageObjectThumbnailNow, createStageObjectTemplate } from "./stageObjectAssets";
import type { StageObject } from "./stageConsoleDocument";
import type { DirectorStageInteractionMode } from "./directorStageViewState";
import { stageObjectDefaults } from "./stageObjectDefaults.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { StageDraftController } from "./stageDraftController";
import { titles } from "./stageAssetCatalog";
import type { StageEdit } from "./stageEditorTypes";

type Props = {
  setSelected: (objectId: string | null) => void;
  placementHeight: (object: StageObject, sourceId?: string) => number;
  draft: Pick<StageDraftController, "stage">;
  placement: Extract<DirectorStageInteractionMode, { kind: "placement" }> | null;
  edit: StageEdit;
  setAssetNotice: (message: string) => void;
  setPendingKind: (objectKind: StageObject["kind"] | null, sourceObjectId?: string | null) => void;
  onPlaced: () => void;
  selected: string | null;
  setError: (message: string) => void;
};
export function useStagePlacement({
  setSelected, placementHeight, draft, placement, edit, setAssetNotice, setPendingKind,
  onPlaced, selected, setError,
}: Props) {
  const { t } = useI18n();
  const insertObject = (object: StageObject) => {
    if (!edit(current => ({ ...current, objects: [...current.objects, object] }))) return false;
    setSelected(object.id);
    return true;
  };
  const insertModel = (model: StageObject) =>
    insertObject({ ...model, position: { ...model.position, x: draft.stage.objects.length * 1.3 } });
  const place = (x: number, z: number) => {
    if (!placement) return;
    const { objectKind: kind, sourceObjectId } = placement;
    const source = sourceObjectId
      ? draft.stage.objects.find(item => item.id === sourceObjectId && item.kind === kind)
      : undefined;
    const baseName = source?.name.replace(/\s+\d+$/, "") ?? t(titles[kind]);
    const template = createStageObjectTemplate(kind, baseName, crypto.randomUUID());
    const thumbnail = source ? {
      ...source, ...template, color: source.color, rotation: source.rotation,
      scale: source.scale, opacity: source.opacity,
    } : template;
    const capture = thumbnail.thumbnailCapture ??
      (thumbnail.thumbnailSource ? undefined : renderStageObjectThumbnailNow(thumbnail));
    const y = placementHeight(thumbnail, source?.kind === "gltf" ? source.id : undefined);
    const name = baseName + " " + (draft.stage.objects.length + 1);
    if (!insertObject({
      ...thumbnail, ...stageObjectDefaults(), name, position: { x, y, z },
      ...(capture ? { thumbnailCapture: capture } : {}),
    })) return;
    setPendingKind(null);
    if (!capture && !thumbnail.thumbnailSource && !thumbnail.thumbnailAsset)
      setAssetNotice(t("editors.stage.ui.thumbnailFailed", { name }));
    onPlaced();
  };
  const duplicateObject = () => {
    if (!selected) return;
    const source = draft.stage.objects.find((item) => item.id === selected);
    if (!source) return;
    const copy: StageObject = {
      ...source,
      id: crypto.randomUUID(),
      name: t("editors.stage.ui.duplicateSuffix", { name: source.name }),
      position: { ...source.position, x: source.position.x + 1.3 },
      keyframes: [],
    };
    insertObject(copy);
  };
  const removeObject = () => {
    if (!selected) return;
    const source = draft.stage.objects.find((item) => item.id === selected);
    if (source?.locked) {
      setError(t("editors.stage.ui.objectLocked"));
      return;
    }
    const removed = edit((current) => ({
      ...current,
      objects: current.objects.filter((item) => item.id !== selected),
    }));
    if (removed) setSelected(null);
  };
  return { place, duplicateObject, removeObject, insertModel };
}
