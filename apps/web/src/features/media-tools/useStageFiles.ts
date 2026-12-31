import { downloadFile } from "../library/assets";
import { useRef, useState } from "react";
import type { DirectorStageProps } from "./useStageHost";
import type { AssetRef } from "../../contracts/generated.ts";
import {
  parseImportedStageValue, unregisteredStageAssets, probeStageAsset, STAGE_ASSET_MAX_BYTES,
  type LocalStageDocument, type StageObject, type StageAssetRole,
} from "./stageConsoleDocument";
import { stageErrorMessage } from "./stageErrorMessage.ts";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { StageDraftController } from "./stageDraftController";
import type { StageModelFile } from "./stageObjectAssets";

function useFileInput(accept: string, label: string, load: (file: File) => Promise<void>) {
  const ref = useRef<HTMLInputElement>(null);
  return {
    ref, accept, "aria-label": label, type: "file", className: "cw-domain-file-input",
    onChange({ currentTarget }: React.ChangeEvent<HTMLInputElement>) {
      const file = currentTarget.files?.[0];
      currentTarget.value = "";
      if (file) void load(file);
    },
  };
}

type Props = {
  importModel: (file: StageModelFile) => Promise<StageObject | null>;
  insertModel: (object: StageObject) => boolean;
  replaceDraft: (stage: LocalStageDocument) => void;
  setAssetNotice: (message: string) => void;
  draft: Pick<StageDraftController, "stage">;
  projectId: string;
  isRegisteredAsset: (asset: AssetRef) => boolean;
  isActive: () => boolean;
  setError: (message: string) => void;
  chooseBackground: (asset: AssetRef) => void;
  onImportBackground: DirectorStageProps["onImportBackground"];
  title: string;
};
export function useStageFiles({
  draft, projectId, isRegisteredAsset, isActive,
  insertModel, replaceDraft, setAssetNotice, setError,
  chooseBackground, onImportBackground, title, importModel,
}: Props) {
  const { t } = useI18n();
  const commands = useRef({ replaceDraft, insertModel, chooseBackground });
  commands.current = { replaceDraft, insertModel, chooseBackground };
  const [backgroundImporting, setBackgroundImporting] = useState(false);
  const [backgroundNotice, setBackgroundNotice] = useState("");
  const importStage = async (file: File) => {
    const starting = draft.stage;
    try {
      const contents = await file.text();
      if (!isActive() || draft.stage !== starting) return;
      const next = parseImportedStageValue(JSON.parse(contents), t, projectId);
      const foreign = unregisteredStageAssets(next, isRegisteredAsset);
      if (foreign.length)
        throw new Error(
          t("editors.stage.ui.importForeignAssets", {
            names: foreign.map((object) => object.name).join(", "),
          }),
        );
      commands.current.replaceDraft(next);
    } catch (reason) {
      if (isActive()) setError(stageErrorMessage(reason, () => t("editors.stage.ui.importFailed")));
    }
  };
  const importAsset = async (file: File, role: StageAssetRole) => {
    const lowerName = file.name.toLowerCase();
    const loadFailed = () => t("editors.stage.ui.assetLoadFailed", { name: file.name });
    try {
      const staticModel = lowerName.endsWith(".obj") || lowerName.endsWith(".fbx");
      if (!staticModel && !lowerName.endsWith(".glb") && !lowerName.endsWith(".gltf"))
        throw new Error(t("editors.stage.ui.assetUnsupported"));
      const checkSize = (size: number) => {
        if (size > STAGE_ASSET_MAX_BYTES) throw new Error(t("editors.stage.ui.assetTooLarge", {
          name: file.name, size: STAGE_ASSET_MAX_BYTES / 1024 / 1024,
        }));
      };
      checkSize(file.size);
      let bytes = await file.arrayBuffer();
      if (staticModel) {
        try {
          const { staticModelGlb } = await import("./stageStaticModel.ts");
          bytes = await staticModelGlb(bytes, lowerName.endsWith(".fbx"));
        } catch {
          throw new Error(loadFailed());
        }
        checkSize(bytes.byteLength);
      }
      const probed = probeStageAsset(bytes);
      if (probed === "corrupt") throw new Error(t("editors.stage.ui.assetCorrupt", { name: file.name }));
      if (!probed) throw new Error(loadFailed());
      if (probed.external) throw new Error(t("editors.stage.ui.assetUnsupported"));
      const name = file.name.replace(/\.(?:glb|gltf|obj|fbx)$/i, "") || file.name;
      const model = await importModel({
        blob: staticModel ? new Blob([bytes], { type: "model/gltf-binary" }) : file,
        name, role, format: probed.format,
      }).catch(() => { throw new Error(loadFailed()); });
      if (!model || !isActive()) return;
      if (!commands.current.insertModel(model)) return;
      const animationCount = model.animationNames?.length;
      setAssetNotice(
        !model.thumbnailCapture ? t("editors.stage.ui.thumbnailFailed", { name })
          : animationCount ? t("editors.stage.ui.assetImported", { name, animationCount })
          : t("editors.stage.ui.assetImportedStatic", { name }),
      );
    } catch (reason) {
      if (isActive()) setError(stageErrorMessage(reason, loadFailed));
    }
  };

  const importBackground = async (file: File) => {
    if (backgroundImporting) return;
    setBackgroundImporting(true);
    setBackgroundNotice(t("editors.stage.ui.backgroundImporting"));
    try {
      const asset = await onImportBackground(file);
      if (!isActive()) return;
      commands.current.chooseBackground(asset);
      setBackgroundNotice(t("editors.stage.ui.backgroundImported", { name: file.name }));
    } catch (reason) {
      if (!isActive()) return;
      setBackgroundNotice(
        stageErrorMessage(reason, () => t("editors.stage.ui.backgroundImportFailed", { name: file.name })),
      );
    } finally {
      if (isActive()) setBackgroundImporting(false);
    }
  };

  const downloadDraft = () => {
    const unsaved = draft.stage.objects.filter((object) => object.kind === "gltf" && !object.asset);
    if (unsaved.length) {
      setError(
        t("editors.stage.ui.exportUnsavedImports", {
          names: unsaved.map((object) => object.name).join(", "),
        }),
      );
      return;
    }
    const json = JSON.stringify(
      {
        ...draft.stage,
        objects: draft.stage.objects.map(
          ({ source: _source, thumbnailSource: _thumbnail, ...object }) => object,
        ),
      },
      null,
      2,
    );
    downloadFile(new Blob([json], { type: "application/json" }), `${title || "director-stage"}.stage.json`);
  };
  const modelRole = useRef<StageAssetRole>("character");
  const stageInput = useFileInput("application/json,.json", t("editors.stage.ui.importAria"), importStage);
  const modelInput = useFileInput(
    ".glb,.gltf,.obj,.fbx,model/gltf-binary,model/gltf+json",
    t("editors.stage.ui.importAsset"), file => importAsset(file, modelRole.current),
  );
  const backgroundInput = useFileInput(
    "image/*,.heic,.heif", t("editors.stage.ui.backgroundAdd"), importBackground,
  );
  return {
    stageInput, modelInput, backgroundInput, downloadDraft,
    importDraft: () => stageInput.ref.current?.click(),
    assetTools: {
      backgroundNotice, backgroundImporting,
      pickBackground: () => backgroundInput.ref.current?.click(),
      chooseModel(role: StageAssetRole) {
        modelRole.current = role;
        modelInput.ref.current?.click();
      },
    },
  };
}
