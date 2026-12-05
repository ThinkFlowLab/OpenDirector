import { useEffect, useMemo, useRef } from "react";

import { currentAsset, objectVersion } from "../../backend/creationClient";
import { creationClient, CreationEditSupersededError } from "../../backend/creationClient.ts";
import { json, request } from "../../backend/api.ts";
import { creationPath } from "../../backend/creationClient.ts";
import type {
  CameraMoveRequest,
  CameraMovePreflight,
} from "../stageCameraMoves.ts";
import {
  sameLocalStage,
  type LocalStageDocument,
} from "../stageDocument.ts";
import { errorMessage } from "../../backend/api.ts";
import { getEditingState } from "../../backend/editSession.ts";

import { CreationProjection } from "../../backend/creationProjection";
import { CreationEditorSession } from "../../backend/creationEditorSession";
import { MediaPublication } from "../../backend/mediaPublication";
import { backendModel } from "../../backend/rules.ts";
import { workspaceProjection } from "../../backend/workspace";

import {
  prepareProjectEditorItem,
  resolveProjectEditorItem,
  type ProjectEditorTarget,
} from "../assistantResultEditors.ts";
import type { CanvasItem, CommandReceipt, ProjectSnapshot } from "../../contracts/generated.ts";
import { lockedNodeIds } from "../hierarchy";
import {
  assertStageStoryboard,
  sameStageStoryboard,
  type StageCutEdit,
  type StageCutReceipt,
} from "../stageStoryboard";
import type { StageShot } from "../stageDocument";
import {
  captureEditorSource,
  validateNodeActionSource,
  type LinkedMediaResult,
  type ResultSource,
} from "../linkedResults";
import {
  type CanvasDocument,
  type CanvasNode,
  type CanvasNodeData,
  type MotionData,
} from "../model";
import type { DirectorOutputPlanInput } from "../../contracts/generated.ts";
import {
  abortMotionRunsMissingNodes,
  abortMotionRunsNotInProject,
} from "../motion/motionRunStore.ts";
import { continuesOwnClip, createVideoExtensionDraft } from "../nodeActionWorkflow";
import { getNodeGenerationSettings } from "../NodeComposer";
import { resourceFromNode } from "../operations";

import { persistCurrentDocument } from "../projectManagement";
import {
  createCanvasToolTask,
  type CanvasToolId,
  type CanvasToolTask,
  type ToolParameters,
} from "../toolCatalog";

import type { WorkspaceRuntime } from "./runtimeTypes.ts";
import type { EditorMode } from "./workspaceChrome.tsx";

export function useWorkspaceEditor(rt: WorkspaceRuntime, readOnly: boolean) {
  const {
    actionNode,
    actionSession,
    backendCatalog,
    change,
    command,
    doc,
    editing,
    editorOrigin,
    editorSaving,
    editorSession,
    focusSelection,
    generationByNode,
    historyRef,
    invalidateScheduledAutosave,
    lockedIds,
    mediaPublications,
    notify,
    persist,
    quickAction,
    resultBinding,
    resultInput,
    root,
    saveQueue,
    setActionSession,
    setEditing,
    setEditorMode,
    setHistory,
    setMenu,
    setPanel,
    setPreview,
    setSelected,
    single,
    t,
  } = rt;

  useEffect(() => {
    if (actionSession && !actionNode) setActionSession(null);
  }, [actionSession, actionNode]);
  useEffect(() => () => quickAction.current?.abort(), [doc.id]);
  useEffect(() => {
    abortMotionRunsNotInProject(doc.id);
  }, [doc.id]);
  useEffect(() => {
    abortMotionRunsMissingNodes(
      doc.id,
      new Set(doc.nodes.map((node) => node.id)),
    );
  }, [doc.id, doc.nodes]);

  const motionWriteQueueRef = useRef<Promise<unknown>>(Promise.resolve());
  const backgroundMotionCommitRef = useRef(false);
  const enqueueMotionWrite = <T,>(task: () => Promise<T>): Promise<T> => {
    const run = motionWriteQueueRef.current
      .catch(() => undefined)
      .then(async () => {
        let spins = 0;
        while (editorSaving.current && spins < 200) {
          await new Promise((resolve) => setTimeout(resolve, 25));
          spins += 1;
        }
        return task();
      });
    motionWriteQueueRef.current = run.catch(() => undefined);
    return run;
  };

  useEffect(() => {
    if (readOnly || editing?.type !== "timeline" || editorSession.current) return;
    const current = historyRef.current.present;
    const node = current.nodes.find((item) => item.id === editing.id);
    if (!node) return;
    editorSession.current = new CreationEditorSession(creationClient(current.id), current, node.id);
    editorOrigin.current = captureEditorSource(current.id, node);
  }, [readOnly, editing, editorOrigin, editorSession, historyRef]);

  const resources = useMemo(
    () =>
      doc.nodes.flatMap((node) => {
        const resource = resourceFromNode(node);
        return resource ? [resource] : [];
      }),
    [doc.nodes],
  );
  const showEditor = (document: CanvasDocument, node: CanvasNode, mode: EditorMode, basis?: ProjectSnapshot, unplaced?: CanvasItem) => {
    editorSession.current = ["image", "timeline", "stack", "tool", "external"].includes(node.type)
      ? new CreationEditorSession(creationClient(document.id), document, node.id, basis, unplaced) : null;
    const source = captureEditorSource(document.id, node);
    editorOrigin.current = source;
    if (basis && (node.type === "video" || node.type === "audio"))
      mediaPublications.current.set(source, new MediaPublication(creationClient(document.id), basis, node.id, unplaced));
    setActionSession(null);
    setEditorMode(mode);
    setEditing(node);
    setMenu(null);
  };
  const openEditor = async (node: CanvasNode, mode: EditorMode = "default") => {
    if (node.type === "text" && node.data.backendAssetId && node.data.assetState !== "ready") return;
    if (readOnly) {
      if (node.type === "timeline") {
        setEditorMode("default");
        setEditing(node);
      } else if (node.type === "text" || node.data.src) {
        setPreview(node);
      }
      return;
    }
    if (node.type === "subject") return;
    if (lockedIds.has(node.id)) {
      notify(t("canvas.workspace.toast.unlockFirst"));
      return;
    }
    if (node.type === "motion" && generationByNode.has(node.id)) {
      notify(t("motion.ai.generating"));
      return;
    }
    if (node.type === "text") {
      setPreview(node);
      return;
    }
    const projectId = historyRef.current.present.id;
    if (
      ["image", "timeline", "stack", "tool", "external", "motion"].includes(node.type)
    ) {
      if (
        !(await persistCurrentDocument(
          () => historyRef.current.present,
          persist,
        ))
      ) {
        notify(t("canvas.workspace.toast.editorUnsaved"));
        return;
      }
      const current = historyRef.current.present;
      if (current.id !== projectId) return;
      node = current.nodes.find((item) => item.id === node.id)!;
      if (!node || lockedNodeIds(current.nodes).has(node.id)) return;
      // A Director Stage whose stored Storyboard is not continuous cannot be edited.
      // It is refused here, with the reason, before the editor mounts: the editor
      // builds its draft while rendering, and the canvas and the rest of the project
      // stay usable.
      if (node.type === "external" && node.data.localStage) {
        try {
          assertStageStoryboard(node.data.localStage, t);
        } catch (reason) {
          notify(errorMessage(reason));
          return;
        }
      }
    }
    showEditor(historyRef.current.present, node, mode);
  };

  // Cards and the project menu can target items outside the visible projection.
  // Hydrate the exact acknowledged item, without installing another workspace.
  const openingProjectEditor = useRef(false);
  const openProjectEditor = async (target: ProjectEditorTarget, signal?: AbortSignal) => {
    const projectId = target.kind === "media" ? target.asset.projectId : target.projectId;
    const active = () => rt.mounted.current && !signal?.aborted && !rt.switchPending.current
      && rt.doc.id === projectId && getEditingState(projectId)?.mode !== "preview" && !rt.editing;
    if (!active() || openingProjectEditor.current) throw new Error(t("canvas.workspace.error.editorUnavailable"));
    openingProjectEditor.current = true;
    try {
      if (!(await persistCurrentDocument(() => historyRef.current.present, persist)))
        throw new Error(t("canvas.workspace.toast.editorUnsaved"));
      if (!active()) return;
      const client = creationClient(projectId);
      await client.refresh();
      if (!active()) return;
      const { itemId, unplaced } = await prepareProjectEditorItem(client, target, rt.center);
      if (!active()) return;
      const snapshot = client.snapshot;
      const source = unplaced ? target : { ...target, itemId };
      const bound = resolveProjectEditorItem(snapshot, source, unplaced?.id);
      const basis = unplaced ? {
        ...snapshot, canvasItems: [...snapshot.canvasItems.filter(item => item.id !== unplaced.id), unplaced],
      } : snapshot;
      // Only this modal sees the provisional item. The workspace keeps the real projection.
      const projection = unplaced ? new CreationProjection(client) : workspaceProjection(projectId);
      const document = await projection.read(basis);
      if (!active()) return;
      const latest = resolveProjectEditorItem(client.snapshot, source, unplaced?.id);
      if ((!unplaced && !latest) || bound?.revision !== latest?.revision)
        throw new Error(t("assistant.result.editorChanged"));
      const node = document.nodes.find(candidate => candidate.id === itemId)
        ?? document.hiddenNodes?.find(candidate => candidate.id === itemId);
      if (!node) throw new Error(t("canvas.workspace.error.editorUnavailable"));
      showEditor(document, node, node.type === "audio" || node.type === "video" ? "trim" : "default", basis, unplaced);
    } finally {
      openingProjectEditor.current = false;
    }
  };

  const closeEditor = () => {
    if (editorSaving.current && !backgroundMotionCommitRef.current) return;
    setEditing(null);
    editorSession.current = null;
    editorOrigin.current = null;
  };
  const commitEditorData = async (data: Partial<CanvasNodeData>) => {
    if (editorSaving.current && backgroundMotionCommitRef.current) {
      await motionWriteQueueRef.current.catch(() => undefined);
    }
    const session = editorSession.current;
    if (!session || editorSaving.current)
      throw new Error(t("canvas.workspace.error.editorUnavailable"));
    const projectId = session.projection.client.id;
    if (historyRef.current.present.id !== projectId)
      throw new Error(t("canvas.workspace.error.editNotCommitted"));
    invalidateScheduledAutosave();
    editorSaving.current = true;
    try {
      await saveQueue.current!.wait();
      if (historyRef.current.present.id !== projectId)
        throw new Error(t("canvas.workspace.error.editNotCommitted"));
      if (!(await persist(historyRef.current.present)))
        throw new Error(t("canvas.workspace.error.editorDraftSaveFailed"));
      await session.apply(data);
      const client = session.projection.client,
        projection = workspaceProjection(projectId);
      const snapshot = client.snapshot;
      let next: CanvasDocument;
      try {
        next = await projection.read(snapshot);
      } catch {
        throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
      }
      if (historyRef.current.present.id === projectId) {
        const current = historyRef.current.present;
        const merged = {
          ...next,
          viewport: current.viewport,
          settings: current.settings,
        };
        projection.baseline = merged;
        projection.basis = snapshot;
        setHistory((history) => ({ ...history, present: merged }));
        const node = merged.nodes.find((item) => item.id === session.itemId)
          ?? merged.hiddenNodes?.find((item) => item.id === session.itemId);
        if (node) editorOrigin.current = captureEditorSource(projectId, node);
      }
      notify(t("canvas.workspace.toast.editorSaved"));
      return true;
    } finally {
      editorSaving.current = false;
      session.projection.client.install(session.projection.client.snapshot);
    }
  };
  /** Run one shared stage command within the open editor's transaction.
   * A just-saved draft already flushed the canvas. Flushing again before React
   * installs that save would compare the previous draft against the new basis. */
  const applyStageEdit = async (
    input: (
      | { type: "append"; cameraId: string; blockId: string }
      | (CameraMoveRequest & { type: "cameraMove" })
      | (StageCutEdit & {
          before: readonly StageShot[];
          draft?: Pick<CanvasNodeData, "localStage" | "stills">;
        })
    ) & { savedDraft?: boolean },
  ): Promise<
    StageCutReceipt & {
      appendedBlock?: StageShot;
      stage?: LocalStageDocument;
      stageBefore?: LocalStageDocument;
      movementCommandId?: string;
    }
  > => {
    const session: CreationEditorSession | null = editorSession.current;
    if (!session || editorSaving.current)
      throw new Error(t("canvas.workspace.error.editorUnavailable"));
    const client = session.projection.client,
      projection = session.projection;
    const projectId = client.id;
    if (historyRef.current.present.id !== projectId)
      throw new Error(t("canvas.workspace.error.editNotCommitted"));
    /** The Director Stage document bound to the edited item, at the session's basis. */
    const boundDocument = () => {
      const binding = projection.basis.canvasItems.find(
        (item) => item.id === session.itemId,
      )?.binding;
      const boundId =
        binding?.role === "editor" ? binding.objectRef.id : undefined;
      return projection.basis.editorDocuments.find((doc) => doc.id === boundId);
    };
    const initial = boundDocument();
    if (initial?.kind !== "director")
      throw new Error(t("canvas.workspace.error.editorUnavailable"));
    invalidateScheduledAutosave();
    editorSaving.current = true;
    try {
      if (!input.savedDraft && input.type !== "cameraMove") {
        await saveQueue.current!.wait();
        if (historyRef.current.present.id !== projectId)
          throw new Error(t("canvas.workspace.error.editNotCommitted"));
        if (!(await persist(historyRef.current.present)))
          throw new Error(t("canvas.workspace.error.editorDraftSaveFailed"));
      }
      const document = boundDocument();
      if (
        document?.kind !== "director" ||
        document.revision !== initial.revision ||
        (input.type !== "append" &&
          input.type !== "cameraMove" &&
          !input.draft &&
          !sameStageStoryboard(document.data.shots ?? [], input.before))
      )
        throw new Error(t("canvas.workspace.error.editNotCommitted"));
      const documentId = document.id;
      const versions = [objectVersion("editor_document", document)];
      let durationChange: StageCutReceipt["durationChange"];
      let appendedBlock: StageShot | undefined;
      let stageBefore: LocalStageDocument | undefined;
      let movementCommandId: string | undefined;
      let movementReceipt: CommandReceipt | undefined;
      if (input.type === "cameraMove") {
        const payload = {
          documentId,
          cameraId: input.cameraId,
          clip: input.clip,
          applyStartingComposition: input.applyStartingComposition,
          replacementReview: input.replacementReview,
        };
        if (
          sameLocalStage(input.stage, projection.baseline.nodes.find(node=>node.id===session.itemId)?.data.localStage ?? projection.baseline.hiddenNodes?.find(node=>node.id===session.itemId)?.data.localStage)
        ) {
          const latest = client.snapshot.editorDocuments.find(
            (d) => d.id === documentId,
          );
          if (latest?.kind !== "director")
            throw new Error(t("canvas.workspace.error.editorUnavailable"));
          const beforeCanvas=await projection.read(client.snapshot);
          stageBefore=(beforeCanvas.nodes.find(node=>node.id===session.itemId) ?? beforeCanvas.hiddenNodes?.find(node=>node.id===session.itemId))?.data.localStage;
          if(!stageBefore)throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
          // Explicit review binds this version. A stale approval is never
          // silently substituted; the server rejects it before any mutation.
          const receipt=await client.command(input.history ? (input.history.direction === "undo" ? "history.undo" : "history.redo") : input.convert ? "director.cameraMove.convert" : "director.cameraMove.put", input.history ? {targetCommandId:input.history.commandId} : input.convert ? {documentId,cameraId:input.cameraId,clipId:input.clip.id} : payload, [
            {
              objectType: "editor_document",
              id: documentId,
              revision: input.replacementReview?.version ?? document.revision,
            },
          ]);
          movementCommandId=receipt.commandId;
          movementReceipt=receipt;
        } else {
          if(input.history)throw new Error(t("canvas.workspace.error.editNotCommitted"));
          stageBefore = input.stage;
          if(input.convert){
            const beforeCanvas=await projection.read(client.snapshot);
            stageBefore=(beforeCanvas.nodes.find(node=>node.id===session.itemId) ?? beforeCanvas.hiddenNodes?.find(node=>node.id===session.itemId))?.data.localStage;
            if(!stageBefore)throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
          }
          const receipt=await session.apply(
            { localStage: input.stage },
            input.convert ? {type:"director.cameraMove.convert",payload:{documentId,cameraId:input.cameraId,clipId:input.clip.id}} : { type: "director.cameraMove.put", payload },
          );
          movementCommandId=receipt.commandId;
          movementReceipt=receipt;
        }
      } else if (input.type === "append") {
        const receipt = await client.command(
          "director.storyboard.append",
          { documentId, cameraId: input.cameraId, blockId: input.blockId },
          versions,
        );
        const operation = receipt.directorStoryboard?.find(
          (result) =>
            result.operation === "director.storyboard.append" &&
            result.documentId === documentId &&
            result.blockId === input.blockId,
        );
        const accepted = operation?.blocks.find(
          (block) => block.id === input.blockId,
        );
        if (!accepted)
          throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
        const { id, cameraId, start, duration } = accepted;
        appendedBlock = { id, cameraId, start, duration };
      } else {
        const operation =
          input.type === "reorder"
            ? ({
                type: "director.storyboard.reorder",
                payload: { documentId, blockIds: input.blockIds },
              } as const)
            : input.type === "resize"
              ? ({
                  type: "director.storyboard.resize",
                  payload: {
                    documentId,
                    blockId: input.blockId,
                    duration: input.duration,
                  },
                } as const)
              : input.type === "delete"
                ? ({
                    type: "director.storyboard.delete",
                    payload: { documentId, blockId: input.blockId },
                  } as const)
                : input.type === "setDuration"
                  ? ({
                      type: "director.duration.set",
                      payload: { documentId, duration: input.duration },
                    } as const)
                  : ({
                      type: "director.camera.delete",
                      payload: { documentId, cameraId: input.cameraId },
                    } as const);
        const receipt = input.draft
          ? // The gesture was based on locally edited times. Apply that draft and
            // its Storyboard edit together or leave both uncommitted.
            await session.apply(input.draft, operation)
          : await client.command(operation.type, operation.payload, versions);
        if (input.type === "setDuration") {
          durationChange = receipt.directorDurations?.find(
            (result) => result.documentId === documentId,
          );
          if (!durationChange)
            throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
        }
      }
      const snapshot = client.snapshot;
      const stored = snapshot.editorDocuments.find(
        (doc) => doc.id === documentId,
      );
      if (stored?.kind !== "director")
        throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
      // A replayed receipt describes its original commit. A later Agent edit
      // is authoritative current content, never this operation's undo baseline.
      if(movementReceipt?.changed.some(version => version.objectType === "editor_document" && version.id === documentId && version.revision !== stored.revision))
        throw new CreationEditSupersededError();
      // Follow only the acknowledged version before subsequent editor saves.
      projection.basis = snapshot;
      // The canvas is re-read from the refreshed snapshot, as after any editor save.
      const workspace = workspaceProjection(projectId);
      let next: CanvasDocument;
      try {
        next = await workspace.read(snapshot);
      } catch {
        throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
      }
      if (historyRef.current.present.id === projectId) {
        const current = historyRef.current.present;
        const merged = {
          ...next,
          viewport: current.viewport,
          settings: current.settings,
        };
        workspace.baseline = merged;
        workspace.basis = snapshot;
        projection.baseline = merged;
        setHistory((history) => ({ ...history, present: merged }));
        const node = merged.nodes.find((item) => item.id === session.itemId);
        if (node) editorOrigin.current = captureEditorSource(projectId, node);
      }
      return {
        shots: [...(stored.data.shots ?? [])],
        activeCameraId: stored.data.activeCameraId,
        cameraSource: stored.data.cameraSource ?? "camera",
        durationChange,
        appendedBlock,
        stageBefore,
        movementCommandId,
        stage: input.type === "cameraMove" ? (next.nodes.find(node=>node.id===session.itemId) ?? next.hiddenNodes?.find(node=>node.id===session.itemId))?.data.localStage : undefined,
      };
    } finally {
      editorSaving.current = false;
      client.install(client.snapshot);
    }
  };
  const appendStageStoryboard = async (input: {
    cameraId: string;
    blockId: string;
    savedDraft?: boolean;
  }): Promise<StageShot> => {
    const { appendedBlock } = await applyStageEdit({
      ...input,
      type: "append",
    });
    if (!appendedBlock)
      throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
    return appendedBlock;
  };
  const editStageStoryboard = (
    input: StageCutEdit & {
      before: readonly StageShot[];
      draft?: Pick<CanvasNodeData, "localStage" | "stills">;
    },
  ) => applyStageEdit(input);
  const previewStageCameraMove = async (
    input: CameraMoveRequest,
  ): Promise<CameraMovePreflight> => {
    const session: CreationEditorSession | null = editorSession.current;
    if (!session)
      throw new Error(t("canvas.workspace.error.editorUnavailable"));
    const snapshot = session.projection.basis;
    const binding = snapshot.canvasItems.find(
      (item) => item.id === session.itemId,
    )?.binding;
    const documentId =
      binding?.role === "editor" ? binding.objectRef.id : undefined;
    const result=await request<CameraMovePreflight>(
      `${creationPath(session.projection.client.id)}/queries`,
      json("POST", {
        queryId: crypto.randomUUID(),
        projectId: session.projection.client.id,
        type: "director.cameraMove.preview",
        objectId: documentId,
        cameraId: input.cameraId,
        clip: input.clip,
        applyStartingComposition: input.applyStartingComposition,
      }),
    );
    await session.projection.client.refresh();
    const latest=session.projection.client.snapshot.editorDocuments.find(doc=>doc.id===documentId);
    if(latest?.revision!==result.version)throw new Error(t("cameraMove.reviewStale"));
    return result;
  };
  const applyStageCameraMove = async (input: CameraMoveRequest) => {
    const result = await applyStageEdit({ ...input, type: "cameraMove" });
    if (!result.stage)
      throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
    return { stage: result.stage, before: result.stageBefore ?? input.stage, commandId:result.movementCommandId };
  };
  const addLinkedOutputs = async (
    source: ResultSource,
    outputs: readonly LinkedMediaResult[],
    sourceTask?: CanvasToolTask,
    directorPlan?: DirectorOutputPlanInput,
    internalOpts?: { fromMotionQueue?: boolean },
  ) => {
    if (!internalOpts?.fromMotionQueue && editorSaving.current && backgroundMotionCommitRef.current) {
      await motionWriteQueueRef.current.catch(() => undefined);
    }
    if (editorSaving.current) throw Error(t("canvas.workspace.error.editorSaving"));
    if (historyRef.current.present.id !== source.documentId)
      throw Error(t("canvas.workspace.error.resultNotCommitted"));
    invalidateScheduledAutosave();
    editorSaving.current = true;
    if (internalOpts?.fromMotionQueue) backgroundMotionCommitRef.current = true;
    try {
      await saveQueue.current!.wait();
      const current = historyRef.current.present;
      if (current.id !== source.documentId)
        throw Error(t("canvas.workspace.error.resultNotCommitted"));
      if (!(await persist(current)))
        throw Error(t("canvas.workspace.error.resultSaveFailed"));
      const client = creationClient(current.id);
      let publication = mediaPublications.current.get(source);
      if (!publication) {
        const item = client.snapshot.canvasItems.find(
          (i) => i.id === source.nodeId,
        );
        const expected = source.src && client.assetForSource(source.src);
        if (
          !item ||
          (source.src &&
            (!expected ||
              currentAsset(client.snapshot, item)?.id !== expected.id))
        )
          throw Error(t("canvas.workspace.error.sourceChanged"));
        publication = new MediaPublication(
          client,
          client.snapshot,
          source.nodeId,
        );
        mediaPublications.current.set(source, publication);
      }
      const task = sourceTask;
      const ids = await publication.publish(outputs, task, directorPlan);
      const projection = workspaceProjection(current.id);
      const snapshot = client.snapshot;
      const next = await projection.read(snapshot);
      if (historyRef.current.present.id === current.id) {
        const merged = {
          ...next,
          viewport: historyRef.current.present.viewport,
          settings: historyRef.current.present.settings,
        };
        projection.baseline = merged;
        projection.basis = snapshot;
        setHistory((h) => ({ ...h, present: merged }));
        if (editorSession.current) {
          editorSession.current.projection.baseline = merged;
          editorSession.current.projection.basis = snapshot;
        }
        if (ids.length && !editorSession.current) setSelected(ids);
      }
      notify(
        t("canvas.workspace.toast.resultsSaved", {
          count: ids.length || outputs.length,
        }),
      );
      return true;
    } finally {
      if (internalOpts?.fromMotionQueue) backgroundMotionCommitRef.current = false;
      editorSaving.current = false;
      const client = creationClient(source.documentId);
      if (client.snapshot) client.install(client.snapshot);
    }
  };
  const commitNodeMotion = (
    projectId: string,
    nodeId: string,
    motion: MotionData,
    opts?: { silent?: boolean },
  ): Promise<boolean> =>
    enqueueMotionWrite(async () => {
      if (historyRef.current.present.id !== projectId) return false;
      invalidateScheduledAutosave();
      const isBg = Boolean(opts?.silent);
      editorSaving.current = true;
      if (isBg) backgroundMotionCommitRef.current = true;
      const client = creationClient(projectId);
      try {
        await saveQueue.current!.wait();
        const current = historyRef.current.present;
        if (current.id !== projectId) return false;
        if (!current.nodes.some((item) => item.id === nodeId)) return false;
        if (!(await persist(current))) {
          throw new Error(t("canvas.workspace.error.editorDraftSaveFailed"));
        }
        const latestDoc = historyRef.current.present;
        if (latestDoc.id !== projectId) return false;
        if (!latestDoc.nodes.some((item) => item.id === nodeId)) return false;
        const nodeSession = new CreationEditorSession(client, latestDoc, nodeId);
        await nodeSession.apply({ motion });
        const projection = workspaceProjection(projectId);
        const snapshot = client.snapshot;
        let next: CanvasDocument;
        try {
          next = await projection.read(snapshot);
        } catch {
          throw new Error(t("canvas.workspace.error.editorRefreshFailed"));
        }
        if (historyRef.current.present.id === projectId) {
          const cur = historyRef.current.present;
          const merged = {
            ...next,
            viewport: cur.viewport,
            settings: cur.settings,
          };
          projection.baseline = merged;
          projection.basis = snapshot;
          setHistory((history) => ({ ...history, present: merged }));
          if (editorSession.current) {
            editorSession.current.projection.baseline = merged;
            editorSession.current.projection.basis = snapshot;
          }
          const updatedNode = merged.nodes.find((item) => item.id === nodeId);
          if (updatedNode && editorOrigin.current?.nodeId === nodeId) {
            editorOrigin.current = captureEditorSource(projectId, updatedNode);
          }
        }
        if (!opts?.silent) {
          notify(t("canvas.workspace.toast.editorSaved"));
        }
        return true;
      } finally {
        if (isBg) backgroundMotionCommitRef.current = false;
        editorSaving.current = false;
        if (client.snapshot) client.install(client.snapshot);
      }
    });

  const publishNodeMotionResult = (
    source: ResultSource,
    result: LinkedMediaResult,
  ): Promise<boolean> =>
    enqueueMotionWrite(() =>
      addLinkedOutputs(source, [result], undefined, undefined, { fromMotionQueue: true }),
    );

  const editorOutputs = (
    outputs: readonly LinkedMediaResult[],
    task?: CanvasToolTask,
  ) => {
    return editorOrigin.current
      ? addLinkedOutputs(editorOrigin.current, outputs, task)
      : false;
  };
  const sourceFor = (node: CanvasNode): ResultSource => ({
    documentId: doc.id,
    nodeId: node.id,
    kind: node.type,
    src: node.data.src,
  });
  const closeAction = () => {
    if (editorSaving.current) return;
    setActionSession(null);
    root.current?.focus({ preventScroll: true });
  };
  const openNodeAction = (tool: CanvasToolId, source = single, parameters?: ToolParameters) => {
    if (!source) return;
    const origin = sourceFor(source);
    const valid = validateNodeActionSource(historyRef.current.present, origin);
    if (valid.error) {
      notify(valid.error);
      return;
    }
    setMenu(null);
    setPanel(null);
    if (tool === "video-extend") {
      const next = createVideoExtensionDraft(
        historyRef.current.present,
        origin,
      );
      if (next.error) {
        notify(next.error);
        return;
      }
      // A model that continues its own clips (H3) extends seamlessly from cached latents.
      const draft = next.document.nodes.find((node) => node.id === next.ids[0]);
      const settings =
        draft && getNodeGenerationSettings(draft, backendCatalog.models);
      if (
        draft &&
        settings &&
        continuesOwnClip(
          source,
          creationClient(historyRef.current.present.id).snapshot?.jobs ?? [],
          settings.modelConfigId,
        ) &&
        backendModel(
          settings,
          backendCatalog.models,
        )?.inputRules.videoModes.includes("continuation")
      )
        draft.data.settings = { ...settings, videoMode: "continuation" };
      setActionSession(null);
      change(() => next.document);
      setSelected(next.ids);
      if (next.ids[0]) focusSelection(next.ids[0]);
      return;
    }
    const modalModes: Partial<Record<CanvasToolId, EditorMode>> = {
      layers: "layers",
      composition: "default",
      crop: "default",
      "audio-trim": "trim",
      "director-stage": "default",
    };
    if (modalModes[tool]) {
      openEditor(source, modalModes[tool]);
      return;
    }
    setEditing(null);
    editorOrigin.current = null;
    setActionSession({ ...origin, tool, token: crypto.randomUUID(), parameters });
    focusSelection(source.id);
  };
  const saveActionDraft = (session: ResultSource, task: CanvasToolTask) => {
    const valid = validateNodeActionSource(historyRef.current.present, session);
    if ("error" in valid || task.sourceNodeIds[0] !== session.nodeId) return;
    if (JSON.stringify(valid.node.data.taskDraft) !== JSON.stringify(task))
      command({
        type: "update-node",
        id: session.nodeId,
        patch: { data: { taskDraft: task } },
      });
  };
  const importActionResults = (
    session: ResultSource & { token: string },
    task: CanvasToolTask,
  ) => {
    const valid = validateNodeActionSource(historyRef.current.present, session);
    if (valid.error) {
      notify(valid.error);
      return;
    }
    saveActionDraft(session, task);
    resultBinding.current = {
      ...session,
      actionToken: session.token,
      task,
    };
    if (resultInput.current) {
      resultInput.current.accept = "image/*,.heic,.heif,video/*,audio/*";
      resultInput.current.click();
    }
  };
  const runQuickAction = async (
    operation: (
      source: ResultSource,
      signal: AbortSignal,
    ) => Promise<LinkedMediaResult[]>,
    tool: CanvasToolId,
    parameters: ToolParameters = {},
  ) => {
    if (!single) return;
    const source = sourceFor(single);
    const valid = validateNodeActionSource(historyRef.current.present, source);
    if (valid.error) {
      notify(valid.error);
      return;
    }
    quickAction.current?.abort();
    const controller = new AbortController();
    quickAction.current = controller;
    setActionSession(null);
    notify(t("canvas.workspace.toast.processingMedia"));
    try {
      const outputs = await operation(source, controller.signal);
      if (!controller.signal.aborted)
        await addLinkedOutputs(
          source,
          outputs,
          createCanvasToolTask(tool, [source.nodeId], parameters),
        );
    } catch (error) {
      if (!controller.signal.aborted)
        notify(error instanceof Error ? error.message : t("canvas.workspace.toast.mediaProcessFailed"));
    } finally {
      if (quickAction.current === controller) quickAction.current = null;
    }
  };

  rt.resources = resources;
  rt.openEditor = openEditor;
  rt.openProjectEditor = openProjectEditor;
  rt.closeEditor = closeEditor;
  rt.commitEditorData = commitEditorData;
  rt.appendStageStoryboard = appendStageStoryboard;
  rt.editStageStoryboard = editStageStoryboard;
  rt.commitNodeMotion = commitNodeMotion;
  rt.publishNodeMotionResult = publishNodeMotionResult;
  rt.previewStageCameraMove = previewStageCameraMove;
  rt.applyStageCameraMove = applyStageCameraMove;
  rt.addLinkedOutputs = addLinkedOutputs;
  rt.editorOutputs = editorOutputs;
  rt.sourceFor = sourceFor;
  rt.closeAction = closeAction;
  rt.openNodeAction = openNodeAction;
  rt.saveActionDraft = saveActionDraft;
  rt.importActionResults = importActionResults;
  rt.runQuickAction = runQuickAction;
}
