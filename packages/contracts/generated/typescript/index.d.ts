/* Generated from authoritative JSON Schema. Run npm run contracts:generate. */

/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreMediaKind".
 */
export type CoreMediaKind = 'text' | 'image' | 'video' | 'audio' | 'motion';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeTimelineNodeLayout".
 */
export type RuntimeTimelineNodeLayout = {
  padding: 12;
  rulerHeight: 18;
  rulerGap: 8;
  rowGap: 6;
  visualHeight: 56;
  audioHeight: 26;
  subtitleHeight: 26;
  minimumRowsHeight: 56;
  borderWidth: 1;
  toolbarHeight: 32;
  toolbarGap: 10;
  actionGap: 8;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreNodeKind".
 */
export type CoreNodeKind = 'text' | 'image' | 'video' | 'audio' | 'subject' | 'timeline' | 'motion';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunStatus".
 */
export type AssistantRunStatus =
  | 'queued'
  | 'running'
  | 'waiting_jobs'
  | 'reconciling'
  | 'stopping'
  | 'interrupted'
  | 'succeeded'
  | 'stopped'
  | 'failed'
  | 'needs_input';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreCounter".
 */
export type CoreCounter = number;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreId".
 */
export type CoreId = string;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreRevision".
 */
export type CoreRevision = number;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantComposerPart".
 */
export type AssistantComposerPart =
  | {
      type: 'text';
      text: string;
    }
  | {
      type: 'reference';
      nodeId: CoreId;
      label: string;
      kind: 'text' | 'image' | 'video' | 'audio' | 'motion' | 'timeline';
    }
  | {
      type: 'skill';
      skillId: CoreId;
      version: number;
      label: string;
    }
  | {
      type: 'motion_library';
      libraryId: CoreId;
      version: number;
      label: string;
    };
/**
 * @maxItems 1024
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantComposerParts".
 */
export type AssistantComposerParts = AssistantComposerPart[];
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreTimestamp".
 */
export type CoreTimestamp = string;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRun".
 */
export type AssistantRun = {
  runId: CoreId;
  requestId: CoreId;
  sessionId: CoreId;
  projectId: CoreId;
  revision: CoreRevision;
  input: AssistantInput;
  inputFingerprint: CoreFingerprint;
  origin: 'ui' | 'cli' | 'http' | 'internal';
  model: AssistantModelBinding;
  toolCatalog: AssistantToolCatalogBinding;
  authorization: AssistantAuthorization;
  budget: AssistantBudget;
  usage: AssistantUsage;
  status: AssistantRunStatus;
  stopRequested: boolean;
  stopReason: string | null;
  completion: 'pending' | 'complete' | 'partial' | 'none';
  summary: string;
  createdAt: CoreTimestamp;
  updatedAt: CoreTimestamp;
  finishedAt: CoreTimestamp | null;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreFingerprint".
 */
export type CoreFingerprint = string;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsMetadata".
 */
export type SkillsMetadata = {
  skillId: CoreId;
  source: 'builtin' | 'user';
  version: number;
  fingerprint: CoreFingerprint;
  name: string;
  description: string;
  resourceCount: number;
  /**
   * @maxItems 60
   */
  requiredTools: string[];
  readOnly: boolean;
  updatedAt: CoreTimestamp;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsMetadataValue".
 */
export type SkillsMetadataValue =
  | string
  | number
  | boolean
  | null
  | SkillsMetadataValue[]
  | {
      [k: string]: SkillsMetadataValue;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsName".
 */
export type AssistantToolsName =
  | 'project_overview'
  | 'node_search'
  | 'node_read'
  | 'node_history'
  | 'asset_search'
  | 'asset_read'
  | 'node_create'
  | 'text_save'
  | 'job_list'
  | 'job_get'
  | 'await_jobs'
  | 'job_cancel'
  | 'job_reconcile'
  | 'job_resume'
  | 'generation_catalog'
  | 'generation_get'
  | 'generation_save'
  | 'audio_voices'
  | 'reference_add'
  | 'reference_remove'
  | 'creation_preflight'
  | 'creation_submit'
  | 'node_select_result'
  | 'media_edit_context'
  | 'media_edit'
  | 'timeline_get'
  | 'timeline_plan'
  | 'timeline_create'
  | 'timeline_edit'
  | 'timeline_render'
  | 'history_status'
  | 'history_undo'
  | 'history_redo'
  | 'web_search'
  | 'web_read'
  | 'asset_import_url'
  | 'motion_get'
  | 'motion_edit'
  | 'motion_plan'
  | 'motion_render'
  | 'motion_extract_frame'
  | 'motion_repair_plan'
  | 'motion_repair'
  | 'motion_inspect'
  | 'motion_inspect_plan'
  | 'motion_inspection_get'
  | 'motion_library_list'
  | 'motion_library_get'
  | 'motion_library_add'
  | 'motion_library_save'
  | 'motion_library_delete';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantModelStep".
 */
export type AssistantModelStep = {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'model_step';
  sequence: CoreRevision;
  status: 'dispatched' | 'completed' | 'failed' | 'interrupted';
  request: AssistantModelRequestBasis;
  response: AssistantModelResponse | null;
  partialText: string;
  partialReasoning: string;
  error: AssistantFailure | null;
  finishedAt: CoreTimestamp | null;
  purpose?: 'execution' | 'context_summary';
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolCall".
 */
export type AssistantToolCall = {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'tool_call';
  stepId: CoreId;
  sequence: CoreRevision;
  intent: AssistantToolIntent;
  status: 'pending' | 'dispatched' | 'succeeded' | 'failed' | 'rejected' | 'not_executed' | 'unknown';
  result: {
    [k: string]: unknown;
  } | null;
  finishedAt: CoreTimestamp | null;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantOperationLink".
 */
export type AssistantOperationLink = {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'operation_link';
  callId: CoreId;
  subIndex: CoreCounter;
  operationId: CoreId;
  envelope: CommandsCommand;
  status: 'prepared' | 'dispatched' | 'settled' | 'unknown' | 'not_executed';
  receipt: CommandsReceipt | null;
  recoveryEvidence?: AssistantRecoveryEvidence | null;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsCommand".
 */
export type CommandsCommand =
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.create';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        kind: CoreNodeKind;
        title?: string;
        position: CorePosition;
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.move';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        nodeId: string;
        x: number;
        y: number;
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.set_lock';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        nodeId: string;
        locked: boolean;
      };
    }
  | CommandsNodeSaveTextCommand
  | CommandsNodeSelectResultCommand
  | CommandsGenerationSaveCommand
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'document.save';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        documentId: string;
        data: {
          [k: string]: unknown;
        };
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'creation.submit';
      expectedVersions: CommandsExpectedVersions;
      payload:
        | {
            nodeId: string;
            source: 'generation';
            specId: string;
            expectedInputFingerprint?: CoreFingerprint;
            inputResults?: {
              [k: string]: CoreId;
            };
          }
        | {
            nodeId: string;
            source: 'document';
            documentId: string;
          };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'nodes.delete';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        /**
         * @minItems 1
         */
        nodeIds: [string, ...string[]];
        impactFingerprint: string;
      };
    }
  | CommandsProjectCreateCommand
  | CommandsProjectRenameCommand
  | CommandsAssetRegisterCommand
  | CommandsProjectTrashCommand
  | CommandsProjectRestoreCommand
  | CommandsNodeRenameCommand
  | CommandsNodeResizeCommand
  | CommandsNodeVisibilityCommand
  | CommandsNodeGroupCommand
  | CommandsGroupCreateCommand
  | CommandsGroupRenameCommand
  | CommandsGroupMoveCommand
  | CommandsGroupDeleteCommand
  | CommandsNodeCreateConnectedCommand
  | CommandsNodeImportFileCommand
  | CommandsReferenceAddCommand
  | CommandsReferenceRemoveCommand
  | CommandsCanvasLayoutCommand
  | CommandsNodesAddAssetsCommand
  | CommandsNodesImportFilesCommand
  | CommandsAssetsDeleteCommand
  | JobsCancelCommand
  | JobsReconcileCommand
  | JobsResumeCommand
  | CommandsMediaEditCommand
  | CommandsTimelineCreateCommand
  | CommandsTimelineEditCommand
  | CommandsTimelineRenderCommand
  | CommandsHistoryUndoCommand
  | CommandsHistoryRedoCommand
  | CommandsAssetImportUrlCommand
  | MotionEditCommand
  | MotionRenderCommand
  | MotionExtractFrameCommand
  | MotionRepairCommand
  | MotionInspectCommand
  | MotionLibraryAddCommand
  | JobsPlanSubmitCommand;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsExpectedVersions".
 */
export type CommandsExpectedVersions = CoreObjectVersion[];
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CorePromptPart".
 */
export type CorePromptPart =
  | {
      type: 'text';
      text: string;
    }
  | {
      type: 'reference';
      referenceId: string;
    }
  | MotionLibraryPromptPart;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectMediaEditOperation".
 */
export type ProjectMediaEditOperation =
  | {
      key: 'image.transform';
      rotation: 0 | 90 | 180 | 270;
      flipHorizontal: boolean;
      flipVertical: boolean;
      rectangle: Rectangle;
    }
  | {
      key: 'media.trim';
      sourceIn: number;
      sourceOut: number;
      ticksPerSecond: 1000000;
    }
  | {
      key: 'video.extract_frames';
      /**
       * @minItems 1
       * @maxItems 5
       */
      positions:
        | [number]
        | [number, number]
        | [number, number, number]
        | [number, number, number, number]
        | [number, number, number, number, number];
      ticksPerSecond: 1000000;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsTimelineOperation".
 */
export type CommandsTimelineOperation =
  | {
      key: 'add';
      sourceNodeId: CoreId;
      sourceResultVersionId?: CoreId;
      trackId?: CoreId;
      start?: CoreCounter;
      index?: CoreCounter;
    }
  | {
      key: 'add_asset';
      assetId: CoreId;
      trackId?: CoreId;
      start?: CoreCounter;
      index?: CoreCounter;
    }
  | {
      key: 'remove';
      clipId: CoreId;
    }
  | {
      key: 'source.update';
      clipId: CoreId;
    }
  | {
      key: 'source.remove';
      sourceNodeId: CoreId;
      confirmedCount: CoreCounter;
    }
  | {
      key: 'reorder';
      clipId: CoreId;
      index: CoreCounter;
    }
  | {
      key: 'move';
      clipId: CoreId;
      start: CoreCounter;
      trackId?: CoreId;
    }
  | {
      key: 'duration';
      clipId: CoreId;
      duration: CoreCounter;
    }
  | {
      key: 'trim';
      clipId: CoreId;
      sourceIn: CoreCounter;
      sourceOut: CoreCounter;
      start?: CoreCounter;
    }
  | {
      key: 'split';
      clipId: CoreId;
      position: CoreCounter;
    }
  | {
      key: 'trim_left';
      clipId: CoreId;
      position: CoreCounter;
    }
  | {
      key: 'trim_right';
      clipId: CoreId;
      position: CoreCounter;
    }
  | {
      key: 'subtitle.edit';
      clipId: CoreId;
      text: string;
    }
  | {
      key: 'subtitle.time';
      clipId: CoreId;
      start: CoreCounter;
      end: CoreCounter;
    }
  | {
      key: 'track.add';
    }
  | {
      key: 'track.remove';
      trackId: CoreId;
      confirmed?: boolean;
    }
  | {
      key: 'track.reorder';
      trackId: CoreId;
      index: CoreCounter;
    }
  | {
      key: 'volume';
      clipId?: CoreId;
      trackId?: CoreId;
      volume: number;
      muted: boolean;
    }
  | {
      key: 'undo';
    }
  | {
      key: 'redo';
    }
  | {
      key: 'transform';
      clipId: CoreId;
      transform: ProjectTimelineMotionTransform;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsRenderDelivery".
 */
export type JobsRenderDelivery = 'video_node' | 'download';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionPatch".
 */
export type MotionPatch = MotionPatch1 & {
  format: 'motion.patch.v1';
  baseFingerprint: CoreFingerprint;
  /**
   * @maxItems 128
   */
  layers?: {
    layerId: string;
    changes: {
      label?: string;
      parentId?: string | null;
      width?: number;
      height?: number;
      start?: number;
      sourceIn?: number;
      sourceOut?: number;
      sourceDuration?: number;
      pose?: Pose;
      anchors?: Anchors;
    };
  }[];
  /**
   * @maxItems 512
   */
  calls?: {
    index: number;
    call: MotionSourceCall;
  }[];
  source?: string;
  scene?: {
    width?: number;
    height?: number;
    duration?: number;
    seed?: number;
  };
  /**
   * @minItems 1
   * @maxItems 32
   */
  removeFields?: [string, ...string[]];
};
export type MotionPatch1 =
  | {
      layers: {
        [k: string]: unknown;
      };
      [k: string]: unknown;
    }
  | {
      calls: {
        [k: string]: unknown;
      };
      [k: string]: unknown;
    }
  | {
      [k: string]: unknown;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSourceCall".
 */
export type MotionSourceCall =
  | MotionCompiledCall
  | {
      op: 'sequence';
      /**
       * @minItems 2
       * @maxItems 2
       */
      args: never[];
    };
/**
 * @minItems 1
 * @maxItems 256
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionPath".
 */
export type MotionPath = [
  never[] | never[] | never[] | never[] | never[],
  ...(never[] | never[] | never[] | never[] | never[])[]
];
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGradient".
 */
export type MotionGradient =
  | {
      type: 'linear';
      /**
       * @minItems 2
       * @maxItems 2
       */
      from: never[];
      /**
       * @minItems 2
       * @maxItems 2
       */
      to: never[];
      /**
       * @minItems 2
       * @maxItems 16
       */
      stops:
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ];
    }
  | {
      type: 'radial';
      /**
       * @minItems 3
       * @maxItems 3
       */
      from: never[];
      /**
       * @minItems 3
       * @maxItems 3
       */
      to: never[];
      /**
       * @minItems 2
       * @maxItems 16
       */
      stops:
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ]
        | [
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            },
            {
              at: number;
              color: string;
            }
          ];
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialCamera".
 */
export type MotionSpatialCamera =
  | {
      /**
       * @minItems 3
       * @maxItems 3
       */
      position: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      target: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      up: [number, number, number];
      near: number;
      far: number;
      projection: 'perspective';
      fov: number;
    }
  | {
      /**
       * @minItems 3
       * @maxItems 3
       */
      position: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      target: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      up: [number, number, number];
      near: number;
      far: number;
      projection: 'orthographic';
      height: number;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialObject".
 */
export type MotionSpatialObject =
  | {
      kind: 'group';
      parentId: string | null;
      pose: MotionSpatialPose;
    }
  | {
      kind: 'plane' | 'mesh';
      parentId: string | null;
      pose: MotionSpatialPose;
      geometry: MotionSpatialGeometry;
      material: MotionSpatialMaterial;
    }
  | {
      kind: 'points' | 'shader';
      parentId: string | null;
      pose: MotionSpatialPose;
      count: number;
      seed: number;
      distribution: MotionSpatialDistribution;
      destination: MotionSpatialDistribution;
      behavior: 'static' | 'wave' | 'orbit' | 'assemble';
      amplitude: number;
      frequency: number;
      speed: number;
      size: number;
      color: string;
      opacity: number;
    }
  | {
      kind: 'light';
      parentId: string | null;
      pose: MotionSpatialPose;
      type: 'ambient' | 'directional';
      color: string;
      intensity: number;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsReceipt".
 */
export type CommandsReceipt =
  | {
      contractVersion: 1;
      projectId: string;
      operationId: string;
      command:
        | 'node.create'
        | 'node.move'
        | 'node.set_lock'
        | 'node.save_text'
        | 'node.select_result'
        | 'generation.save'
        | 'document.save'
        | 'creation.submit'
        | 'nodes.delete'
        | 'project.create'
        | 'project.rename'
        | 'asset.register_file'
        | 'project.trash'
        | 'project.restore'
        | 'node.rename'
        | 'node.resize'
        | 'node.set_visibility'
        | 'node.set_group'
        | 'group.create'
        | 'group.rename'
        | 'group.move'
        | 'group.delete'
        | 'node.create_connected'
        | 'node.import_file'
        | 'reference.add'
        | 'reference.remove'
        | 'canvas.layout'
        | 'nodes.add_assets'
        | 'nodes.import_files'
        | 'assets.delete'
        | 'job.record_event'
        | 'job.cancel'
        | 'job.reconcile'
        | 'job.resume'
        | 'media.edit'
        | 'timeline.create'
        | 'timeline.edit'
        | 'timeline.render'
        | 'history.undo'
        | 'history.redo'
        | 'asset.import_url'
        | 'motion.edit'
        | 'motion.render'
        | 'motion.extract_frame'
        | 'motion.repair'
        | 'motion.inspect'
        | 'motion.library_add'
        | 'task.plan.submit';
      outcome: 'applied';
      changeCursor: number;
      changes: CommandsChange[];
      /**
       * @maxItems 0
       */
      jobIds: [];
      location: CommandsLocation | null;
      error: null;
    }
  | {
      contractVersion: 1;
      projectId: string;
      operationId: string;
      command:
        | 'node.create'
        | 'node.move'
        | 'node.set_lock'
        | 'node.save_text'
        | 'node.select_result'
        | 'generation.save'
        | 'document.save'
        | 'creation.submit'
        | 'nodes.delete'
        | 'project.create'
        | 'project.rename'
        | 'asset.register_file'
        | 'project.trash'
        | 'project.restore'
        | 'node.rename'
        | 'node.resize'
        | 'node.set_visibility'
        | 'node.set_group'
        | 'group.create'
        | 'group.rename'
        | 'group.move'
        | 'group.delete'
        | 'node.create_connected'
        | 'node.import_file'
        | 'reference.add'
        | 'reference.remove'
        | 'canvas.layout'
        | 'nodes.add_assets'
        | 'nodes.import_files'
        | 'assets.delete'
        | 'job.record_event'
        | 'job.cancel'
        | 'job.reconcile'
        | 'job.resume'
        | 'media.edit'
        | 'timeline.create'
        | 'timeline.edit'
        | 'timeline.render'
        | 'history.undo'
        | 'history.redo'
        | 'asset.import_url'
        | 'motion.edit'
        | 'motion.render'
        | 'motion.extract_frame'
        | 'motion.repair'
        | 'motion.inspect'
        | 'motion.library_add'
        | 'task.plan.submit';
      outcome: 'accepted';
      changeCursor: number;
      changes: CommandsChange[];
      /**
       * @minItems 1
       */
      jobIds: [string, ...string[]];
      location: CommandsLocation | null;
      error: null;
    }
  | {
      contractVersion: 1;
      projectId: string;
      operationId: string;
      command:
        | 'node.create'
        | 'node.move'
        | 'node.set_lock'
        | 'node.save_text'
        | 'node.select_result'
        | 'generation.save'
        | 'document.save'
        | 'creation.submit'
        | 'nodes.delete'
        | 'project.create'
        | 'project.rename'
        | 'asset.register_file'
        | 'project.trash'
        | 'project.restore'
        | 'node.rename'
        | 'node.resize'
        | 'node.set_visibility'
        | 'node.set_group'
        | 'group.create'
        | 'group.rename'
        | 'group.move'
        | 'group.delete'
        | 'node.create_connected'
        | 'node.import_file'
        | 'reference.add'
        | 'reference.remove'
        | 'canvas.layout'
        | 'nodes.add_assets'
        | 'nodes.import_files'
        | 'assets.delete'
        | 'job.record_event'
        | 'job.cancel'
        | 'job.reconcile'
        | 'job.resume'
        | 'media.edit'
        | 'timeline.create'
        | 'timeline.edit'
        | 'timeline.render'
        | 'history.undo'
        | 'history.redo'
        | 'asset.import_url'
        | 'motion.edit'
        | 'motion.render'
        | 'motion.extract_frame'
        | 'motion.repair'
        | 'motion.inspect'
        | 'motion.library_add'
        | 'task.plan.submit';
      outcome: 'rejected';
      changeCursor: number;
      /**
       * @maxItems 0
       */
      changes: [];
      /**
       * @maxItems 0
       */
      jobIds: [];
      location: null;
      error: CommandsError;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsRecord".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectJob".
 */
export type ProjectJob = {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  operationId: string;
  targetNodeId: CoreId | null;
  kind:
    'generation' | 'media_edit' | 'timeline_render' | 'asset_import' | 'motion_render' | 'motion_inspect' | 'task_plan';
  executorKey: string;
  inputSnapshotId: CoreId | null;
  status: JobsStatus;
  phase: string;
  progress: number | null;
  acceptedAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  submission: {
    state: 'not_submitted' | 'submitting' | 'accepted' | 'unknown';
    remoteTaskId: string | null;
  };
  checkpoint: {
    stage: string;
    attempt: number;
    recovery?: JobsRecoveryBasis;
    executionOutcome?: 'completed' | 'failed' | 'cancelled' | 'interrupted';
    outputChecks?: JobsOutputCheck[];
    registrationError?: {
      code: string;
      message: string;
    };
    download?: DownloadsReadyFile;
    importRequest?: CommandsNodesImportFilesCommand;
    motionGeneration?: MotionGenerationCheckpoint;
    motionInspection?: MotionInspectionEvidence;
    motionRenderMetrics?: {
      frames?: number;
      bytes?: number;
      frameRoundTripMilliseconds?: number;
      drawMilliseconds?: number;
      pngMilliseconds?: number;
      hashMilliseconds?: number;
      transportAndWaitMilliseconds?: number;
      streamMilliseconds?: number;
      verificationMilliseconds?: number;
      publicationMilliseconds?: number;
      compositionMilliseconds?: number;
      preparationMilliseconds?: number;
    };
    taskPlan?: JobsPlanCheckpoint;
    scheduling?: JobsSchedulingObservation;
  } | null;
  error: {
    code: string;
    message: string;
  } | null;
  cancelRequested: boolean;
  remoteCancellation: 'not_requested' | 'requested' | 'confirmed' | 'unsupported' | 'unknown';
  outputs: {
    outputIndex: number;
    asset: CoreAssetRef;
    resultVersionId: string;
    technicalCheck: {
      status: 'passed' | 'failed';
      synthetic: boolean;
    };
  }[];
  retryOfJobId?: CoreId;
  dispatch?: JobsDispatch;
  executionId?: CoreId;
  controlRequests?: JobsControlRequest[];
  networkImport?: DownloadsNetworkInput;
  delivery?: JobsRenderDownloadDelivery;
  outputNodeId?: CoreId;
  plan?: JobsPlanDefinition;
  archiveOrigin?: {
    projectId: string;
    jobId: string;
  };
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsStatus".
 */
export type JobsStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsRecoveryBasis".
 */
export type JobsRecoveryBasis =
  | {
      mode: 'restart_local';
      /**
       * @minItems 1
       */
      publicationIds?: [CoreId, ...CoreId[]];
    }
  | {
      mode: 'poll_remote';
    }
  | {
      mode: 'register_outputs';
      /**
       * @minItems 1
       */
      publicationIds: [CoreId, ...CoreId[]];
    }
  | {
      mode: 'download_outputs';
    }
  | {
      mode: 'continue_motion';
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsOutputCheck".
 */
export type JobsOutputCheck = {
  manifestId: CoreId;
  outputIndex: CoreCounter;
  fingerprint: string;
  status: 'passed' | 'failed';
  error: {
    code: string;
    message: string;
  } | null;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsDispatch".
 */
export type JobsDispatch = {
  state: 'ready' | 'held';
  reason:
    | ('host_restart' | 'executor_unavailable' | 'resume_required' | 'awaiting_registration' | 'registration_failed')
    | null;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsControlRequest".
 */
export type JobsControlRequest = {
  operationId: CoreId;
  action: 'cancel' | 'reconcile' | 'resume';
  state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
  createdAt: CoreTimestamp;
  error: {
    code: string;
    message: string;
  } | null;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsActionAvailability".
 */
export type JobsActionAvailability = {
  available: boolean;
  reason: string | null;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectEditorDocument".
 */
export type ProjectEditorDocument =
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      ownerNodeId: string;
      kind: 'subject';
      data: ProjectSubjectData;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      ownerNodeId: string;
      kind: 'media_edit';
      data: ProjectMediaEditData;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      ownerNodeId: string;
      kind: 'timeline';
      data: ProjectTimelineData;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      ownerNodeId: string;
      kind: 'subtitle';
      data: ProjectSubtitleData;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      ownerNodeId: string;
      kind: 'motion';
      data: MotionEditorData;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectMediaEditData".
 */
export type ProjectMediaEditData =
  | {
      operationKey: 'image.crop';
      parameterSchemaKey: 'example.crop.v1';
      /**
       * @minItems 1
       * @maxItems 1
       */
      sources: [CoreAssetRef];
      parameters: {
        rectangle: {
          x: number;
          y: number;
          width: number;
          height: number;
        };
      };
    }
  | {
      operationKey: 'media.trim';
      parameterSchemaKey: 'm0.trim.v1';
      /**
       * @minItems 1
       * @maxItems 1
       */
      sources: [CoreAssetRef];
      parameters: {
        sourceIn: number;
        sourceOut: number;
        ticksPerSecond: 35280000;
      };
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionOutputSettings".
 */
export type MotionOutputSettings = {
  delivery: 'image_node' | 'video_node' | 'download';
  width: number;
  height: number;
  frameRate: 30;
  frame: number | null;
  /**
   * @minItems 1
   * @maxItems 5
   */
  frames?:
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number];
  padToEven?: true;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRecord".
 */
export type AssistantRecord =
  | AssistantModelStep
  | AssistantToolCall
  | AssistantOperationLink
  | AssistantJobLink
  | AssistantReadBasis
  | AssistantSkillEvidence
  | AssistantContextCheckpoint
  | AssistantRunControl
  | AssistantJobObservation
  | AssistantJobWait;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunEvent".
 */
export type AssistantRunEvent = {
  runId: CoreId;
  projectId: CoreId;
  eventSequence: CoreRevision;
  type:
    | 'run.accepted'
    | 'run.state'
    | 'run.stop_requested'
    | 'run.interrupted'
    | 'run.finished'
    | 'model.dispatched'
    | 'model.partial'
    | 'model.completed'
    | 'model.failed'
    | 'tool.dispatched'
    | 'tool.finished'
    | 'operation.prepared'
    | 'operation.dispatched'
    | 'operation.settled'
    | 'operation.unknown'
    | 'job.linked'
    | 'job.observed'
    | 'basis.saved'
    | 'context.saved'
    | 'usage.recorded'
    | 'run.resume_accepted'
    | 'run.reconciled'
    | 'tool.recovered'
    | 'operation.reconciled'
    | 'operation.not_executed'
    | 'job.observation'
    | 'job.waiting'
    | 'job.wait_finished';
  payload: {
    [k: string]: unknown;
  };
  createdAt: CoreTimestamp;
} & AssistantRunEvent1;
export type AssistantRunEvent1 =
  | {
      type: 'run.accepted';
      payload: {
        requestId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'run.state';
      payload: {
        status: AssistantRunStatus;
        stopReason: string | null;
      };
      [k: string]: unknown;
    }
  | {
      type: 'run.stop_requested';
      payload: {};
      [k: string]: unknown;
    }
  | {
      type: 'run.interrupted';
      payload: {
        stopRequested: boolean;
      };
      [k: string]: unknown;
    }
  | {
      type: 'run.finished';
      payload: {
        status: 'succeeded' | 'stopped' | 'failed' | 'needs_input';
        completion: 'complete' | 'partial' | 'none';
      };
      [k: string]: unknown;
    }
  | {
      type: 'model.dispatched';
      payload: {
        stepId: CoreId;
        sequence: CoreRevision;
      };
      [k: string]: unknown;
    }
  | {
      type: 'model.partial';
      payload: {
        stepId: CoreId;
        textDelta: string;
        reasoningDelta: string;
      };
      [k: string]: unknown;
    }
  | {
      type: 'model.completed';
      payload: {
        stepId: CoreId;
        /**
         * @maxItems 256
         */
        callIds: CoreId[];
        toolBudgetExceeded: boolean;
      };
      [k: string]: unknown;
    }
  | {
      type: 'model.failed';
      payload: {
        stepId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'tool.dispatched';
      payload: {
        callId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'tool.finished';
      payload: {
        callId: CoreId;
        status: 'succeeded' | 'failed' | 'rejected' | 'not_executed' | 'unknown';
      };
      [k: string]: unknown;
    }
  | {
      type: 'operation.prepared';
      payload: {
        linkId: CoreId;
        operationId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'operation.dispatched';
      payload: {
        linkId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'operation.settled';
      payload: {
        linkId: CoreId;
        outcome: 'applied' | 'accepted' | 'rejected';
      };
      [k: string]: unknown;
    }
  | {
      type: 'operation.unknown';
      payload: {
        linkId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'job.linked';
      payload: {
        linkId: CoreId;
        jobId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'job.observed';
      payload: {
        linkId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'basis.saved';
      payload: {
        basisRef: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'context.saved';
      payload: {
        checkpointId: CoreId;
        contextEpoch: CoreCounter;
      };
      [k: string]: unknown;
    }
  | {
      type: 'usage.recorded';
      payload: {
        entryId: CoreId;
        activeTimeMs: CoreCounter;
      };
      [k: string]: unknown;
    }
  | {
      type: 'run.resume_accepted';
      payload: {
        controlId: CoreId;
        executionEpoch: CoreRevision;
      };
      [k: string]: unknown;
    }
  | {
      type: 'run.reconciled';
      payload: AssistantRecoverySummary;
      [k: string]: unknown;
    }
  | {
      type: 'tool.recovered';
      payload: {
        callId: CoreId;
        status: 'pending';
        reason: string;
      };
      [k: string]: unknown;
    }
  | {
      type: 'operation.reconciled';
      payload: {
        linkId: CoreId;
        found: boolean;
      };
      [k: string]: unknown;
    }
  | {
      type: 'operation.not_executed';
      payload: {
        linkId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'job.observation';
      payload: {
        recordId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'job.waiting';
      payload: {
        recordId: CoreId;
      };
      [k: string]: unknown;
    }
  | {
      type: 'job.wait_finished';
      payload: {
        recordId: CoreId;
      };
      [k: string]: unknown;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantQuery".
 */
export type AssistantQuery =
  | AssistantSessionListQuery
  | AssistantSessionGetQuery
  | AssistantSessionMessagesQuery
  | AssistantRunListQuery
  | AssistantRunGetQuery
  | AssistantRunRecordsQuery
  | AssistantRunEventsQuery
  | AssistantThreadQuery;
/**
 * @maxItems 256
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolBatch".
 */
export type AssistantToolBatch = AssistantToolIntent[];
export type AssistantToolsNodeHistoryArguments =
  | {
      nodeId: CoreId;
      mode: 'list';
      cursor?: string;
      limit?: number;
    }
  | {
      nodeId: CoreId;
      mode: 'detail';
      resultVersionId: CoreId;
      offset?: CoreCounter;
      limit?: number;
      sourceOffset?: CoreCounter;
      inputOffset?: CoreCounter;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeHistoryData".
 */
export type AssistantToolsNodeHistoryData =
  | {
      mode: 'list';
      nodeId: CoreId;
      /**
       * @maxItems 40
       */
      items: AssistantToolsHistoryItem[];
      nextCursor: string | null;
      changeCursor: CoreCounter;
    }
  | {
      mode: 'detail';
      nodeId: CoreId;
      result: AssistantToolsHistoryItem;
      asset: AssistantToolsAsset;
      assetStatus: string;
      content: AssistantToolsTextPage | null;
      source: {
        [k: string]: unknown;
      };
      changeCursor: CoreCounter;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeCreateData".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryAddData".
 */
export type AssistantToolsNodeCreateData =
  | {
      node: AssistantToolsNode;
      basisUnavailable: boolean;
    }
  | AssistantToolsDetailData;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTextSaveData".
 */
export type AssistantToolsTextSaveData =
  | {
      nodeId: CoreId;
      resultVersionId: CoreId | null;
      noChange: boolean;
      basisUnavailable: boolean;
    }
  | AssistantToolsDetailData;
export type AssistantToolsResult =
  | {
      status?: 'succeeded';
      tool?: 'asset_import_url';
      data?: AssistantToolsAssetImportUrlData;
      error?: null;
      basisRef?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'project_overview';
      data?: AssistantToolsProjectOverviewData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'node_search';
      data?: AssistantToolsNodeSearchData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'node_read';
      data?: AssistantToolsNodeReadData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'node_history';
      data?: AssistantToolsNodeHistoryData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'asset_search';
      data?: AssistantToolsAssetSearchData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'asset_read';
      data?: AssistantToolsAssetReadData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'node_create';
      data?: AssistantToolsNodeCreateData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'text_save';
      data?: AssistantToolsTextSaveData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'job_list';
      data?: AssistantToolsJobListData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'job_get';
      data?: AssistantToolsJobGetData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'await_jobs';
      data?: AssistantToolsAwaitJobsData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'job_cancel';
      data?: AssistantToolsJobCancelData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'job_reconcile';
      data?: AssistantToolsJobReconcileData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'job_resume';
      data?: AssistantToolsJobResumeData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'generation_catalog';
      status?: 'succeeded';
      data?: AssistantToolsGenerationCatalogData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'generation_get';
      status?: 'succeeded';
      data?: AssistantToolsGenerationGetData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'generation_save';
      status?: 'succeeded';
      data?: AssistantToolsGenerationSaveData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'audio_voices';
      status?: 'succeeded';
      data?: ModelsVoicesResponse;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'reference_add';
      status?: 'succeeded';
      data?: AssistantToolsReferenceAddData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'reference_remove';
      status?: 'succeeded';
      data?: AssistantToolsReferenceRemoveData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'creation_preflight';
      status?: 'succeeded';
      data?: CanvasCreationPreflightResponse;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'creation_submit';
      status?: 'succeeded';
      data?: AssistantToolsCreationSubmitData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'node_select_result';
      status?: 'succeeded';
      data?: AssistantToolsNodeSelectResultData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'media_edit_context';
      status?: 'succeeded';
      data?: AssistantToolsMediaEditContextData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'media_edit';
      status?: 'succeeded';
      data?: AssistantToolsMediaEditData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'timeline_get';
      status?: 'succeeded';
      data?: AssistantToolsTimelineGetData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'timeline_plan';
      status?: 'succeeded';
      data?: AssistantToolsTimelinePlanData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'timeline_create';
      status?: 'succeeded';
      data?: AssistantToolsTimelineCreateData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'timeline_edit';
      status?: 'succeeded';
      data?: AssistantToolsTimelineEditData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'timeline_render';
      status?: 'succeeded';
      data?: AssistantToolsTimelineRenderData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'history_status';
      status?: 'succeeded';
      data?: AssistantToolsHistoryStatusData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'history_undo';
      status?: 'succeeded';
      data?: AssistantToolsHistoryUndoData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'history_redo';
      status?: 'succeeded';
      data?: AssistantToolsHistoryRedoData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'web_search';
      data?: AssistantToolsWebSearchData;
      error?: null;
      basisRef?: null;
      operationId?: null;
      location?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'web_read';
      data?: AssistantToolsWebReadData;
      error?: null;
      basisRef?: null;
      operationId?: null;
      location?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_get';
      status?: 'succeeded';
      data?: AssistantToolsMotionGetData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_edit';
      status?: 'succeeded';
      data?: AssistantToolsMotionEditData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_plan';
      status?: 'succeeded';
      data?: AssistantToolsMotionPlanData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_render';
      status?: 'succeeded';
      data?: AssistantToolsMotionRenderData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_extract_frame';
      status?: 'succeeded';
      data?: AssistantToolsMotionExtractFrameData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'failed' | 'rejected' | 'not_executed' | 'unknown';
      data?: null;
      error?: AssistantToolsFailure;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_repair_plan';
      status?: 'succeeded';
      data?: AssistantToolsMotionRepairPlanData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_repair';
      status?: 'succeeded';
      data?: AssistantToolsMotionRepairData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_inspect_plan';
      status?: 'succeeded';
      data?: AssistantToolsMotionInspectPlanData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_inspect';
      status?: 'succeeded';
      data?: AssistantToolsMotionInspectData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'motion_library_list';
      data?: MotionLibraryListResponse;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'motion_library_get';
      data?: AssistantToolsMotionLibraryGetData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'motion_library_add';
      data?: AssistantToolsNodeCreateData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'motion_library_save';
      data?: AssistantToolsMotionLibrarySaveData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'succeeded';
      tool?: 'motion_library_delete';
      data?: AssistantToolsMotionLibraryDeleteData;
      error?: null;
      [k: string]: unknown;
    }
  | {
      tool?: 'motion_inspection_get';
      status?: 'succeeded';
      data?: AssistantToolsMotionInspectionGetData;
      error?: null;
      [k: string]: unknown;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibrarySaveData".
 */
export type AssistantToolsMotionLibrarySaveData = MotionLibraryActionResponse | AssistantToolsDetailData;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryDeleteData".
 */
export type AssistantToolsMotionLibraryDeleteData = MotionLibraryActionResponse | AssistantToolsDetailData;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreNode".
 */
export type CoreNode =
  CoreTextNode | CoreImageNode | CoreVideoNode | CoreAudioNode | CoreSubjectNode | CoreTimelineNode | CoreMotionNode;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreTextNode".
 */
export type CoreTextNode = {
  binding?: {
    role?: 'text';
    [k: string]: unknown;
  };
  [k: string]: unknown;
} & {
  id: string;
  projectId: string;
  schemaVersion: 2;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'text';
  title: string;
  presentation: CorePresentation;
  locked: boolean;
  binding: CoreBasicNodeBinding;
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreBasicNodeBinding".
 */
export type CoreBasicNodeBinding =
  | {
      role: 'text';
      generationSpecId: CoreId | null;
    }
  | {
      role: 'empty';
      generationSpecId: CoreId | null;
    }
  | {
      role: 'material';
      generationSpecId: CoreId | null;
    }
  | {
      role: 'generation';
      generationSpecId: CoreId;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreImageNode".
 */
export type CoreImageNode = {
  binding?: {
    role?: 'empty' | 'material' | 'generation';
    [k: string]: unknown;
  };
  [k: string]: unknown;
} & {
  id: string;
  projectId: string;
  schemaVersion: 2;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'image';
  title: string;
  presentation: CorePresentation;
  locked: boolean;
  binding: CoreBasicNodeBinding;
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreVideoNode".
 */
export type CoreVideoNode = {
  binding?: {
    role?: 'empty' | 'material' | 'generation';
    [k: string]: unknown;
  };
  [k: string]: unknown;
} & {
  id: string;
  projectId: string;
  schemaVersion: 2;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'video';
  title: string;
  presentation: CorePresentation;
  locked: boolean;
  binding: CoreBasicNodeBinding;
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreAudioNode".
 */
export type CoreAudioNode = {
  binding?: {
    role?: 'empty' | 'material' | 'generation';
    [k: string]: unknown;
  };
  [k: string]: unknown;
} & {
  id: string;
  projectId: string;
  schemaVersion: 2;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'audio';
  title: string;
  presentation: CorePresentation;
  locked: boolean;
  binding: CoreBasicNodeBinding;
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
export type AssistantToolsGenerationCatalogArguments = {
  [k: string]: unknown;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditIntent".
 */
export type AssistantToolsMediaEditIntent =
  | {
      key: 'image.transform';
      /**
       * Clockwise degrees; 270 means 90 counterclockwise. The crop rectangle uses pixels after rotation and flips.
       */
      rotation?: 0 | 90 | 180 | 270;
      flipHorizontal?: boolean;
      flipVertical?: boolean;
      rectangle?: Rectangle;
      /**
       * Centered crop in transformed display pixels.
       */
      aspectRatio?: string;
    }
  | {
      key: 'media.trim';
      /**
       * Seconds with at most six decimal places; the host converts to integer microseconds.
       */
      startSeconds: number;
      /**
       * Seconds with at most six decimal places; the host converts to integer microseconds.
       */
      endSeconds: number;
    }
  | {
      key: 'video.extract_frames';
      /**
       * Selection order, duplicates retained; first/last mean actual decodable frames.
       *
       * @minItems 1
       * @maxItems 5
       */
      frames:
        | [('first' | 'last') | number]
        | [('first' | 'last') | number, ('first' | 'last') | number]
        | [('first' | 'last') | number, ('first' | 'last') | number, ('first' | 'last') | number]
        | [
            ('first' | 'last') | number,
            ('first' | 'last') | number,
            ('first' | 'last') | number,
            ('first' | 'last') | number
          ]
        | [
            ('first' | 'last') | number,
            ('first' | 'last') | number,
            ('first' | 'last') | number,
            ('first' | 'last') | number,
            ('first' | 'last') | number
          ];
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectAsset".
 */
export type ProjectAsset =
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      kind: 'text';
      name: string;
      fingerprint: string;
      storageKey: string;
      metadata: Metadata;
      provenance: {
        sourceKind: 'upload' | 'manual' | 'generated' | 'edited' | 'rendered' | 'imported' | 'downloaded';
        originNode: {
          nodeId: string;
          kind: CoreNodeKind;
          titleAtCreation: string;
        };
        operationId: string;
        jobId: string | null;
        inputSnapshotId: string | null;
        sourceAssets: CoreAssetRef[];
        importSource?: ProjectImportSource;
        networkSource?: DownloadsSource;
      };
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      kind: 'image';
      name: string;
      fingerprint: string;
      storageKey: string;
      metadata: Metadata1;
      provenance: {
        sourceKind: 'upload' | 'manual' | 'generated' | 'edited' | 'rendered' | 'imported' | 'downloaded';
        originNode: {
          nodeId: string;
          kind: CoreNodeKind;
          titleAtCreation: string;
        };
        operationId: string;
        jobId: string | null;
        inputSnapshotId: string | null;
        sourceAssets: CoreAssetRef[];
        importSource?: ProjectImportSource;
        networkSource?: DownloadsSource;
      };
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      kind: 'video';
      name: string;
      fingerprint: string;
      storageKey: string;
      metadata: Metadata2;
      provenance: {
        sourceKind: 'upload' | 'manual' | 'generated' | 'edited' | 'rendered' | 'imported' | 'downloaded';
        originNode: {
          nodeId: string;
          kind: CoreNodeKind;
          titleAtCreation: string;
        };
        operationId: string;
        jobId: string | null;
        inputSnapshotId: string | null;
        sourceAssets: CoreAssetRef[];
        importSource?: ProjectImportSource;
        networkSource?: DownloadsSource;
      };
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      kind: 'audio';
      name: string;
      fingerprint: string;
      storageKey: string;
      metadata: Metadata3;
      provenance: {
        sourceKind: 'upload' | 'manual' | 'generated' | 'edited' | 'rendered' | 'imported' | 'downloaded';
        originNode: {
          nodeId: string;
          kind: CoreNodeKind;
          titleAtCreation: string;
        };
        operationId: string;
        jobId: string | null;
        inputSnapshotId: string | null;
        sourceAssets: CoreAssetRef[];
        importSource?: ProjectImportSource;
        networkSource?: DownloadsSource;
      };
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      revision: number;
      createdAt: string;
      updatedAt: string;
      kind: 'motion';
      name: string;
      fingerprint: string;
      storageKey: string;
      metadata: MotionMetadata;
      provenance: {
        sourceKind: 'upload' | 'manual' | 'generated' | 'edited' | 'rendered' | 'imported' | 'downloaded';
        originNode: {
          nodeId: string;
          kind: CoreNodeKind;
          titleAtCreation: string;
        };
        operationId: string;
        jobId: string | null;
        inputSnapshotId: string | null;
        sourceAssets: CoreAssetRef[];
        importSource?: ProjectImportSource;
        networkSource?: DownloadsSource;
      };
    };
/**
 * Seconds; host returns the actual aligned time.
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineSeconds".
 */
export type AssistantToolsTimelineSeconds = number;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineEditIntent".
 */
export type AssistantToolsTimelineEditIntent =
  | {
      key: 'add';
      sourceNodeId: CoreId;
      /**
       * basisRef returned by node_read of the source node.
       */
      sourceBasisRef: string;
      /**
       * Independent audio track only; omit for image/video/text/motion.
       */
      trackId?: string;
      /**
       * Independent audio, motion or subtitle start in seconds; omit for main visual clips.
       */
      startSeconds?: number;
      /**
       * Image/video insertion index only; omit for audio/text/motion.
       */
      index?: number;
    }
  | {
      key: 'add_asset';
      assetId: CoreId;
      /**
       * Independent audio track only; omit for image/video/text/motion.
       */
      trackId?: string;
      /**
       * Independent audio, motion or subtitle start in seconds; omit for main visual clips.
       */
      startSeconds?: number;
      /**
       * Image/video insertion index only; omit for audio/text/motion.
       */
      index?: number;
    }
  | {
      key: 'remove';
      clipId: CoreId;
    }
  | {
      key: 'source.update';
      clipId: CoreId;
      /**
       * basisRef returned by node_read of the source node.
       */
      sourceBasisRef: string;
    }
  | {
      key: 'source.remove';
      sourceNodeId: CoreId;
      confirmedCount: CoreCounter;
    }
  | {
      key: 'reorder';
      clipId: CoreId;
      index: CoreCounter;
    }
  | {
      key: 'move';
      clipId: CoreId;
      /**
       * Independent audio, motion or subtitle start in seconds; omit for main visual clips.
       */
      startSeconds: number;
      trackId?: CoreId;
    }
  | {
      key: 'duration';
      clipId: CoreId;
      /**
       * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
       */
      durationSeconds: number;
    }
  | {
      key: 'trim';
      clipId: CoreId;
      /**
       * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
       */
      sourceInSeconds: number;
      /**
       * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
       */
      sourceOutSeconds: number;
      /**
       * Independent audio, motion or subtitle start in seconds; omit for main visual clips.
       */
      startSeconds?: number;
    }
  | {
      key: 'split';
      clipId: CoreId;
      /**
       * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
       */
      positionSeconds: number;
    }
  | {
      key: 'trim_left';
      clipId: CoreId;
      /**
       * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
       */
      positionSeconds: number;
    }
  | {
      key: 'trim_right';
      clipId: CoreId;
      /**
       * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
       */
      positionSeconds: number;
    }
  | {
      key: 'subtitle.edit';
      clipId: CoreId;
      text: string;
    }
  | {
      key: 'subtitle.time';
      clipId: CoreId;
      /**
       * Independent audio, motion or subtitle start in seconds; omit for main visual clips.
       */
      startSeconds: number;
      /**
       * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
       */
      endSeconds: number;
    }
  | {
      key: 'track.add';
    }
  | {
      key: 'track.remove';
      trackId: CoreId;
      confirmed?: boolean;
    }
  | {
      key: 'track.reorder';
      trackId: CoreId;
      index: CoreCounter;
    }
  | ({
      [k: string]: unknown;
    } & {
      key: 'volume';
      clipId?: CoreId;
      trackId?: CoreId;
      volume: number;
      muted: boolean;
    })
  | {
      key: 'undo';
    }
  | {
      key: 'redo';
    }
  | {
      key: 'transform';
      clipId: CoreId;
      transform: ProjectTimelineMotionTransform;
    };
export type AssistantToolsWebSearchArguments = {
  [k: string]: unknown;
};
export type AssistantToolsWebReadArguments = {
  [k: string]: unknown;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasQuery".
 */
export type CanvasQuery =
  | CanvasGetQuery
  | CanvasResultsQuery
  | CanvasCapabilitiesQuery
  | CanvasDeletePreviewQuery
  | CanvasTextImportPreviewQuery
  | CanvasImportFilePreviewQuery
  | FilesAssetListQuery
  | FilesAssetGetQuery
  | FilesAssetUsagesQuery
  | CanvasSearchQuery
  | FilesAssetSummaryQuery
  | CanvasReferenceStatusQuery
  | CanvasReferenceCandidatesQuery
  | CanvasCreationPreflightQuery
  | CanvasGenerationGetQuery
  | FilesAssetDeletePreviewQuery
  | CanvasResultDetailQuery
  | CanvasEditorContextQuery
  | CanvasDocumentGetQuery
  | JobsQuery
  | CanvasGenerationCatalogQuery
  | SyncDeltaQuery
  | CanvasMediaEditContextQuery
  | CanvasTimelineGetQuery
  | CanvasTimelinePlanQuery
  | CanvasHistoryListQuery
  | CanvasHistoryStatusQuery
  | MotionGetQuery
  | MotionPlanQuery
  | MotionAssetQuery
  | MotionRepairPlanQuery
  | MotionInspectPlanQuery
  | MotionInspectionQuery;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesUploadKind".
 */
export type FilesUploadKind = 'text' | 'image' | 'video' | 'audio' | 'motion';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsQuery".
 */
export type JobsQuery = JobsListQuery | JobsGetQuery | JobsWaitQuery;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesUploadReceipt".
 */
export type FilesUploadReceipt =
  | {
      contractVersion: 1;
      projectId: CoreId;
      importToken: CoreId;
      kind: 'text';
      fingerprint: CoreFingerprint;
      metadata: {
        mimeType: string;
        sizeBytes: number;
        encoding: 'utf-8';
        format: 'plain' | 'markdown';
      };
      createdAt: CoreTimestamp;
    }
  | {
      contractVersion: 1;
      projectId: CoreId;
      importToken: CoreId;
      kind: 'image';
      fingerprint: CoreFingerprint;
      metadata: {
        mimeType: string;
        sizeBytes: number;
        width: number;
        height: number;
        displayAspectRatio?: CoreRational;
        displaySize?: {
          width: number;
          height: number;
        };
      };
      createdAt: CoreTimestamp;
    }
  | {
      contractVersion: 1;
      projectId: CoreId;
      importToken: CoreId;
      kind: 'video';
      fingerprint: CoreFingerprint;
      metadata: {
        mimeType: string;
        sizeBytes: number;
        width: number;
        height: number;
        duration: {
          ticks: number;
          ticksPerSecond: number;
        };
        frameRate: CoreRational;
        hasAudio: boolean;
        displayAspectRatio?: CoreRational;
        displaySize?: {
          width: number;
          height: number;
        };
      };
      createdAt: CoreTimestamp;
    }
  | {
      contractVersion: 1;
      projectId: CoreId;
      importToken: CoreId;
      kind: 'audio';
      fingerprint: CoreFingerprint;
      metadata: {
        mimeType: string;
        sizeBytes: number;
        duration: {
          ticks: number;
          ticksPerSecond: number;
        };
        sampleRate: number;
        channels: number;
      };
      createdAt: CoreTimestamp;
    }
  | {
      contractVersion: 1;
      projectId: CoreId;
      importToken: CoreId;
      kind: 'motion';
      fingerprint: CoreFingerprint;
      metadata: MotionMetadata;
      createdAt: CoreTimestamp;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasResultAssetStatus".
 */
export type CanvasResultAssetStatus = 'available' | 'deleted' | 'missing' | 'corrupt' | 'unavailable' | 'not_ready';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsRecoveryMode".
 */
export type JobsRecoveryMode =
  'restart_local' | 'poll_remote' | 'register_outputs' | 'download_outputs' | 'continue_motion';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsLegacyCommand".
 */
export type CommandsLegacyCommand =
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.create';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        kind: CoreNodeKind;
        title: string;
        position: CorePosition;
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.move';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        nodeId: string;
        x: number;
        y: number;
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.set_lock';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        nodeId: string;
        locked: boolean;
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.save_text';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        nodeId: string;
        text: string;
        baseResultVersionId: string | null;
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'node.select_result';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        nodeId: string;
        resultVersionId: string;
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'generation.save';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        nodeId: string;
        specId: string;
        promptParts: CorePromptPart[];
        modelBinding: CoreModelBinding | null;
        parameterSchemaKey: string | null;
        parameters: {
          [k: string]: unknown;
        };
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'document.save';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        documentId: string;
        data: {
          [k: string]: unknown;
        };
      };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'creation.submit';
      expectedVersions: CommandsExpectedVersions;
      payload:
        | {
            nodeId: string;
            source: 'generation';
            specId: string;
            expectedInputFingerprint?: CoreFingerprint;
          }
        | {
            nodeId: string;
            source: 'document';
            documentId: string;
          };
    }
  | {
      contractVersion: 1;
      operationId: string;
      projectId: string;
      command: 'nodes.delete';
      expectedVersions: CommandsExpectedVersions;
      payload: {
        /**
         * @minItems 1
         */
        nodeIds: [string, ...string[]];
        impactFingerprint: string;
      };
    }
  | CommandsProjectCreateCommand
  | CommandsProjectRenameCommand
  | CommandsAssetRegisterCommand
  | CommandsProjectTrashCommand
  | CommandsProjectRestoreCommand
  | CommandsAssetImportUrlCommand;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsReplayableCommand".
 */
export type CommandsReplayableCommand = CommandsCommand | CommandsLegacyCommand;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyTextNode".
 */
export type CoreLegacyTextNode = {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'text';
  title: string;
  presentation: CoreLegacyPresentation;
  locked: boolean;
  binding:
    | {
        role: 'empty';
      }
    | {
        role: 'material';
      }
    | {
        role: 'generation';
        generationSpecId: string;
      };
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyImageNode".
 */
export type CoreLegacyImageNode = {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'image';
  title: string;
  presentation: CoreLegacyPresentation;
  locked: boolean;
  binding:
    | {
        role: 'empty';
      }
    | {
        role: 'material';
      }
    | {
        role: 'generation';
        generationSpecId: string;
      };
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyVideoNode".
 */
export type CoreLegacyVideoNode = {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'video';
  title: string;
  presentation: CoreLegacyPresentation;
  locked: boolean;
  binding:
    | {
        role: 'empty';
      }
    | {
        role: 'material';
      }
    | {
        role: 'generation';
        generationSpecId: string;
      };
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyAudioNode".
 */
export type CoreLegacyAudioNode = {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'audio';
  title: string;
  presentation: CoreLegacyPresentation;
  locked: boolean;
  binding:
    | {
        role: 'empty';
      }
    | {
        role: 'material';
      }
    | {
        role: 'generation';
        generationSpecId: string;
      };
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyNode".
 */
export type CoreLegacyNode =
  | CoreLegacyTextNode
  | CoreLegacyImageNode
  | CoreLegacyVideoNode
  | CoreLegacyAudioNode
  | CoreLegacySubjectNode
  | CoreLegacyTimelineNode;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesPublicationCommand".
 */
export type FilesPublicationCommand =
  CommandsAssetRegisterCommand | CommandsNodeSaveTextCommand | CommandsNodeImportFileCommand | MotionEditCommand;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetUsage".
 */
export type FilesAssetUsage =
  | {
      type: 'current_node' | 'result_version';
      nodeId: CoreId;
      nodeTitle: string | null;
      nodeState: 'visible' | 'hidden' | 'deleted';
      resultVersionId: CoreId;
      sequence: CoreCounter;
    }
  | {
      type: 'dependency';
      collection: string;
      objectId: CoreId;
      field: string;
      usage: string;
      nodeId: CoreId | null;
      jobIds: CoreId[];
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesFileImportPolicy".
 */
export type FilesFileImportPolicy = {
  extensions: {
    text: ['txt', 'md'];
    image: ['png', 'jpg', 'jpeg', 'webp'];
    video: ['mp4', 'webm'];
    audio: ['wav', 'mp3', 'ogg', 'flac'];
  };
  maxFiles: 200;
  maxFileBytes: 2147483648;
  maxBatchBytes: 8589934592;
  codecs: {
    'video/mp4': {video: ['h264']; audio: ['aac', 'mp3']};
    'video/webm': {video: ['vp8', 'vp9', 'av1']; audio: ['opus', 'vorbis']};
    'audio/wav': {audio: ['pcm_u8', 'pcm_s16le', 'pcm_s24le', 'pcm_s32le', 'pcm_f32le', 'pcm_f64le']};
    'audio/mpeg': {audio: ['mp3']};
    'audio/ogg': {audio: ['vorbis', 'opus']};
    'audio/flac': {audio: ['flac']};
  };
};
export type Issues = {
  directory: string;
  code: string;
  message: string;
}[];
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectDocumentVersion".
 */
export type ProjectDocumentVersion =
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      createdAt: string;
      documentId: string;
      ownerNodeId: string;
      kind: 'subject';
      documentRevision: number;
      data: ProjectSubjectData;
      operationId: string;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      createdAt: string;
      documentId: string;
      ownerNodeId: string;
      kind: 'media_edit';
      documentRevision: number;
      data: ProjectMediaEditData;
      operationId: string;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      createdAt: string;
      documentId: string;
      ownerNodeId: string;
      kind: 'timeline';
      documentRevision: number;
      data: ProjectTimelineData;
      operationId: string;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      createdAt: string;
      documentId: string;
      ownerNodeId: string;
      kind: 'subtitle';
      documentRevision: number;
      data: ProjectSubtitleData;
      operationId: string;
    }
  | {
      id: string;
      projectId: string;
      schemaVersion: 1;
      createdAt: string;
      documentId: string;
      ownerNodeId: string;
      kind: 'motion';
      documentRevision: number;
      data: MotionEditorData;
      operationId: string;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsControlCommand".
 */
export type JobsControlCommand = JobsCancelCommand | JobsReconcileCommand | JobsResumeCommand;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsKind".
 */
export type ModelsKind = 'text' | 'image' | 'video' | 'audio';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsAction".
 */
export type ModelsAction =
  ModelsSave | ModelsDelete | ModelsDefault | ModelsDiscover | ModelsTest | ModelsOperation | ModelsVoices;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsActionResponse".
 */
export type ModelsActionResponse =
  | ModelsMutationResponse
  | ModelsDiscoveryResponse
  | ModelsTestResponse
  | ModelsOperationResponse
  | ModelsVoicesResponse;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsChatEvent".
 */
export type ModelsChatEvent =
  | {
      type: 'started';
      sessionId: string;
      requestId: string;
      modelId: string;
    }
  | {
      type: 'delta';
      content: string;
      reasoning: string;
    }
  | {
      type: 'finished';
      session: ModelsSession;
      usage: {
        [k: string]: unknown;
      };
      finishReason: string;
    };
export type NoName = 'text_to_image' | 'image_edit';
export type NoName1 = 'auto' | '1:1' | '3:4' | '16:9' | '4:3' | '9:16' | '2:3' | '3:2' | '21:9';
export type NoName2 = '1K' | '2K' | '4K';
export type NoName3 = 'Chinese (Mandarin)_Reliable_Executive';
export type NoName4 = 'Chinese (Mandarin)_News_Anchor';
export type NoName5 = 'Chinese (Mandarin)_Gentleman';
export type NoName6 = 'Chinese (Mandarin)_Warm_Bestie';
export type NoName7 = 'Chinese (Mandarin)_Male_Announcer';
export type NoName8 = 'Chinese (Mandarin)_Sweet_Lady';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorCamera".
 */
export type MotionAuthorCamera =
  | {
      /**
       * @minItems 3
       * @maxItems 3
       */
      position: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      target: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      up?: [number, number, number];
      near?: number;
      far?: number;
      projection: 'perspective';
      fov?: number;
    }
  | {
      /**
       * @minItems 3
       * @maxItems 3
       */
      position: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      target: [number, number, number];
      /**
       * @minItems 3
       * @maxItems 3
       */
      up?: [number, number, number];
      near?: number;
      far?: number;
      projection: 'orthographic';
      height?: number;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorObject".
 */
export type MotionAuthorObject =
  | {
      kind: 'group';
      parentId?: string | null;
      pose?: MotionAuthorSpatialPose;
    }
  | {
      kind: 'plane' | 'mesh';
      parentId?: string | null;
      pose?: MotionAuthorSpatialPose;
      geometry: MotionAuthorGeometry;
      material: MotionAuthorMaterial;
    }
  | {
      kind: 'points' | 'shader';
      parentId?: string | null;
      pose?: MotionAuthorSpatialPose;
      count: number;
      seed: number;
      distribution: MotionSpatialDistribution;
      destination: MotionSpatialDistribution;
      behavior: 'static' | 'wave' | 'orbit' | 'assemble';
      amplitude: number;
      frequency: number;
      speed: number;
      size: number;
      color: string;
      opacity: number;
    }
  | {
      kind: 'light';
      parentId?: string | null;
      pose?: MotionAuthorSpatialPose;
      type: 'ambient' | 'directional';
      color: string;
      intensity: number;
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorCall".
 */
export type MotionAuthorCall =
  | {
      op: 'rect';
      x: number;
      y: number;
      width: number;
      height: number;
      radius?: number;
      fill: MotionPaint;
    }
  | {
      op: 'oval';
      cx: number;
      cy: number;
      rx: number;
      ry: number;
      fill: MotionPaint;
    }
  | {
      op: 'text';
      x: number;
      baseline: number;
      size: number;
      text: string;
      fill: MotionPaint;
    }
  | {
      op: 'line';
      /**
       * @minItems 4
       * @maxItems 64
       */
      points: [number, number, number, number, ...number[]];
      thickness: number;
      stroke: MotionPaint;
    }
  | {
      op: 'image';
      resource: string;
      x: number;
      y: number;
      width: number;
      height: number;
    }
  | {
      op: 'rayburst';
      x: number;
      y: number;
      radius: number;
      count: number;
      fill: MotionPaint;
    }
  | {
      op: 'path';
      segments: MotionPath;
      fill?: 'none' | MotionPaint;
      stroke?: 'none' | MotionPaint;
      thickness?: number;
    }
  | {
      op: 'clip';
      segments: MotionPath;
    }
  | {
      op: 'shadow';
      offsetX: number;
      offsetY: number;
      radius: number;
      color: string;
    }
  | {
      op: 'blur';
      radius: number;
    }
  | {
      op: 'style';
      spec: MotionLayerStyle;
    }
  | {
      op: 'sample';
      spec: MotionSampleEffect;
    }
  | {
      op: 'noise';
      spec: MotionNoiseEffect;
    }
  | {
      op: 'follow';
      segments: MotionPath;
    }
  | {
      op: 'sequence';
      spec: MotionSequence;
    }
  | {
      op: 'tween';
      /**
       * color or a registered scalar property; values and target compatibility are checked by the compiler.
       */
      property:
        | 'offsetX'
        | 'offsetY'
        | 'zoom'
        | 'angle'
        | 'opacity'
        | 'progress'
        | 'scaleX'
        | 'scaleY'
        | 'width'
        | 'height'
        | 'radius'
        | 'reveal'
        | 'blur'
        | 'textProgress'
        | 'counter'
        | 'dashOffset'
        | 'pathProgress'
        | 'sampleProgress'
        | 'noiseProgress'
        | 'color';
      from: number | string | [number, number] | [number, number, number];
      to: number | string | [number, number] | [number, number, number];
      startFrame?: number;
      endFrame?: number;
      ease?: 'expo.out' | 'linear' | 'power2.inOut' | 'power2.out' | 'power3.out' | 'sine.inOut' | 'sine.out';
    }
  | {
      op: 'viewport';
      camera: MotionAuthorCamera;
    }
  | {
      op: 'object';
      objectId: string;
      spec: MotionAuthorObject;
    }
  | {
      op: 'spatial';
      target: string;
      property: MotionSpatialProperty;
      from: number | string | [number, number] | [number, number, number];
      to: number | string | [number, number] | [number, number, number];
      startFrame?: number;
      endFrame?: number;
      ease?: 'linear' | 'power2.out' | 'power2.inOut' | 'sine.inOut';
    };
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionPaint".
 */
export type MotionPaint = string | MotionGradient;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialProperty".
 */
export type MotionSpatialProperty =
  'position' | 'rotation' | 'scale' | 'opacity' | 'target' | 'fov' | 'height' | 'progress' | 'brightness' | 'size';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionTweenProperty".
 */
export type MotionTweenProperty =
  | 'offsetX'
  | 'offsetY'
  | 'zoom'
  | 'angle'
  | 'opacity'
  | 'progress'
  | 'scaleX'
  | 'scaleY'
  | 'width'
  | 'height'
  | 'radius'
  | 'reveal'
  | 'blur'
  | 'textProgress'
  | 'counter'
  | 'dashOffset'
  | 'pathProgress'
  | 'sampleProgress'
  | 'noiseProgress'
  | 'color';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionTweenEase".
 */
export type MotionTweenEase =
  'expo.out' | 'linear' | 'power2.inOut' | 'power2.out' | 'power3.out' | 'sine.inOut' | 'sine.out';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialEase".
 */
export type MotionSpatialEase = 'linear' | 'power2.out' | 'power2.inOut' | 'sine.inOut';
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveFilename".
 */
export type ProjectArchiveFilename = string;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsAction".
 */
export type SkillsAction = SkillsRegisterRequest | SkillsImportRequest | SkillsCopyRequest | SkillsDeleteRequest;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncTextDraft".
 */
export type SyncTextDraft = SyncLegacyTextDraft | SyncTextDraftV2;
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebSearchArguments".
 */
export type WebSearchArguments = {
  query?: string;
  /**
   * @maxItems 5
   */
  domains?:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string];
  freshness?: 'any' | 'day' | 'week' | 'month' | 'year';
  cursor?: string;
  limit?: number;
} & WebSearchArguments1;
export type WebSearchArguments1 = {
  [k: string]: unknown;
};
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebReadArguments".
 */
export type WebReadArguments = {
  url?: string;
  cursor?: string;
  limit?: number;
} & WebReadArguments1;
export type WebReadArguments1 = {
  [k: string]: unknown;
};
export type WebRequest =
  | {
      operation?: 'web.search';
      arguments?: WebSearchArguments;
      [k: string]: unknown;
    }
  | {
      operation?: 'web.read';
      arguments?: WebReadArguments;
      [k: string]: unknown;
    };
export type WebRequestResponse =
  | {
      status?: 'succeeded';
      data?: {
        [k: string]: unknown;
      };
      error?: null;
      [k: string]: unknown;
    }
  | {
      status?: 'failed';
      data?: null;
      error?: WebFailure;
      [k: string]: unknown;
    }
  | {
      status?: 'dispatched';
      data?: null;
      error?: null;
      [k: string]: unknown;
    };

export interface UrnOpendirectorContractsV1Bundle {
  contractVersion: 1;
  nodeTypes: RuntimeNodeTypeInfo[];
  capabilities: RuntimeCapabilityInfo[];
  projectFormats?: 2[];
  documentEditors?: RuntimeDocumentEditor[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeNodeTypeInfo".
 */
export interface RuntimeNodeTypeInfo {
  definition: RuntimeNodeTypeDefinition;
  availability: RuntimeAvailability;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeNodeTypeDefinition".
 */
export interface RuntimeNodeTypeDefinition {
  kind: string;
  displayName: string;
  nodeSchemaRef: string;
  /**
   * @minItems 1
   */
  allowedBindings: [
    'empty' | 'material' | 'generation' | 'editor' | 'text',
    ...('empty' | 'material' | 'generation' | 'editor' | 'text')[]
  ];
  primaryDocumentKinds: string[];
  resultKinds: CoreMediaKind[];
  capabilityKeys: string[];
  initialBinding?: {
    role: 'text' | 'empty';
    generationSpecId: null;
  };
  /**
   * Derived generation-reference target kinds from registered participation and binding capabilities; not a model input compatibility list.
   */
  referenceTargets?: string[];
  sizing?: {
    mode: 'free' | 'content_aspect' | 'fixed' | 'timeline_tracks';
    initialSize: {
      width: number;
      height: number;
    };
    minWidth?: number;
    minHeight?: number;
    timelineLayout?: RuntimeTimelineNodeLayout;
    displayScale?: number;
  };
  createCommand?: string;
  inputKinds?: string[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeAvailability".
 */
export interface RuntimeAvailability {
  available: boolean;
  reason: string | null;
  plannedMilestone: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeCapabilityInfo".
 */
export interface RuntimeCapabilityInfo {
  key: string;
  kind: 'query' | 'command';
  schemaRef: string | null;
  availability: RuntimeAvailability;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeDocumentEditor".
 */
export interface RuntimeDocumentEditor {
  nodeKind: CoreNodeKind;
  documentKind: string;
  operationKey: string;
  readQuery: 'document.get';
  saveCommand: string | null;
  executeCommand: string | null;
  availability: RuntimeAvailability;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantBudget".
 */
export interface AssistantBudget {
  modelRequests: number;
  toolCalls: number;
  jobs: number;
  modelTimeoutMs: number;
  activeTimeMs: number;
  wallTimeMs: number;
  toolResultBytes: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantUsage".
 */
export interface AssistantUsage {
  modelRequests: CoreCounter;
  toolCalls: CoreCounter;
  jobs: CoreCounter;
  activeTimeMs: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantModelBinding".
 */
export interface AssistantModelBinding {
  modelId: CoreId;
  connectionId: CoreId;
  modelRevision: CoreRevision;
  providerId: string;
  modelName: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolCatalogBinding".
 */
export interface AssistantToolCatalogBinding {
  version: string;
  /**
   * @maxItems 256
   */
  toolNames: string[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantAuthorization".
 */
export interface AssistantAuthorization {
  mode: 'read' | 'write';
  /**
   * @maxItems 256
   */
  toolNames: string[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantNodeReference".
 */
export interface AssistantNodeReference {
  nodeId: CoreId;
  resultVersionId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantInput".
 */
export interface AssistantInput {
  contractVersion: 1;
  projectId: CoreId;
  sessionId: CoreId;
  requestId: CoreId;
  text: string;
  /**
   * @maxItems 64
   */
  references: AssistantNodeReference[];
  previousRunId: CoreId | null;
  skill?: SkillsSelection | null;
  parts?: AssistantComposerParts;
  /**
   * @maxItems 64
   */
  motionLibraries?: MotionLibrarySelection[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsSelection".
 */
export interface SkillsSelection {
  skillId: CoreId;
  version: number | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibrarySelection".
 */
export interface MotionLibrarySelection {
  libraryId: CoreId;
  version: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSession".
 */
export interface AssistantSession {
  sessionId: CoreId;
  projectId: CoreId;
  revision: CoreRevision;
  title: string;
  draft: AssistantComposerDraft;
  contextEpoch: CoreCounter;
  createdAt: CoreTimestamp;
  updatedAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantComposerDraft".
 */
export interface AssistantComposerDraft {
  parts: AssistantComposerParts;
  modelId: CoreId | null;
  mode: 'read' | 'write';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSkillInput".
 */
export interface AssistantSkillInput {
  skillId: string;
  version: string;
  source: string;
  instructions: string;
  /**
   * @maxItems 64
   */
  resources: {
    resourceId: string;
    fingerprint: CoreFingerprint;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSkillEvidence".
 */
export interface AssistantSkillEvidence {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'skill_evidence';
  input: AssistantSkillInput;
  fingerprint: CoreFingerprint;
  snapshot?: SkillsGetResponse;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsGetResponse".
 */
export interface SkillsGetResponse {
  contractVersion: 1;
  skill: SkillsMetadata;
  document: SkillsDocument;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsDocument".
 */
export interface SkillsDocument {
  name: string;
  description: string;
  instructions: string;
  /**
   * @maxItems 32
   */
  resources: SkillsResource[];
  /**
   * @maxItems 60
   */
  requiredTools: string[];
  extraMetadata?: {
    [k: string]: SkillsMetadataValue;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsResource".
 */
export interface SkillsResource {
  path: string;
  content: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantReadBasis".
 */
export interface AssistantReadBasis {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'read_basis';
  /**
   * @maxItems 256
   */
  objectVersions: CoreObjectVersion[];
  /**
   * @maxItems 256
   */
  selections: {
    nodeId: CoreId;
    resultVersionId: CoreId | null;
    selectionRevision: CoreCounter;
  }[];
  snapshot: {
    [k: string]: unknown;
  };
  fingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreObjectVersion".
 */
export interface CoreObjectVersion {
  objectType:
    | 'project'
    | 'node'
    | 'group'
    | 'asset'
    | 'generation_spec'
    | 'reference'
    | 'editor_document'
    | 'job'
    | 'history_state';
  id: string;
  revision: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantContextCheckpoint".
 */
export interface AssistantContextCheckpoint {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'context_checkpoint';
  contextEpoch: CoreCounter;
  summary: string;
  /**
   * @maxItems 256
   */
  basisRefs: CoreId[];
  /**
   * @maxItems 256
   */
  skillEvidenceIds: CoreId[];
  /**
   * @maxItems 256
   */
  pendingCallIds: CoreId[];
  /**
   * @maxItems 256
   */
  jobIds: CoreId[];
  fingerprint: CoreFingerprint;
  coverage?: AssistantContextCoverage & {
    summaryStepId?: CoreId;
    [k: string]: unknown;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantContextCoverage".
 */
export interface AssistantContextCoverage {
  /**
   * @maxItems 16384
   */
  groupIds: string[];
  sourceFingerprint: CoreFingerprint;
  /**
   * @maxItems 4096
   */
  userInputs: {
    runId: CoreId;
    textFingerprint: CoreFingerprint;
  }[];
  summaryStepId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantModelRequestBasis".
 */
export interface AssistantModelRequestBasis {
  contextEpoch: CoreCounter;
  /**
   * @maxItems 512
   */
  messages: {
    [k: string]: unknown;
  }[];
  /**
   * @maxItems 256
   */
  basisRefs: CoreId[];
  /**
   * @maxItems 256
   */
  skillEvidenceIds: CoreId[];
  toolCatalogVersion: string;
  compaction?: AssistantContextCoverage & {
    summaryStepId?: null;
    [k: string]: unknown;
  };
  /**
   * @maxItems 256
   */
  mediaInputs?: {
    messageIndex: number;
    runId: CoreId;
    readBasisId: CoreId;
  }[];
  contextBudget?: AssistantContextBudget;
  /**
   * @maxItems 1
   */
  toolProjections?:
    | []
    | [
        {
          basisRef: CoreId;
          descriptor: AssistantToolsDescriptor;
        }
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantContextBudget".
 */
export interface AssistantContextBudget {
  workingInputTokens: number;
  inputTokenLimit: number;
  outputTokenReserve: number;
  safetyTokenReserve: number;
  estimatedInputTokens: number;
  requestTextBytes: number;
  requestByteLimit: number;
  messageLimit: number;
  modelWindowTokens: number | null;
  mediaTokenEstimate: number | null;
  policy: 'context-v2';
  counter: 'deepseek-v4' | 'utf8-upper-bound';
  windowSource: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsDescriptor".
 */
export interface AssistantToolsDescriptor {
  name: AssistantToolsName;
  mode: 'read' | 'write';
  description: string;
  inputSchema: {
    [k: string]: unknown;
  };
  outputSchemaRef: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantModelResponse".
 */
export interface AssistantModelResponse {
  text: string;
  reasoning: string;
  providerFields: {
    [k: string]: unknown;
  };
  usage: {
    [k: string]: unknown;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantFailure".
 */
export interface AssistantFailure {
  code: string;
  message: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolIntent".
 */
export interface AssistantToolIntent {
  providerCallId: string;
  name: string;
  arguments: string;
  /**
   * @maxItems 256
   */
  basisRefs: CoreId[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CorePosition".
 */
export interface CorePosition {
  x: number;
  y: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeSaveTextCommand".
 */
export interface CommandsNodeSaveTextCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.save_text';
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    text: string;
    format: 'plain' | 'markdown';
    baseResultVersionId: CoreId | null;
    baseSelectionRevision: CoreCounter;
    importToken: CoreId | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeSelectResultCommand".
 */
export interface CommandsNodeSelectResultCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.select_result';
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    resultVersionId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsGenerationSaveCommand".
 */
export interface CommandsGenerationSaveCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'generation.save';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    specId: CoreId | null;
    promptParts: CorePromptPart[];
    modelBinding: CoreModelBinding | null;
    parameterSchemaKey: string | null;
    parameters: {
      [k: string]: unknown;
    };
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryPromptPart".
 */
export interface MotionLibraryPromptPart {
  type: 'motion_library';
  libraryId: CoreId;
  version: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreModelBinding".
 */
export interface CoreModelBinding {
  modelConfigId: string;
  modelId: string;
  capabilityKey: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsProjectCreateCommand".
 */
export interface CommandsProjectCreateCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: null;
  command: 'project.create';
  /**
   * @maxItems 0
   */
  expectedVersions: [];
  payload: {
    name: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsProjectRenameCommand".
 */
export interface CommandsProjectRenameCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'project.rename';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    name: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsAssetRegisterCommand".
 */
export interface CommandsAssetRegisterCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'asset.register_file';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    importToken: CoreId;
    nodeId: CoreId;
    name: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsProjectTrashCommand".
 */
export interface CommandsProjectTrashCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'project.trash';
  expectedVersions: CommandsExpectedVersions;
  payload: {};
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsProjectRestoreCommand".
 */
export interface CommandsProjectRestoreCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'project.restore';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    trashId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeRenameCommand".
 */
export interface CommandsNodeRenameCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.rename';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    title: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeResizeCommand".
 */
export interface CommandsNodeResizeCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.resize';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    width: number;
    height: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeVisibilityCommand".
 */
export interface CommandsNodeVisibilityCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.set_visibility';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    visible: boolean;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeGroupCommand".
 */
export interface CommandsNodeGroupCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.set_group';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    groupId: CoreId | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsGroupCreateCommand".
 */
export interface CommandsGroupCreateCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'group.create';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    title: string;
    position: CorePosition;
    parentGroupId: CoreId | null;
    nodeIds?: CoreId[];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsGroupRenameCommand".
 */
export interface CommandsGroupRenameCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'group.rename';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    groupId: CoreId;
    title: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsGroupMoveCommand".
 */
export interface CommandsGroupMoveCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'group.move';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    groupId: CoreId;
    x: number;
    y: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsGroupDeleteCommand".
 */
export interface CommandsGroupDeleteCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'group.delete';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    groupId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeCreateConnectedCommand".
 */
export interface CommandsNodeCreateConnectedCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.create_connected';
  expectedVersions: CoreObjectVersion[];
  payload: {
    kind: CoreNodeKind;
    title?: string;
    position: CorePosition;
    anchorNodeId: CoreId;
    direction: 'upstream' | 'downstream';
    promptInsertion?: CommandsPromptInsertion;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsPromptInsertion".
 */
export interface CommandsPromptInsertion {
  start: CoreCounter;
  end: CoreCounter;
  expectedParts: CorePromptPart[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodeImportFileCommand".
 */
export interface CommandsNodeImportFileCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'node.import_file';
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    importToken: CoreId;
    name: string;
    incomingPolicy: 'reject' | 'remove_confirmed';
    impactFingerprint: CoreFingerprint | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsReferenceAddCommand".
 */
export interface CommandsReferenceAddCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'reference.add';
  expectedVersions: CoreObjectVersion[];
  payload: {
    targetNodeId: CoreId;
    sourceNodeId: CoreId;
    role: 'reference';
    promptInsertion?: CommandsPromptInsertion;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsReferenceRemoveCommand".
 */
export interface CommandsReferenceRemoveCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'reference.remove';
  expectedVersions: CoreObjectVersion[];
  payload: {
    referenceId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsCanvasLayoutCommand".
 */
export interface CommandsCanvasLayoutCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'canvas.layout';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodes: {
      nodeId: CoreId;
      x: number;
      y: number;
      width?: number;
      height?: number;
    }[];
    groups: {
      groupId: CoreId;
      x: number;
      y: number;
    }[];
    groupContexts?: {
      groupId: CoreId;
      nodeIds: CoreId[];
      childGroupIds: CoreId[];
    }[];
    /**
     * @minItems 1
     * @maxItems 100
     */
    gestures?: [CommandsHistoryGesture, ...CommandsHistoryGesture[]];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsHistoryGesture".
 */
export interface CommandsHistoryGesture {
  id: CoreId;
  nodes: {
    nodeId: CoreId;
    before: {
      x: number;
      y: number;
      width?: number;
      height?: number;
    };
    after: {
      x: number;
      y: number;
      width?: number;
      height?: number;
    };
  }[];
  groups: {
    groupId: CoreId;
    before: {
      x: number;
      y: number;
    };
    after: {
      x: number;
      y: number;
    };
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodesAddAssetsCommand".
 */
export interface CommandsNodesAddAssetsCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'nodes.add_assets';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    /**
     * @minItems 1
     * @maxItems 200
     */
    items: [CommandsAssetNodeInput, ...CommandsAssetNodeInput[]];
    sourceProjectId?: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsAssetNodeInput".
 */
export interface CommandsAssetNodeInput {
  asset: CoreAssetRef;
  title?: string;
  position: CorePosition;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreAssetRef".
 */
export interface CoreAssetRef {
  assetId: string;
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
  fingerprint: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsNodesImportFilesCommand".
 */
export interface CommandsNodesImportFilesCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'nodes.import_files';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    /**
     * @minItems 1
     * @maxItems 200
     */
    items: [CommandsFileNodeInput, ...CommandsFileNodeInput[]];
    networkJobId?: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsFileNodeInput".
 */
export interface CommandsFileNodeInput {
  importToken: CoreId;
  name: string;
  title?: string;
  position: CorePosition;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsAssetsDeleteCommand".
 */
export interface CommandsAssetsDeleteCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'assets.delete';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    /**
     * @minItems 1
     * @maxItems 200
     */
    assetIds: [CoreId, ...CoreId[]];
    impactFingerprint: CoreFingerprint;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsCancelCommand".
 */
export interface JobsCancelCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'job.cancel';
  /**
   * @minItems 1
   * @maxItems 1
   */
  expectedVersions: [
    {
      objectType: 'job';
      id: CoreId;
      revision: CoreRevision;
    }
  ];
  payload: {
    jobId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsReconcileCommand".
 */
export interface JobsReconcileCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'job.reconcile';
  /**
   * @minItems 1
   * @maxItems 1
   */
  expectedVersions: [
    {
      objectType: 'job';
      id: CoreId;
      revision: CoreRevision;
    }
  ];
  payload: {
    jobId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsResumeCommand".
 */
export interface JobsResumeCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'job.resume';
  /**
   * @minItems 1
   * @maxItems 1
   */
  expectedVersions: [
    {
      objectType: 'job';
      id: CoreId;
      revision: CoreRevision;
    }
  ];
  payload: {
    jobId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsMediaEditCommand".
 */
export interface CommandsMediaEditCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'media.edit';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    sourceResultVersionId: CoreId;
    selectionRevision: CoreCounter;
    operation: ProjectMediaEditOperation;
  };
}
export interface Rectangle {
  x: number;
  y: number;
  width: number;
  height: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsTimelineCreateCommand".
 */
export interface CommandsTimelineCreateCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'timeline.create';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    position: {
      x: number;
      y: number;
    };
    title?: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsTimelineEditCommand".
 */
export interface CommandsTimelineEditCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'timeline.edit';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    operation: CommandsTimelineOperation;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectTimelineMotionTransform".
 */
export interface ProjectTimelineMotionTransform {
  x: number;
  y: number;
  scale: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsTimelineRenderCommand".
 */
export interface CommandsTimelineRenderCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'timeline.render';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    nodeId: CoreId;
    delivery: JobsRenderDelivery;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsHistoryUndoCommand".
 */
export interface CommandsHistoryUndoCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'history.undo';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    historyRevision: CoreCounter;
    actionId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsHistoryRedoCommand".
 */
export interface CommandsHistoryRedoCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'history.redo';
  expectedVersions: CommandsExpectedVersions;
  payload: {
    historyRevision: CoreCounter;
    actionId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsAssetImportUrlCommand".
 */
export interface CommandsAssetImportUrlCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'asset.import_url';
  expectedVersions: CommandsExpectedVersions;
  payload: DownloadsInput;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "DownloadsInput".
 */
export interface DownloadsInput {
  scopeId: CoreId;
  url: string;
  sourcePage?: string;
  sourceRef?: {
    snapshotId: CoreId;
    sourceId: CoreId;
  };
  title?: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionEditCommand".
 */
export interface MotionEditCommand {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
  command: 'motion.edit';
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    baseResultVersionId: CoreId | null;
    baseSelectionRevision: CoreCounter;
    operation:
      | {
          key: 'save';
          bundle: MotionBundle;
        }
      | {
          key: 'transform';
          layerId: string;
          pose: {
            x: number;
            y: number;
            scale: number;
            rotation: number;
          };
        }
      | {
          key: 'move';
          layerId: string;
          start: number;
        }
      | {
          key: 'trim';
          layerId: string;
          start: number;
          sourceIn: number;
          sourceOut: number;
        }
      | {
          key: 'undo' | 'redo';
        }
      | {
          key: 'publish' | 'discard' | 'rebase';
        }
      | {
          key: 'patch';
          patch: MotionPatch;
        };
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionBundle".
 */
export interface MotionBundle {
  formatVersion: 1;
  rendererVersion: 'motion-2d-v1';
  source: string;
  scene: Scene;
  resources: Resources;
  spatialPolicy?: MotionSpatialPolicy;
}
export interface Scene {
  width: number;
  height: number;
  ticksPerSecond: 35280000;
  frameRate: {numerator: 30; denominator: 1};
  duration: number;
  seed: number;
  /**
   * @maxItems 128
   */
  layers: {
    id: string;
    label: string;
    parentId: string | null;
    width: number;
    height: number;
    start: number;
    sourceIn: number;
    sourceOut: number;
    sourceDuration: number;
    pose: Pose;
    anchors: Anchors;
  }[];
}
export interface Pose {
  x: number;
  y: number;
  scale: number;
  rotation: number;
}
export interface Anchors {
  /**
   * @minItems 2
   * @maxItems 2
   */
  [k: string]: [number, number];
}
export interface Resources {
  [k: string]: CoreAssetRef;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialPolicy".
 */
export interface MotionSpatialPolicy {
  version: 'motion-spatial-v1';
  threeVersion: '0.187.0';
  shaderVersion: 'motion-particles-v1';
  colorPipeline: 'linear-rgba8-straight-srgb-v1';
  maxViewports: 8;
  maxActiveViewports: 4;
  maxObjects: 128;
  maxTriangles: 200000;
  maxGeometryTriangles: 32768;
  maxParticles: 16384;
  maxSystemParticles: 8192;
  maxSurfaceCalls: 256;
  maxTexturePixels: 33554432;
  maxGpuBytes: 268435456;
  maxGpuTextureBytes: 134217728;
  maxOffscreenPixels: 8294400;
  maxLights: 4;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionCompiledCall".
 */
export interface MotionCompiledCall {
  op:
    | 'background'
    | 'rect'
    | 'oval'
    | 'text'
    | 'line'
    | 'image'
    | 'rayburst'
    | 'tween'
    | 'path'
    | 'clip'
    | 'shadow'
    | 'blur'
    | 'viewport'
    | 'object'
    | 'spatial'
    | 'style'
    | 'follow'
    | 'sample'
    | 'noise';
  /**
   * @minItems 1
   * @maxItems 8
   */
  args:
    | [
        | string
        | number
        | number[]
        | MotionPath
        | MotionGradient
        | MotionSpatialCamera
        | MotionSpatialObject
        | MotionLayerStyle
        | MotionSampleEffect
        | MotionNoiseEffect
      ]
    | [
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        )
      ]
    | [
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        )
      ]
    | [
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        )
      ]
    | [
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        )
      ]
    | [
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        )
      ]
    | [
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        )
      ]
    | [
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        ),
        (
          | string
          | number
          | number[]
          | MotionPath
          | MotionGradient
          | MotionSpatialCamera
          | MotionSpatialObject
          | MotionLayerStyle
          | MotionSampleEffect
          | MotionNoiseEffect
        )
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialPose".
 */
export interface MotionSpatialPose {
  /**
   * @minItems 3
   * @maxItems 3
   */
  position: [number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  rotation: [number, number, number];
  scale: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialGeometry".
 */
export interface MotionSpatialGeometry {
  type: 'plane' | 'box' | 'sphere' | 'cylinder' | 'cone' | 'torus' | 'knot' | 'orbit';
  /**
   * @minItems 3
   * @maxItems 3
   */
  size: [number, number, number];
  segments: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialMaterial".
 */
export interface MotionSpatialMaterial {
  type: 'basic' | 'standard';
  color: string;
  opacity: number;
  roughness: number;
  metalness: number;
  emissive: string;
  texture: string | MotionSpatialSurface | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialSurface".
 */
export interface MotionSpatialSurface {
  width: number;
  height: number;
  /**
   * @minItems 1
   * @maxItems 32
   */
  calls: [
    {
      op: 'rect' | 'oval' | 'text' | 'line' | 'image';
      /**
       * @minItems 3
       * @maxItems 6
       */
      args:
        | [string | number | number[], string | number | number[], string | number | number[]]
        | [
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[]
          ]
        | [
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[]
          ]
        | [
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[]
          ];
    },
    ...{
      op: 'rect' | 'oval' | 'text' | 'line' | 'image';
      /**
       * @minItems 3
       * @maxItems 6
       */
      args:
        | [string | number | number[], string | number | number[], string | number | number[]]
        | [
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[]
          ]
        | [
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[]
          ]
        | [
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[],
            string | number | number[]
          ];
    }[]
  ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSpatialDistribution".
 */
export interface MotionSpatialDistribution {
  type: 'grid' | 'box' | 'sphere' | 'ring';
  /**
   * @minItems 3
   * @maxItems 3
   */
  size: [number, number, number];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLayerStyle".
 */
export interface MotionLayerStyle {
  fontWeight?: 400 | 700;
  letterSpacing?: number;
  lineHeight?: number;
  textAlign?: 'left' | 'center' | 'right';
  wrapWidth?: number;
  prefix?: string;
  suffix?: string;
  decimals?: number;
  /**
   * @minItems 2
   * @maxItems 8
   */
  dash?:
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number]
    | [number, number, number, number, number, number]
    | [number, number, number, number, number, number, number]
    | [number, number, number, number, number, number, number, number];
  color?: string;
  clipDirection?: 'horizontal' | 'vertical';
  textUnit?: 'codepoint' | 'word';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSampleEffect".
 */
export interface MotionSampleEffect {
  columns: number;
  rows: number;
  seed: number;
  spread: number;
  size: number;
  shape: 'square' | 'circle';
  settle: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionNoiseEffect".
 */
export interface MotionNoiseEffect {
  columns: number;
  rows: number;
  seed: number;
  softness: number;
  direction: 'horizontal' | 'vertical' | 'radial' | 'random';
  strength: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionRenderCommand".
 */
export interface MotionRenderCommand {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
  command: 'motion.render';
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    resultVersionId: CoreId;
    background: string;
    delivery?: 'video_node' | 'download';
    width?: number;
    height?: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionExtractFrameCommand".
 */
export interface MotionExtractFrameCommand {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
  command: 'motion.extract_frame';
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    resultVersionId: CoreId;
    frame?: number;
    width?: number;
    height?: number;
    /**
     * @minItems 1
     * @maxItems 5
     */
    frames?:
      | [number]
      | [number, number]
      | [number, number, number]
      | [number, number, number, number]
      | [number, number, number, number, number];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionRepairCommand".
 */
export interface MotionRepairCommand {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
  command: 'motion.repair';
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    sourceJobId: CoreId;
    inputFingerprint: CoreFingerprint;
    feedback?: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectCommand".
 */
export interface MotionInspectCommand {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
  command: 'motion.inspect';
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  payload: {
    nodeId: CoreId;
    scope?: 'formal' | 'working' | 'candidate';
    resultVersionId?: CoreId;
    sourceJobId?: CoreId;
    /**
     * @minItems 1
     * @maxItems 7
     */
    frames?:
      | [number]
      | [number, number]
      | [number, number, number]
      | [number, number, number, number]
      | [number, number, number, number, number]
      | [number, number, number, number, number, number]
      | [number, number, number, number, number, number, number];
    inputFingerprint: CoreFingerprint;
    expectedCandidateFingerprint?: CoreFingerprint;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryAddCommand".
 */
export interface MotionLibraryAddCommand {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
  command: 'motion.library_add';
  expectedVersions: CoreObjectVersion[];
  payload: {
    libraryId: CoreId;
    version: number;
    position: CorePosition | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPlanSubmitCommand".
 */
export interface JobsPlanSubmitCommand {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
  command: 'task.plan.submit';
  expectedVersions: CommandsExpectedVersions;
  payload: JobsPlanDefinition;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPlanDefinition".
 */
export interface JobsPlanDefinition {
  title: string;
  /**
   * @minItems 1
   * @maxItems 64
   */
  steps: [JobsPlanStep, ...JobsPlanStep[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPlanStep".
 */
export interface JobsPlanStep {
  id: string;
  command:
    | 'node.create'
    | 'node.save_text'
    | 'generation.save'
    | 'reference.add'
    | 'creation.submit'
    | 'media.edit'
    | 'asset.import_url'
    | 'motion.edit'
    | 'motion.inspect'
    | 'motion.render'
    | 'motion.extract_frame'
    | 'motion.repair'
    | 'timeline.edit'
    | 'timeline.render'
    | 'subtitle.edit';
  payload: {
    [k: string]: unknown;
  };
  expectedVersions: CommandsExpectedVersions;
  /**
   * @maxItems 64
   */
  dependsOn?: string[];
  /**
   * @maxItems 64
   */
  bindings?: JobsPlanBinding[];
  requireNoIssues?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPlanBinding".
 */
export interface JobsPlanBinding {
  source: string;
  path: string;
  value:
    'asset' | 'resultVersionId' | 'nodeId' | 'inspection' | 'download' | 'receipt' | 'candidateFingerprint' | 'jobId';
  outputIndex?: number;
  when?: 'completed' | 'candidate';
  select?: string;
  requireCurrent?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsChange".
 */
export interface CommandsChange {
  objectType: string;
  id: string;
  action: 'created' | 'updated' | 'deleted';
  revision: number | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsLocation".
 */
export interface CommandsLocation {
  nodeId: string | null;
  resultVersionId: string | null;
  jobId: string | null;
  /**
   * @minItems 1
   * @maxItems 200
   */
  items?: [CommandsAssetAddedItem, ...CommandsAssetAddedItem[]];
  /**
   * @minItems 1
   * @maxItems 200
   */
  assetIds?: [CoreId, ...CoreId[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsAssetAddedItem".
 */
export interface CommandsAssetAddedItem {
  assetId: CoreId;
  nodeId: CoreId;
  resultVersionId: CoreId;
  sourceProjectId?: CoreId;
  sourceAssetId?: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsError".
 */
export interface CommandsError {
  code: string;
  message: string;
  violations: {
    path: string;
    code: string;
    objectId: string | null;
    expectedRevision?: CoreRevision;
    actualRevision?: CoreRevision | null;
  }[];
  recovery: 'reread_and_resubmit' | 'query_operation' | 'resolve_inputs' | 'explicit_action' | 'none';
  details?: CommandsErrorDetails;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsErrorDetails".
 */
export interface CommandsErrorDetails {
  stage: 'domain' | 'adapter' | 'provider';
  nodeId: CoreId | null;
  referenceIds: CoreId[];
  providerCode: string | null;
  providerRequestId: string | null;
  detail: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRecoveryEvidence".
 */
export interface AssistantRecoveryEvidence {
  checkedAt: CoreTimestamp;
  source: 'command_queue_fence';
  requestFingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantJobLink".
 */
export interface AssistantJobLink {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'job_link';
  callId: CoreId;
  operationId: CoreId;
  jobId: CoreId;
  waiting: boolean;
  observation: JobsGetResponse | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsGetResponse".
 */
export interface JobsGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  task: JobsObservation;
  inputSnapshot: ProjectInputSnapshot | null;
  adoptions: ProjectAdoptionRecord[];
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsObservation".
 */
export interface JobsObservation {
  job: ProjectJob;
  actions: JobsActions;
  holdsResources: boolean;
  scheduling?: JobsSchedulingObservation;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "DownloadsReadyFile".
 */
export interface DownloadsReadyFile {
  importToken: CoreId;
  fileName: string;
  sizeBytes: CoreCounter;
  fingerprint: CoreFingerprint;
  kind: 'image' | 'video' | 'audio';
  source: DownloadsSource;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "DownloadsSource".
 */
export interface DownloadsSource {
  sourcePage: string | null;
  requestedUrl: string;
  finalUrl: string;
  fetchedAt: CoreTimestamp;
  fingerprint: CoreFingerprint;
  title: string | null;
  author: null;
  license: null;
  sourceRef: {
    snapshotId: CoreId;
    sourceId: CoreId;
  } | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationCheckpoint".
 */
export interface MotionGenerationCheckpoint {
  policyVersion: 'motion-generation-v1';
  startedAt: CoreTimestamp;
  stage: 'requesting' | 'parsing' | 'checking' | 'probing' | 'repairing' | 'publishing' | 'outputs_ready' | 'reviewing';
  /**
   * @minItems 0
   * @maxItems 6
   */
  rounds:
    | []
    | [MotionGenerationRound]
    | [MotionGenerationRound, MotionGenerationRound]
    | [MotionGenerationRound, MotionGenerationRound, MotionGenerationRound]
    | [MotionGenerationRound, MotionGenerationRound, MotionGenerationRound, MotionGenerationRound]
    | [
        MotionGenerationRound,
        MotionGenerationRound,
        MotionGenerationRound,
        MotionGenerationRound,
        MotionGenerationRound
      ]
    | [
        MotionGenerationRound,
        MotionGenerationRound,
        MotionGenerationRound,
        MotionGenerationRound,
        MotionGenerationRound,
        MotionGenerationRound
      ];
  candidate: MotionGenerationArtifact | null;
  evidence: MotionGenerationEvidence | null;
  /**
   * @minItems 0
   * @maxItems 32
   */
  diagnostics: MotionGenerationDiagnostic[];
  elapsedMilliseconds: number;
  visualBase?: {
    candidate: MotionGenerationArtifact;
    evidence: MotionGenerationEvidence;
  };
  author?: MotionGenerationArtifact | null;
  compilation?: MotionGenerationArtifact | null;
  stageMilliseconds?: {
    [k: string]: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationRound".
 */
export interface MotionGenerationRound {
  round: number;
  requestId: CoreId;
  state: 'not_submitted' | 'submitting' | 'accepted' | 'completed' | 'unknown' | 'rejected';
  response: MotionGenerationArtifact | null;
  finishReason: string | null;
  usage: {
    inputTokens: number | null;
    outputTokens: number | null;
    reasoningTokens?: number | null;
    contentBytes?: number;
  };
  executionId: CoreId;
  estimatedInputTokens: number;
  budget?: {
    textTokens: number;
    imageTokens: number;
    imageCount: number;
    requestBytes: number;
    inputTokenLimit: number;
    imageEstimateSource: string | null;
  };
  baseCandidate?: MotionGenerationArtifact;
  purpose?: 'generate' | 'repair' | 'refine';
  requestFingerprint?: CoreFingerprint;
  elapsedMilliseconds?: number;
  baseAuthor?: MotionGenerationArtifact;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationArtifact".
 */
export interface MotionGenerationArtifact {
  token: CoreId;
  fingerprint: CoreFingerprint;
  sizeBytes: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationEvidence".
 */
export interface MotionGenerationEvidence {
  candidateFingerprint: CoreFingerprint;
  configurationFingerprint: CoreFingerprint;
  rendererVersion: string;
  checkerVersion: string;
  /**
   * @minItems 1
   * @maxItems 24
   */
  frames: [number, ...number[]];
  passed: boolean;
  review?: MotionReview;
  /**
   * @maxItems 3
   */
  repeatChecks?:
    | []
    | [
        {
          frame: number;
          comparisonVersion: 'rgba8-aa-v1';
          byteExact: boolean;
          maxChannelDifference: number;
          changedPixels: number;
        }
      ]
    | [
        {
          frame: number;
          comparisonVersion: 'rgba8-aa-v1';
          byteExact: boolean;
          maxChannelDifference: number;
          changedPixels: number;
        },
        {
          frame: number;
          comparisonVersion: 'rgba8-aa-v1';
          byteExact: boolean;
          maxChannelDifference: number;
          changedPixels: number;
        }
      ]
    | [
        {
          frame: number;
          comparisonVersion: 'rgba8-aa-v1';
          byteExact: boolean;
          maxChannelDifference: number;
          changedPixels: number;
        },
        {
          frame: number;
          comparisonVersion: 'rgba8-aa-v1';
          byteExact: boolean;
          maxChannelDifference: number;
          changedPixels: number;
        },
        {
          frame: number;
          comparisonVersion: 'rgba8-aa-v1';
          byteExact: boolean;
          maxChannelDifference: number;
          changedPixels: number;
        }
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionReview".
 */
export interface MotionReview {
  version: string;
  sourceFingerprint: CoreFingerprint;
  visualPassed: null;
  facts: {
    layerCount: number;
    textCalls: number;
    imageCalls: number;
    subjectLayers: number;
    informationMotionLayers: number;
  };
  /**
   * @maxItems 32
   */
  issues: {
    id: string;
    code: string;
    level: 'suggestion';
    layerId: string | null;
    message: string;
  }[];
  /**
   * @maxItems 7
   */
  sampledFrames:
    | []
    | [
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        }
      ]
    | [
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        }
      ]
    | [
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        }
      ]
    | [
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        }
      ]
    | [
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        }
      ]
    | [
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        }
      ]
    | [
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        },
        {
          frame: number;
          pngFingerprint: CoreFingerprint;
          meanChange: number | null;
        }
      ];
  contact: MotionGenerationArtifact | null;
  refinement: 'not_requested' | 'skipped_budget' | 'completed' | 'retained_technical_base';
  /**
   * @maxItems 32
   */
  images: {
    layerId: string;
    resourceName: string;
    sourceTitle: string;
    width: number;
    height: number;
    drawWidth: number;
    drawHeight: number;
  }[];
  metrics?: MotionReviewMetrics;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionReviewMetrics".
 */
export interface MotionReviewMetrics {
  groupCount: number;
  leafLayerCount: number;
  callCount: number;
  drawCalls: number;
  singleDrawLeafLayers: number;
  fullSpanLayerCount: number;
  referenceShortSide: 1080;
  /**
   * @maxItems 24
   */
  frames: {
    frame: number;
    visibleLayers: number;
    visibleTextCalls: number;
    smallTextCalls: number;
    minTextSizePx: number | null;
    maxTextSizePx: number | null;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationDiagnostic".
 */
export interface MotionGenerationDiagnostic {
  stage: 'request' | 'parse' | 'check' | 'resource' | 'evaluate' | 'draw' | 'publish';
  code: string;
  message: string;
  repairable: boolean;
  candidateFingerprint: CoreFingerprint | null;
  path?: string;
  layerId?: string;
  resourceId?: string;
  frame?: number;
  round?: number;
  authorFingerprint?: CoreFingerprint;
  /**
   * @maxItems 32
   */
  related?: {
    code: string;
    message: string;
    path: string;
    layerId?: string;
    field?: string;
    expected?: string;
    actual?: string;
  }[];
  field?: string;
  expected?: string;
  actual?: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectionEvidence".
 */
export interface MotionInspectionEvidence {
  version: 'motion-inspection-v1';
  inputFingerprint: CoreFingerprint;
  source: MotionInspectionSource;
  /**
   * @minItems 1
   * @maxItems 7
   */
  frames:
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number]
    | [number, number, number, number, number, number]
    | [number, number, number, number, number, number, number];
  contact: MotionGenerationArtifact;
  review: MotionReview;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectionSource".
 */
export interface MotionInspectionSource {
  scope: 'formal' | 'working' | 'candidate';
  sourceFingerprint: CoreFingerprint;
  resultVersionId?: CoreId | null;
  sourceJobId?: CoreId;
  candidateFingerprint?: CoreFingerprint;
  documentId?: CoreId;
  revision?: CoreRevision;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPlanCheckpoint".
 */
export interface JobsPlanCheckpoint {
  /**
   * @maxItems 64
   */
  steps: JobsPlanStepExecution[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPlanStepExecution".
 */
export interface JobsPlanStepExecution {
  stepId: string;
  operationId: CoreId;
  status: 'pending' | 'submitted' | 'completed' | 'failed' | 'blocked' | 'attention';
  request?: CommandsCommand;
  receipt?: CommandsReceipt;
  /**
   * @maxItems 16
   */
  jobIds:
    | []
    | [CoreId]
    | [CoreId, CoreId]
    | [CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId
      ]
    | [
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId,
        CoreId
      ];
  error?: {
    code: string;
    message: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsSchedulingObservation".
 */
export interface JobsSchedulingObservation {
  waitReason:
    'finished' | 'needs_attention' | 'resources' | 'dependencies' | 'remote' | 'executing' | 'worker' | 'queued';
  resources: ('model' | 'remote' | 'frames' | 'heavy' | 'transfer')[];
  phaseMilliseconds: {
    model?: number;
    remote?: number;
    frames?: number;
    heavy?: number;
    transfer?: number;
  };
  queueWaitMilliseconds: number;
  resourceWaitMilliseconds: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "DownloadsNetworkInput".
 */
export interface DownloadsNetworkInput {
  scopeId: CoreId;
  url: string;
  sourcePage?: string;
  sourceRef?: {
    snapshotId: CoreId;
    sourceId: CoreId;
  };
  title?: string;
  limits: {files: 6; fileBytes: 536870912; responseBytes: 1073741824; timeoutSeconds: 300};
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsRenderDownloadDelivery".
 */
export interface JobsRenderDownloadDelivery {
  target: 'download';
  file: JobsRenderTemporaryFile | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsRenderTemporaryFile".
 */
export interface JobsRenderTemporaryFile {
  id: CoreId;
  token: string;
  fileName: string;
  mimeType: 'video/mp4';
  fingerprint: CoreFingerprint;
  sizeBytes: number;
  expiresAt: CoreTimestamp;
  technicalCheck: {
    status: 'passed';
    synthetic: false;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsActions".
 */
export interface JobsActions {
  cancel: JobsActionAvailability;
  reconcile: JobsActionAvailability;
  resume: JobsActionAvailability;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectInputSnapshot".
 */
export interface ProjectInputSnapshot {
  id: string;
  projectId: string;
  schemaVersion: 1;
  createdAt: string;
  operationId: string;
  jobKind: 'generation' | 'media_edit' | 'timeline_render' | 'motion_render' | 'motion_inspect';
  targetNode: {
    nodeId: string;
    kind: CoreNodeKind;
    title: string;
  };
  configuration:
    | {
        type: 'generation';
        spec: CoreGenerationSpec;
        model: {
          adapterKey: string;
          modelId: string;
          capabilityKey: string;
          adapterVersion?: string;
          publicEndpoint?: string;
          settingsBinding?: {
            modelConfigId: CoreId;
            modelRevision: CoreRevision;
            connectionId: CoreId;
            providerId: string;
          };
          inputKinds?: ('text' | 'image' | 'video' | 'audio' | 'motion')[] | null;
        };
        requestMapping?: {
          ruleVersion: string;
          route: string;
          referenceRoles: {
            referenceId: CoreId;
            role: string;
          }[];
        };
        motionGeneration?: MotionGenerationConfiguration;
        inputResults?: {
          [k: string]: CoreId;
        };
      }
    | {
        type: 'media_edit';
        document: ProjectEditorDocument;
      }
    | {
        type: 'timeline_render';
        document: ProjectEditorDocument;
        subtitles: ProjectEditorDocument[];
        fonts: string[];
        compilerVersion: string;
        motionRendererVersion: string;
        motionFontFingerprint: CoreFingerprint | null;
        delivery: JobsRenderDelivery;
      }
    | {
        type: 'media_edit';
        operation: ProjectMediaEditOperation;
        sourceResultVersionId: CoreId;
        sourceRole: 'material' | 'generation';
        processorVersion: 'local-media-v1';
      }
    | MotionRenderConfiguration
    | MotionInspectionConfiguration;
  resolvedInputs: {
    referenceId: string | null;
    role: string;
    order: number;
    subjectSlot: string | null;
    asset: CoreAssetRef;
    metadata: {
      [k: string]: unknown;
    };
    sourceTrace:
      | {
          nodeId: string;
          kind: CoreNodeKind;
          title: string;
          revision: number;
          resultVersionId: string | null;
        }
      | {
          nodeId: null;
          kind: 'motion';
          title: string;
          revision: null;
          resultVersionId: null;
          library: MotionLibrarySourceIdentity;
        };
  }[];
  inputFingerprint: string;
  fingerprintVersion: 'input-v1';
  adoptionGuard: {
    selectionRevision: number;
    runEpoch: number;
    configurationVersions: CoreObjectVersion[];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreGenerationSpec".
 */
export interface CoreGenerationSpec {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  ownerNodeId: string;
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
  promptParts: CorePromptPart[];
  modelBinding: CoreModelBinding | null;
  parameterSchemaKey: string | null;
  parameters: {
    [k: string]: unknown;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationConfiguration".
 */
export interface MotionGenerationConfiguration {
  policyVersion: 'motion-generation-v1';
  promptVersion: string;
  checkerVersion: string;
  rendererVersion: 'motion-2d-v1';
  capabilityVersion: string;
  output: {
    width: number;
    height: number;
    duration: number;
    ticksPerSecond: 35280000;
    frameRate: {numerator: 30; denominator: 1};
  };
  workingDocument: {
    id: CoreId;
    revision: CoreRevision;
  };
  base: {
    resultVersionId: CoreId;
    asset: CoreAssetRef;
  } | null;
  fontFingerprint: CoreFingerprint;
  /**
   * @minItems 0
   * @maxItems 128
   */
  resources: CoreAssetRef[];
  limits: MotionGenerationLimits;
  spatialPolicy?: MotionSpatialPolicy;
  requestPolicy?: MotionGenerationRequestPolicy;
  authorFormat?: 'motion.author.v1';
  authorCompiler?: 'motion-author-compiler-v1';
  recovery?: {
    sourceJobId: CoreId;
    sourceInputFingerprint: CoreFingerprint;
    candidate: MotionGenerationArtifact | null;
    author: MotionGenerationArtifact | null;
    compilation: MotionGenerationArtifact | null;
    /**
     * @maxItems 32
     */
    diagnostics: MotionGenerationDiagnostic[];
    feedback?: string;
  };
  visualStyle?: MotionFrozenVisualStyle;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationLimits".
 */
export interface MotionGenerationLimits {
  maxRepairs: number;
  maxRequests: number;
  taskTimeoutSeconds: number;
  requestTimeoutSeconds: number;
  checkTimeoutSeconds: 30;
  probeTimeoutSeconds: 60;
  maxInputTokens: number;
  maxOutputTokens: number;
  maxTotalTokens: number;
  maxResponseBytes: number;
  maxCandidateBytes: 1048576;
  maxRetainedBytes: number;
  retentionHours: 168;
  maxDiagnostics: 32;
  maxProbeFrames: 24;
  maxSessions: 1;
  maxLayers: 128;
  maxCalls: 512;
  maxAnimationSegments: 256;
  maxPathSegments: 256;
  maxEffectRadius: 64;
  maxOffscreenPixels: 8294400;
  maxResourceBytes: 67108864;
  maxVisualRefinements?: 1;
  baseRepairs?: 2;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGenerationRequestPolicy".
 */
export interface MotionGenerationRequestPolicy {
  version: string;
  thinking: null | 'disabled' | 'enabled' | 'adaptive';
  reasoningEffort: null | 'low' | 'medium' | 'high' | 'max';
  imageTokens: number | null;
  imageEstimateSource: string | null;
  maxRequestBytes: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionFrozenVisualStyle".
 */
export interface MotionFrozenVisualStyle {
  id: 'pixel' | 'storybook' | 'editorial' | 'commercial' | 'particles' | 'glitch' | 'explainer';
  version: string;
  directive: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectSubjectData".
 */
export interface ProjectSubjectData {
  description: string;
  primaryAsset: CoreAssetRef | null;
  auxiliaryAssets: CoreAssetRef[];
  voiceAsset: CoreAssetRef | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectTimelineData".
 */
export interface ProjectTimelineData {
  ticksPerSecond: 35280000;
  output: Output;
  visualTrack: {
    id: string;
    clips: (
      | {
          kind: 'image';
          id: string;
          asset: CoreAssetRef;
          durationFrames: number;
          fit: 'contain' | 'cover';
          source?: ProjectTimelineSource;
        }
      | {
          kind: 'video';
          id: string;
          asset: CoreAssetRef;
          sourceIn: number;
          sourceOut: number;
          speed: CoreRational;
          volume: number;
          muted: boolean;
          fit: 'contain' | 'cover';
          source?: ProjectTimelineSource;
        }
      | {
          kind: 'color';
          id: string;
          color: string;
          durationFrames: number;
        }
    )[];
    volume?: number;
    muted?: boolean;
  };
  audioTracks: {
    id: string;
    name: string;
    muted: boolean;
    clips: {
      id: string;
      asset: CoreAssetRef;
      sourceIn: number;
      sourceOut: number;
      speed: CoreRational;
      volume: number;
      muted: boolean;
      start: number;
      source?: ProjectTimelineSource;
    }[];
    volume?: number;
  }[];
  subtitleDocumentIds: string[];
  burnSubtitleDocumentId: string | null;
  /**
   * @maxItems 100
   */
  undoStack?: {
    timelineVersionId: CoreId;
    subtitleVersionId: CoreId;
  }[];
  /**
   * @maxItems 100
   */
  redoStack?: {
    timelineVersionId: CoreId;
    subtitleVersionId: CoreId;
  }[];
  motionTrack: {
    id: CoreId;
    clips: ProjectTimelineMotionClip[];
  };
  outputInitialized: boolean;
}
export interface Output {
  width: number;
  height: number;
  frameRate: CoreRational;
  audioSampleRate: 48000;
  backgroundColor: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreRational".
 */
export interface CoreRational {
  numerator: number;
  denominator: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectTimelineSource".
 */
export interface ProjectTimelineSource {
  nodeId: string;
  resultVersionId: string;
  title: string;
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectTimelineMotionClip".
 */
export interface ProjectTimelineMotionClip {
  id: CoreId;
  asset: CoreAssetRef;
  source?: ProjectTimelineSource;
  start: CoreCounter;
  sourceIn: CoreCounter;
  sourceOut: CoreCounter;
  transform: ProjectTimelineMotionTransform;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectSubtitleData".
 */
export interface ProjectSubtitleData {
  ticksPerSecond: 35280000;
  language: string;
  defaultStyle: ProjectSubtitleStyle;
  cues: {
    id: string;
    start: number;
    end: number;
    text: string;
    source?: ProjectTimelineSource;
    asset?: CoreAssetRef;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectSubtitleStyle".
 */
export interface ProjectSubtitleStyle {
  fontAssetId: string | null;
  fontFingerprint: string;
  fontFamily: string;
  fontSize: number;
  color: string;
  outline: number;
  alignment: 'bottom' | 'center' | 'top';
  lineSpacing: number;
  margin: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionEditorData".
 */
export interface MotionEditorData {
  baseResultVersionId: CoreId | null;
  baseSelectionRevision: number;
  bundle: MotionBundle | null;
  /**
   * @maxItems 100
   */
  undoStack: CoreId[];
  /**
   * @maxItems 100
   */
  redoStack: CoreId[];
  loaded: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionRenderConfiguration".
 */
export interface MotionRenderConfiguration {
  type: 'motion_render';
  sourceResultVersionId: CoreId;
  rendererVersion: 'motion-2d-v1';
  background: string;
  output?: MotionOutputSettings;
  fontFingerprint?: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectionConfiguration".
 */
export interface MotionInspectionConfiguration {
  type: 'motion_inspect';
  inspectionVersion: 'motion-inspection-v1';
  rendererVersion: 'motion-2d-v1';
  bundle: MotionBundle;
  source: MotionInspectionSource;
  /**
   * @minItems 1
   * @maxItems 7
   */
  frames:
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number]
    | [number, number, number, number, number, number]
    | [number, number, number, number, number, number, number];
  fontFingerprint: CoreFingerprint | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibrarySourceIdentity".
 */
export interface MotionLibrarySourceIdentity {
  libraryId: CoreId;
  version: number;
  fingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectAdoptionRecord".
 */
export interface ProjectAdoptionRecord {
  id: string;
  projectId: string;
  schemaVersion: 1;
  createdAt: string;
  nodeId: string;
  operationId: string;
  jobId: string | null;
  resultVersionId: string | null;
  mode: 'auto' | 'explicit';
  outcome: 'adopted' | 'retained';
  previousResultVersionId: string | null;
  selectionRevisionBefore: number;
  selectionRevisionAfter: number;
  reasons: string[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantMessage".
 */
export interface AssistantMessage {
  messageId: CoreId;
  sessionId: CoreId;
  runId: CoreId;
  projectId: CoreId;
  role: 'user' | 'assistant';
  text: string;
  createdAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunControl".
 */
export interface AssistantRunControl {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'run_control';
  action: 'resume';
  request: AssistantResumeRequest;
  fingerprint: CoreFingerprint;
  executionEpoch: CoreRevision;
  status: 'accepted';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantResumeRequest".
 */
export interface AssistantResumeRequest {
  contractVersion: 1;
  projectId: CoreId;
  runId: CoreId;
  requestId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantJobObservation".
 */
export interface AssistantJobObservation {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'job_observation';
  callId: CoreId;
  jobId: CoreId;
  source: 'observed';
  waiting: boolean;
  observation: AssistantToolsJobView;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobView".
 */
export interface AssistantToolsJobView {
  jobId: CoreId;
  projectId: CoreId;
  targetNodeId: CoreId | null;
  targetTitle: string;
  revision: CoreRevision;
  kind:
    'generation' | 'media_edit' | 'timeline_render' | 'asset_import' | 'motion_render' | 'motion_inspect' | 'task_plan';
  status: JobsStatus;
  phase: string;
  progress: number | null;
  submissionState: 'not_submitted' | 'submitting' | 'accepted' | 'unknown';
  cancelRequested: boolean;
  remoteCancellation: 'not_requested' | 'requested' | 'confirmed' | 'unsupported' | 'unknown';
  actions: JobsActions;
  error: AssistantToolsFailure | null;
  holdsResources: boolean;
  /**
   * @minItems 0
   * @maxItems 32
   */
  outputs: {
    outputIndex: CoreCounter;
    assetId: CoreId;
    resultVersionId: CoreId;
    nodeId?: CoreId | null;
    kind?: CoreNodeKind;
    title?: string | null;
    nodeExists?: boolean;
    currentlyAdopted?: boolean;
  }[];
  outputCount: CoreCounter;
  /**
   * @minItems 0
   * @maxItems 32
   */
  adoptions: {
    resultVersionId: CoreId | null;
    outcome: 'adopted' | 'retained';
    /**
     * @minItems 0
     * @maxItems 32
     */
    reasons: string[];
  }[];
  adoptionKnown: boolean;
  /**
   * @minItems 0
   * @maxItems 8
   */
  controls:
    | []
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ]
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ]
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ]
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ]
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ]
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ]
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ]
    | [
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        },
        {
          operationId: CoreId;
          action: 'cancel' | 'reconcile' | 'resume';
          state: 'pending' | 'running' | 'completed' | 'unknown' | 'failed';
        }
      ];
  attention: boolean;
  detailsTruncated: boolean;
  targetExists: boolean;
  currentOutputAdopted: boolean;
  /**
   * Current selection count across actual output owner nodes, when available in this observation.
   */
  currentOutputAdoptedCount?: number;
  scheduling?: JobsSchedulingObservation;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsFailure".
 */
export interface AssistantToolsFailure {
  code: string;
  message: string;
  argumentCorrection?: boolean;
  path?: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantJobWait".
 */
export interface AssistantJobWait {
  id: CoreId;
  runId: CoreId;
  projectId: CoreId;
  createdAt: CoreTimestamp;
  kind: 'job_wait';
  callId: CoreId;
  /**
   * @minItems 1
   * @maxItems 8
   */
  jobIds:
    | [CoreId]
    | [CoreId, CoreId]
    | [CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId];
  deadlineAt: CoreTimestamp;
  state: 'waiting' | 'completed' | 'stopped' | 'timeout' | 'attention';
  result: AssistantToolsAwaitJobsData | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAwaitJobsData".
 */
export interface AssistantToolsAwaitJobsData {
  /**
   * @minItems 1
   * @maxItems 8
   */
  tasks:
    | [AssistantToolsJobView]
    | [AssistantToolsJobView, AssistantToolsJobView]
    | [AssistantToolsJobView, AssistantToolsJobView, AssistantToolsJobView]
    | [AssistantToolsJobView, AssistantToolsJobView, AssistantToolsJobView, AssistantToolsJobView]
    | [
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView
      ]
    | [
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView
      ]
    | [
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView
      ]
    | [
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView,
        AssistantToolsJobView
      ];
  outcome: 'completed' | 'attention' | 'stopped' | 'timeout';
  waitId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRecoverySummary".
 */
export interface AssistantRecoverySummary {
  completed: CoreCounter;
  failed: CoreCounter;
  notExecuted: CoreCounter;
  pending: CoreCounter;
  unknown: CoreCounter;
  canResume: boolean;
  executionActive: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSessionListQuery".
 */
export interface AssistantSessionListQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.session.list';
  payload: {
    limit: number;
    after: CoreCounter;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSessionGetQuery".
 */
export interface AssistantSessionGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.session.get';
  payload: {
    sessionId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSessionMessagesQuery".
 */
export interface AssistantSessionMessagesQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.session.messages';
  payload: {
    sessionId: CoreId;
    limit: number;
    after: CoreCounter;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunListQuery".
 */
export interface AssistantRunListQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.run.list';
  payload: {
    sessionId: CoreId | null;
    limit: number;
    after: CoreCounter;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunGetQuery".
 */
export interface AssistantRunGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.run.get';
  payload: {
    runId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunRecordsQuery".
 */
export interface AssistantRunRecordsQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.run.records';
  payload: {
    runId: CoreId;
    kind:
      | 'model_step'
      | 'tool_call'
      | 'operation_link'
      | 'job_link'
      | 'read_basis'
      | 'skill_evidence'
      | 'context_checkpoint'
      | 'run_control'
      | 'job_observation'
      | 'job_wait';
    limit: number;
    after: CoreCounter;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunEventsQuery".
 */
export interface AssistantRunEventsQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.run.events';
  payload: {
    runId: CoreId;
    limit: number;
    after: CoreCounter;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantThreadQuery".
 */
export interface AssistantThreadQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'agent.session.thread';
  payload: {
    sessionId: CoreId;
    before: number | null;
    limit: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSessionListResponse".
 */
export interface AssistantSessionListResponse {
  contractVersion: 1;
  projectId: CoreId;
  /**
   * @maxItems 100
   */
  items: AssistantSession[];
  nextCursor: CoreCounter | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSessionMessagesResponse".
 */
export interface AssistantSessionMessagesResponse {
  contractVersion: 1;
  projectId: CoreId;
  sessionId: CoreId;
  /**
   * @maxItems 100
   */
  items: AssistantMessage[];
  nextCursor: CoreCounter | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunListResponse".
 */
export interface AssistantRunListResponse {
  contractVersion: 1;
  projectId: CoreId;
  /**
   * @maxItems 100
   */
  items: AssistantRun[];
  nextCursor: CoreCounter | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunRecordsResponse".
 */
export interface AssistantRunRecordsResponse {
  contractVersion: 1;
  projectId: CoreId;
  runId: CoreId;
  kind:
    | 'model_step'
    | 'tool_call'
    | 'operation_link'
    | 'job_link'
    | 'read_basis'
    | 'skill_evidence'
    | 'context_checkpoint'
    | 'run_control'
    | 'job_observation'
    | 'job_wait';
  /**
   * @maxItems 100
   */
  items: AssistantRecord[];
  nextCursor: CoreCounter | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSessionGetResponse".
 */
export interface AssistantSessionGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  session: AssistantSession;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunGetResponse".
 */
export interface AssistantRunGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  run: AssistantRun;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunEventsResponse".
 */
export interface AssistantRunEventsResponse {
  contractVersion: 1;
  projectId: CoreId;
  runId: CoreId;
  after: CoreCounter;
  /**
   * @maxItems 100
   */
  events: AssistantRunEvent[];
  nextSequence: CoreCounter;
  latestSequence: CoreCounter;
  hasMore: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSessionCreateRequest".
 */
export interface AssistantSessionCreateRequest {
  contractVersion: 1;
  projectId: CoreId;
  title: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantSubmitRequest".
 */
export interface AssistantSubmitRequest {
  contractVersion: 1;
  input: AssistantInput;
  modelId: CoreId | null;
  mode: 'read' | 'write';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantStopRequest".
 */
export interface AssistantStopRequest {
  contractVersion: 1;
  projectId: CoreId;
  runId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantReconcileRequest".
 */
export interface AssistantReconcileRequest {
  contractVersion: 1;
  projectId: CoreId;
  runId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantReconcileResponse".
 */
export interface AssistantReconcileResponse {
  contractVersion: 1;
  projectId: CoreId;
  run: AssistantRun;
  recovery: AssistantRecoverySummary;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantResumeResponse".
 */
export interface AssistantResumeResponse {
  contractVersion: 1;
  projectId: CoreId;
  requestId: CoreId;
  run: AssistantRun;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantDraftSaveRequest".
 */
export interface AssistantDraftSaveRequest {
  contractVersion: 1;
  projectId: CoreId;
  sessionId: CoreId;
  expectedRevision: number;
  draft: AssistantComposerDraft;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantThreadResponse".
 */
export interface AssistantThreadResponse {
  contractVersion: 1;
  projectId: CoreId;
  session: AssistantSession;
  /**
   * @maxItems 50
   */
  items: AssistantRun[];
  nextBefore: number | null;
  activeRun: AssistantRun | null;
  /**
   * @maxItems 50
   */
  presentations: AssistantRunPresentation[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantRunPresentation".
 */
export interface AssistantRunPresentation {
  runId: CoreId;
  text: string | null;
  hasDetails: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsProjectOverviewArguments".
 */
export interface AssistantToolsProjectOverviewArguments {}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeSearchArguments".
 */
export interface AssistantToolsNodeSearchArguments {
  search?: string;
  kind?: string;
  cursor?: string;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeReadArguments".
 */
export interface AssistantToolsNodeReadArguments {
  nodeId: CoreId;
  offset?: CoreCounter;
  limit?: number;
}
export interface AssistantToolsNodeHistoryArguments1 {
  nodeId: CoreId;
  mode: 'list' | 'detail';
  cursor?: string;
  limit?: number;
  resultVersionId?: CoreId;
  offset?: CoreCounter;
  sourceOffset?: CoreCounter;
  inputOffset?: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAssetSearchArguments".
 */
export interface AssistantToolsAssetSearchArguments {
  search?: string;
  kind?: 'text' | 'image' | 'video' | 'audio';
  cursor?: string;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAssetReadArguments".
 */
export interface AssistantToolsAssetReadArguments {
  assetId: CoreId;
  usageCursor?: string;
  offset?: CoreCounter;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeCreateArguments".
 */
export interface AssistantToolsNodeCreateArguments {
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
  title?: string;
  /**
   * Optional placement anchor. Omit by default. Its basisRef must come from node_read of this anchor node, never timeline_get or timeline_plan.
   */
  anchor?: {
    nodeId: CoreId;
    basisRef: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTextSaveArguments".
 */
export interface AssistantToolsTextSaveArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  text: string;
  format?: 'plain' | 'markdown';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNode".
 */
export interface AssistantToolsNode {
  nodeId: CoreId;
  title: string;
  kind: string;
  revision: CoreRevision;
  locked: boolean;
  resultVersionId: CoreId | null;
  selectionRevision: CoreCounter;
  creationMode: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAsset".
 */
export interface AssistantToolsAsset {
  assetId: CoreId;
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
  name: string;
  fingerprint: CoreFingerprint;
  metadata: Metadata | Metadata1 | Metadata2 | Metadata3 | MotionMetadata;
}
export interface Metadata {
  mimeType: string;
  sizeBytes: number;
  encoding: 'utf-8';
  format: 'plain' | 'markdown';
}
export interface Metadata1 {
  mimeType: string;
  sizeBytes: number;
  width: number;
  height: number;
  displayAspectRatio?: CoreRational;
  displaySize?: {
    width: number;
    height: number;
  };
}
export interface Metadata2 {
  mimeType: string;
  sizeBytes: number;
  width: number;
  height: number;
  duration: {
    ticks: number;
    ticksPerSecond: number;
  };
  frameRate: CoreRational;
  hasAudio: boolean;
  displayAspectRatio?: CoreRational;
  displaySize?: {
    width: number;
    height: number;
  };
}
export interface Metadata3 {
  mimeType: string;
  sizeBytes: number;
  duration: {
    ticks: number;
    ticksPerSecond: number;
  };
  sampleRate: number;
  channels: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionMetadata".
 */
export interface MotionMetadata {
  mimeType: 'application/vnd.opendirector.motion+json';
  sizeBytes: number;
  width: number;
  height: number;
  duration: {
    ticks: number;
    ticksPerSecond: 35280000;
  };
  frameRate: {numerator: 30; denominator: 1};
  rendererVersion: 'motion-2d-v1';
  layerCount: number;
  /**
   * @maxItems 128
   */
  dependencies: CoreAssetRef[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTextPage".
 */
export interface AssistantToolsTextPage {
  text: string;
  format: 'plain' | 'markdown';
  offset: CoreCounter;
  totalCharacters: CoreCounter;
  nextOffset: CoreCounter | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsLocation".
 */
export interface AssistantToolsLocation {
  nodeId: CoreId | null;
  resultVersionId: CoreId | null;
  assetId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsProjectOverviewData".
 */
export interface AssistantToolsProjectOverviewData {
  projectId: CoreId;
  name: string;
  changeCursor: CoreCounter;
  nodeCount: CoreCounter;
  counts: {
    [k: string]: CoreCounter;
  };
  assetCount: CoreCounter;
  activeJobCount: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeSearchData".
 */
export interface AssistantToolsNodeSearchData {
  /**
   * @maxItems 40
   */
  items: AssistantToolsNode[];
  total: CoreCounter;
  nextCursor: string | null;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeReadData".
 */
export interface AssistantToolsNodeReadData {
  node: AssistantToolsNode;
  asset: AssistantToolsAsset | null;
  content: AssistantToolsTextPage | null;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryItem".
 */
export interface AssistantToolsHistoryItem {
  resultVersionId: CoreId;
  sequence: CoreRevision;
  kind: string;
  assetId: CoreId;
  createdAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAssetSearchData".
 */
export interface AssistantToolsAssetSearchData {
  /**
   * @maxItems 40
   */
  items: AssistantToolsAsset[];
  total: CoreCounter;
  nextCursor: string | null;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAssetReadData".
 */
export interface AssistantToolsAssetReadData {
  asset: AssistantToolsAsset;
  origin: {
    nodeId: CoreId;
    titleAtCreation: string;
    currentTitle: string | null;
    state: string;
  };
  currentUseCount: CoreCounter;
  resultVersionCount: CoreCounter;
  /**
   * @maxItems 10
   */
  usages:
    | []
    | [
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ]
    | [
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        },
        {
          [k: string]: unknown;
        }
      ];
  nextUsageCursor: string | null;
  content: AssistantToolsTextPage | null;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsDetailData".
 */
export interface AssistantToolsDetailData {
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAssetImportUrlData".
 */
export interface AssistantToolsAssetImportUrlData {
  nodeId: CoreId | null;
  jobId: CoreId;
  submitted: true;
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
  /**
   * @maxItems 5
   */
  outputs:
    | []
    | [AssistantToolsMediaEditOutput]
    | [AssistantToolsMediaEditOutput, AssistantToolsMediaEditOutput]
    | [AssistantToolsMediaEditOutput, AssistantToolsMediaEditOutput, AssistantToolsMediaEditOutput]
    | [
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput
      ]
    | [
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditOutput".
 */
export interface AssistantToolsMediaEditOutput {
  nodeId: CoreId;
  resultVersionId: CoreId;
  assetId: CoreId;
  title: string;
  kind: 'image' | 'video' | 'audio';
  created: boolean;
  currentlyAdopted: boolean;
  nodeExists: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobListData".
 */
export interface AssistantToolsJobListData {
  /**
   * @minItems 0
   * @maxItems 100
   */
  items: AssistantToolsJobView[];
  nextCursor: JobsPageCursor | null;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPageCursor".
 */
export interface JobsPageCursor {
  acceptedAt: CoreTimestamp;
  jobId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobGetData".
 */
export interface AssistantToolsJobGetData {
  task: AssistantToolsJobView;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobCancelData".
 */
export interface AssistantToolsJobCancelData {
  task: AssistantToolsJobView | null;
  controlAccepted: true;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobReconcileData".
 */
export interface AssistantToolsJobReconcileData {
  task: AssistantToolsJobView | null;
  controlAccepted: true;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobResumeData".
 */
export interface AssistantToolsJobResumeData {
  task: AssistantToolsJobView | null;
  controlAccepted: true;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsGenerationCatalogData".
 */
export interface AssistantToolsGenerationCatalogData {
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
  nodeId: CoreId | null;
  defaultModelConfigId: CoreId | null;
  /**
   * @maxItems 50
   */
  items: {
    [k: string]: unknown;
  }[];
  modelSettingsRevision: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsGenerationGetData".
 */
export interface AssistantToolsGenerationGetData {
  node: AssistantToolsNode;
  spec: {
    [k: string]: unknown;
  } | null;
  /**
   * @maxItems 128
   */
  references: {
    [k: string]: unknown;
  }[];
  modelAvailability: {
    [k: string]: unknown;
  };
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsGenerationSaveData".
 */
export interface AssistantToolsGenerationSaveData {
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAudioVoicesData".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsVoicesResponse".
 */
export interface ModelsVoicesResponse {
  contractVersion: 1;
  action: 'voices';
  modelConfigId: CoreId;
  modelRevision: number;
  defaultVoiceId: null | 'Chinese (Mandarin)_Sweet_Lady';
  /**
   * @maxItems 6
   */
  voices:
    | []
    | [
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        }
      ]
    | [
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        }
      ]
    | [
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        }
      ]
    | [
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        }
      ]
    | [
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        }
      ]
    | [
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        },
        {
          id:
            | 'Chinese (Mandarin)_Reliable_Executive'
            | 'Chinese (Mandarin)_News_Anchor'
            | 'Chinese (Mandarin)_Gentleman'
            | 'Chinese (Mandarin)_Warm_Bestie'
            | 'Chinese (Mandarin)_Male_Announcer'
            | 'Chinese (Mandarin)_Sweet_Lady';
          name: string;
        }
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsReferenceAddData".
 */
export interface AssistantToolsReferenceAddData {
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsReferenceRemoveData".
 */
export interface AssistantToolsReferenceRemoveData {
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsCreationPreflightData".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasCreationPreflightResponse".
 */
export interface CanvasCreationPreflightResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  specId: CoreId | null;
  inputsReady: boolean;
  executionAvailable: boolean;
  resolvedInputs: {
    referenceId: CoreId;
    sourceNodeId: CoreId;
    role: string;
    order: CoreCounter;
    asset: CoreAssetRef;
    resultVersionId: CoreId | null;
  }[];
  issues: {
    code: string;
    nodeId: CoreId;
    referenceId: CoreId | null;
  }[];
  inputBasisFingerprint?: CoreFingerprint | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsCreationSubmitData".
 */
export interface AssistantToolsCreationSubmitData {
  nodeId: CoreId;
  jobId: CoreId;
  submitted: true;
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeSelectResultData".
 */
export interface AssistantToolsNodeSelectResultData {
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditContextData".
 */
export interface AssistantToolsMediaEditContextData {
  node: AssistantToolsNode;
  asset: AssistantToolsAsset | null;
  sourceResultVersionId: CoreId | null;
  selectionRevision: CoreCounter;
  /**
   * @maxItems 3
   */
  operations: [] | [Items] | [Items, Items] | [Items, Items, Items];
  geometry: AssistantToolsMediaEditGeometry | null;
  durationSeconds: number | null;
  firstFrameSeconds: number | null;
  lastFrameSeconds: number | null;
  changeCursor: CoreCounter;
}
export interface Items {
  key: string;
  available: boolean;
  reason: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditGeometry".
 */
export interface AssistantToolsMediaEditGeometry {
  width: number;
  height: number;
  coordinateSpace: 'oriented_then_rotated_flipped_pixels';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditData".
 */
export interface AssistantToolsMediaEditData {
  nodeId: CoreId;
  jobId: CoreId | null;
  noChange: boolean;
  submitted: boolean;
  operation: ProjectMediaEditOperation;
  /**
   * @maxItems 5
   */
  outputs:
    | []
    | [AssistantToolsMediaEditOutput]
    | [AssistantToolsMediaEditOutput, AssistantToolsMediaEditOutput]
    | [AssistantToolsMediaEditOutput, AssistantToolsMediaEditOutput, AssistantToolsMediaEditOutput]
    | [
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput
      ]
    | [
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput,
        AssistantToolsMediaEditOutput
      ];
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineGetData".
 */
export interface AssistantToolsTimelineGetData {
  node: AssistantToolsNode;
  documentId: CoreId;
  documentRevision: CoreCounter;
  subtitleDocumentId: CoreId;
  subtitleRevision: CoreCounter;
  output: Output;
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  durationSeconds: number;
  capabilities: Capabilities;
  /**
   * @maxItems 6
   */
  tracks:
    | []
    | [AssistantToolsTimelineTrack]
    | [AssistantToolsTimelineTrack, AssistantToolsTimelineTrack]
    | [AssistantToolsTimelineTrack, AssistantToolsTimelineTrack, AssistantToolsTimelineTrack]
    | [
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack
      ]
    | [
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack
      ]
    | [
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack,
        AssistantToolsTimelineTrack
      ];
  /**
   * @maxItems 40
   */
  items: AssistantToolsTimelineClip[];
  totalItems: CoreCounter;
  nextCursor: string | null;
  history: {
    undoAvailable: boolean;
    redoAvailable: boolean;
  };
  changeCursor: CoreCounter;
}
export interface Capabilities {
  ticksPerSecond: CoreCounter;
  frameRate: CoreCounter;
  defaultDuration: CoreCounter;
  maxSubtitleCharacters: CoreCounter;
  maxSubtitleLines: CoreCounter;
  splitKinds: string[];
  sourceKinds: string[];
  maxDimension: CoreCounter;
  maxPixels: CoreCounter;
  minimumTicks: {
    image: CoreCounter;
    video: CoreCounter;
    audio: CoreCounter;
    text: CoreCounter;
    motion: CoreCounter;
  };
  maxAudioTracks: 3;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineTrack".
 */
export interface AssistantToolsTimelineTrack {
  trackId: CoreId;
  kind: 'visual' | 'audio' | 'subtitle' | 'motion';
  index: CoreCounter;
  clipCount: CoreCounter;
  volume: number | null;
  muted: boolean | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineClip".
 */
export interface AssistantToolsTimelineClip {
  clipId: CoreId;
  trackId: CoreId;
  index: CoreCounter;
  kind: 'image' | 'video' | 'audio' | 'text' | 'color' | 'motion';
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  startSeconds: number;
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  endSeconds: number;
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  durationSeconds: number;
  sourceInSeconds: number | null;
  sourceOutSeconds: number | null;
  assetId: CoreId | null;
  sourceNodeId: CoreId | null;
  sourceResultVersionId: CoreId | null;
  sourceUseCount: CoreCounter;
  text: string | null;
  volume: number | null;
  muted: boolean | null;
  transform: ProjectTimelineMotionTransform | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelinePlanData".
 */
export interface AssistantToolsTimelinePlanData {
  nodeId: CoreId;
  fingerprint: CoreFingerprint;
  output: Output;
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  durationSeconds: number;
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  visualEndSeconds: number;
  canRender: boolean;
  issueCount: CoreCounter;
  /**
   * @maxItems 40
   */
  issues: AssistantToolsTimelineIssue[];
  /**
   * @maxItems 40
   */
  items: AssistantToolsTimelinePlanItem[];
  totalItems: CoreCounter;
  nextCursor: string | null;
  changeCursor: CoreCounter;
  /**
   * @maxItems 8
   */
  matchingOutputs:
    | []
    | [CanvasMatchingTimelineOutput]
    | [CanvasMatchingTimelineOutput, CanvasMatchingTimelineOutput]
    | [CanvasMatchingTimelineOutput, CanvasMatchingTimelineOutput, CanvasMatchingTimelineOutput]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineIssue".
 */
export interface AssistantToolsTimelineIssue {
  code: string;
  message: string;
  clipId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelinePlanItem".
 */
export interface AssistantToolsTimelinePlanItem {
  clipId: CoreId;
  kind: 'image' | 'video' | 'audio' | 'text' | 'color' | 'motion';
  nativeAudio: boolean;
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  startSeconds: number;
  /**
   * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
   */
  endSeconds: number;
  available: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasMatchingTimelineOutput".
 */
export interface CanvasMatchingTimelineOutput {
  jobId: CoreId;
  resultVersionId: CoreId;
  assetId: CoreId;
  currentlyAdopted: boolean;
  /**
   * @maxItems 32
   */
  reasons: string[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineCreateData".
 */
export interface AssistantToolsTimelineCreateData {
  documentVersionId: CoreId;
  subtitleVersionId: CoreId;
  detailRef: CoreId;
  nodeId: CoreId;
  title: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineEditData".
 */
export interface AssistantToolsTimelineEditData {
  nodeId: CoreId;
  title: string;
  documentVersionId: CoreId;
  subtitleVersionId: CoreId;
  documentRevision: CoreCounter;
  subtitleRevision: CoreCounter;
  noChange: boolean;
  detailRef: CoreId;
  operation: CommandsTimelineOperation;
  actualTimes: {
    /**
     * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
     */
    startSeconds?: number;
    /**
     * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
     */
    endSeconds?: number;
    /**
     * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
     */
    sourceInSeconds?: number;
    /**
     * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
     */
    sourceOutSeconds?: number;
    /**
     * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
     */
    positionSeconds?: number;
    /**
     * Seconds; host aligns to 30 fps for visuals/subtitles or 48 kHz for audio, nearest boundary with midpoint upward. Actual aligned values are returned.
     */
    durationSeconds?: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineRenderData".
 */
export interface AssistantToolsTimelineRenderData {
  nodeId: CoreId;
  jobId: CoreId;
  submitted: true;
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
  outputNodeId?: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryStatusData".
 */
export interface AssistantToolsHistoryStatusData {
  contractVersion: 1;
  projectId: CoreId;
  revision: CoreCounter;
  undo: CanvasHistoryControl;
  redo: CanvasHistoryControl;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasHistoryControl".
 */
export interface CanvasHistoryControl {
  actionId: CoreId | null;
  summary: string | null;
  available: boolean;
  reason: string | null;
  nodeIds: CoreId[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryUndoData".
 */
export interface AssistantToolsHistoryUndoData {
  actionId: CoreId;
  detailRef: CoreId;
  nodeIds: CoreId[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryRedoData".
 */
export interface AssistantToolsHistoryRedoData {
  actionId: CoreId;
  detailRef: CoreId;
  nodeIds: CoreId[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsWebSearchData".
 */
export interface AssistantToolsWebSearchData {
  requestId: CoreId;
  snapshotId: CoreId;
  query: string;
  providerId: string;
  fetchedAt: CoreTimestamp;
  /**
   * @maxItems 10
   */
  sources:
    | []
    | [WebSearchSource]
    | [WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ];
  resultCount: number;
  nextCursor: string | null;
  usage: WebUsage;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebSearchSource".
 */
export interface WebSearchSource {
  sourceId: CoreId;
  title: string;
  url: string;
  snippet: string;
  publishedAt: string | null;
  evidence: 'search_summary';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebUsage".
 */
export interface WebUsage {
  searches: CoreCounter;
  reads: CoreCounter;
  responseBytes: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsWebReadData".
 */
export interface AssistantToolsWebReadData {
  requestId: CoreId;
  snapshotId: CoreId;
  source: WebPageSource;
  part: 'text' | 'links';
  text: string;
  offset: CoreCounter;
  totalCharacters: CoreCounter;
  /**
   * @maxItems 10
   */
  links:
    | []
    | [WebLink]
    | [WebLink, WebLink]
    | [WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink];
  linkCount: number;
  nextCursor: string | null;
  nextLinksCursor: string | null;
  usage: WebUsage;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebPageSource".
 */
export interface WebPageSource {
  sourceId: CoreId;
  title: string;
  url: string;
  requestedUrl: string;
  fetchedAt: CoreTimestamp;
  publishedAt: string | null;
  fingerprint: CoreFingerprint;
  evidence: 'page_text';
  contentComplete: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebLink".
 */
export interface WebLink {
  url: string;
  title: string;
  kind: 'page' | 'image' | 'video' | 'audio' | 'candidate';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionGetData".
 */
export interface AssistantToolsMotionGetData {
  node: AssistantToolsNode;
  resultVersionId: CoreId | null;
  scope: 'formal' | 'working';
  section: 'layers' | 'source' | 'content';
  sourceFingerprint: CoreFingerprint | null;
  width: number;
  height: number;
  durationSeconds: number;
  frameCount: number;
  working: {
    baseResultVersionId: CoreId | null;
    baseSelectionRevision: number;
    revision: number;
    dirty: boolean;
    conflict: boolean;
    undoCount: number;
    redoCount: number;
  } | null;
  diagnostic: {
    code: string;
    message: string;
  } | null;
  /**
   * @maxItems 40
   */
  items: (
    | {
        layerId: string;
        label: string;
        parentId: string | null;
        width: number;
        height: number;
        pose: Pose;
        startSeconds: number;
        sourceInSeconds: number;
        sourceOutSeconds: number;
        sourceDurationSeconds: number;
      }
    | Items1
  )[];
  source: AssistantToolsTextPage | null;
  totalItems: number;
  nextCursor: string | null;
  changeCursor: CoreCounter;
}
export interface Items1 {
  id: string;
  layerId: string;
  label: string;
  callIndex: number | null;
  call?: MotionSourceCall;
  /**
   * @minItems 1
   * @maxItems 64
   */
  fields: [MotionContentField, ...MotionContentField[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionContentField".
 */
export interface MotionContentField {
  /**
   * @minItems 1
   * @maxItems 8
   */
  path:
    | [number | string]
    | [number | string, number | string]
    | [number | string, number | string, number | string]
    | [number | string, number | string, number | string, number | string]
    | [number | string, number | string, number | string, number | string, number | string]
    | [number | string, number | string, number | string, number | string, number | string, number | string]
    | [
        number | string,
        number | string,
        number | string,
        number | string,
        number | string,
        number | string,
        number | string
      ]
    | [
        number | string,
        number | string,
        number | string,
        number | string,
        number | string,
        number | string,
        number | string,
        number | string
      ];
  label: string;
  kind: 'number' | 'text' | 'color' | 'choice' | 'boolean';
  value: number | string | boolean;
  minimum?: number;
  maximum?: number;
  step?: number;
  maxLength?: number;
  /**
   * @minItems 1
   * @maxItems 16
   */
  options?:
    | [
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ]
    | [
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        },
        {
          value: number | string | boolean;
          label: string;
        }
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionEditData".
 */
export interface AssistantToolsMotionEditData {
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  workingRevision: number | null;
  dirty: boolean | null;
  published: boolean;
  noChange: boolean;
  detailRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionPlanData".
 */
export interface AssistantToolsMotionPlanData {
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  canRender: boolean;
  reason: string | null;
  delivery: 'video_node' | 'image_node';
  /**
   * @maxItems 5
   */
  frames:
    | []
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number];
  width: number;
  height: number;
  durationSeconds: number;
  inputFingerprint: CoreFingerprint | null;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionRenderData".
 */
export interface AssistantToolsMotionRenderData {
  nodeId: CoreId;
  jobId: CoreId;
  submitted: true;
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionExtractFrameData".
 */
export interface AssistantToolsMotionExtractFrameData {
  nodeId: CoreId;
  jobId: CoreId;
  submitted: true;
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionRepairPlanData".
 */
export interface AssistantToolsMotionRepairPlanData {
  nodeId: CoreId;
  sourceJobId: CoreId;
  canRepair: boolean;
  reason: string | null;
  inputFingerprint: CoreFingerprint | null;
  changeCursor: CoreCounter;
  /**
   * @maxItems 8
   */
  diagnostics:
    | []
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ]
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ]
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ]
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ]
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ]
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ]
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ]
    | [
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        },
        {
          stage: string;
          code: string;
          path?: string;
          layerId?: string;
          message: string;
        }
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionRepairData".
 */
export interface AssistantToolsMotionRepairData {
  nodeId: CoreId;
  jobId: CoreId;
  submitted: true;
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionInspectPlanData".
 */
export interface AssistantToolsMotionInspectPlanData {
  changeCursor: CoreCounter;
  nodeId: CoreId;
  canInspect: boolean;
  reason: string | null;
  inputFingerprint: CoreFingerprint | null;
  /**
   * @minItems 0
   * @maxItems 7
   */
  frames:
    | []
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number]
    | [number, number, number, number, number, number]
    | [number, number, number, number, number, number, number];
  cachedJobId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionInspectData".
 */
export interface AssistantToolsMotionInspectData {
  nodeId: CoreId;
  jobId: CoreId;
  submitted: true;
  waitingRequested: boolean;
  detailRef: CoreId;
  task: AssistantToolsJobView | null;
  waitResult: AssistantToolsAwaitJobsData | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryListData".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryListResponse".
 */
export interface MotionLibraryListResponse {
  contractVersion: 1;
  items: MotionLibraryItem[];
  total: number;
  nextCursor: MotionLibraryCursor | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryItem".
 */
export interface MotionLibraryItem {
  libraryId: CoreId;
  version: number;
  source: 'builtin' | 'user';
  name: string;
  description: string;
  fingerprint: CoreFingerprint;
  bundleFingerprint: CoreFingerprint;
  readOnly: boolean;
  updatedAt: string;
  width: number;
  height: number;
  duration: number;
  ticksPerSecond: number;
  resourceCount: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryCursor".
 */
export interface MotionLibraryCursor {
  offset: number;
  fingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryGetData".
 */
export interface AssistantToolsMotionLibraryGetData {
  item: MotionLibraryItem;
  source: AssistantToolsTextPage | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryActionResponse".
 */
export interface MotionLibraryActionResponse {
  contractVersion: 1;
  operationId: CoreId;
  action: 'save' | 'delete';
  item: MotionLibraryItem;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionInspectionGetData".
 */
export interface AssistantToolsMotionInspectionGetData {
  changeCursor: CoreCounter;
  jobId: CoreId;
  nodeId: CoreId;
  status: 'queued' | 'running' | 'interrupted' | 'succeeded' | 'failed' | 'cancelled' | 'expired';
  evidence: MotionInspectionEvidence | null;
}
export interface AssistantToolsResult1 {
  tool: string;
  status: 'succeeded' | 'failed' | 'rejected' | 'not_executed' | 'unknown';
  data: {
    [k: string]: unknown;
  } | null;
  error: AssistantToolsFailure | null;
  basisRef: CoreId | null;
  operationId: CoreId | null;
  location: AssistantToolsLocation | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsCatalog".
 */
export interface AssistantToolsCatalog {
  version: CoreFingerprint;
  /**
   * @maxItems 51
   */
  tools: AssistantToolsDescriptor[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeBasisSnapshot".
 */
export interface AssistantToolsNodeBasisSnapshot {
  scope: 'node_current';
  node: CoreNode;
  asset: AssistantToolsAsset | null;
  /**
   * @maxItems 50
   */
  groupVersions: CoreObjectVersion[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CorePresentation".
 */
export interface CorePresentation {
  x: number;
  y: number;
  width: number;
  height: number;
  zIndex: number;
  groupId: string | null;
  visible: boolean;
  initialSize?: {
    width: number;
    height: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreSubjectNode".
 */
export interface CoreSubjectNode {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'subject';
  title: string;
  presentation: CorePresentation;
  locked: boolean;
  binding: {
    role: 'editor';
    documentId: string;
  };
  currentResultVersionId: null;
  selectionRevision: number;
  runEpoch: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreTimelineNode".
 */
export interface CoreTimelineNode {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'timeline';
  title: string;
  presentation: CorePresentation;
  locked: boolean;
  binding: {
    role: 'editor';
    documentId: string;
  };
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreMotionNode".
 */
export interface CoreMotionNode {
  id: string;
  projectId: string;
  schemaVersion: 2;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'motion';
  title: string;
  presentation: CorePresentation;
  locked: boolean;
  binding: {
    role: 'editor';
    documentId: string;
    generationSpecId: CoreId;
  };
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobListArguments".
 */
export interface AssistantToolsJobListArguments {
  /**
   * @minItems 1
   */
  statuses?: [JobsStatus, ...JobsStatus[]];
  targetNodeId?: CoreId;
  limit?: number;
  after?: JobsPageCursor | null;
  bucket?: 'active' | 'attention' | 'finished';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobGetArguments".
 */
export interface AssistantToolsJobGetArguments {
  jobId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAwaitJobsArguments".
 */
export interface AssistantToolsAwaitJobsArguments {
  /**
   * @minItems 1
   * @maxItems 8
   */
  jobIds:
    | [CoreId]
    | [CoreId, CoreId]
    | [CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId]
    | [CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId, CoreId];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobCancelArguments".
 */
export interface AssistantToolsJobCancelArguments {
  jobId: CoreId;
  basisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobReconcileArguments".
 */
export interface AssistantToolsJobReconcileArguments {
  jobId: CoreId;
  basisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobResumeArguments".
 */
export interface AssistantToolsJobResumeArguments {
  jobId: CoreId;
  basisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsJobBasisSnapshot".
 */
export interface AssistantToolsJobBasisSnapshot {
  scope: 'job_current';
  projectId: CoreId;
  jobId: CoreId;
  revision: CoreRevision;
}
export interface AssistantToolsGenerationCatalogArguments1 {
  kind?: 'text' | 'image' | 'video' | 'audio' | 'motion';
  nodeId?: CoreId;
  modelConfigId?: CoreId;
  /**
   * Unsaved parameter context for deriving the adapter dynamic schema and defaults; this read does not save configuration.
   */
  parameters?: {
    [k: string]: unknown;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsGenerationGetArguments".
 */
export interface AssistantToolsGenerationGetArguments {
  nodeId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsCreationPreflightArguments".
 */
export interface AssistantToolsCreationPreflightArguments {
  nodeId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAudioVoicesArguments".
 */
export interface AssistantToolsAudioVoicesArguments {
  modelConfigId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsGenerationSaveArguments".
 */
export interface AssistantToolsGenerationSaveArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  /**
   * @maxItems 256
   */
  promptParts?: (
    | {
        type: 'text';
        text: string;
      }
    | {
        type: 'reference';
        referenceId: CoreId;
      }
    | MotionLibraryPromptPart
  )[];
  modelConfigId?: CoreId;
  capabilityKey?: string;
  parameters?: {
    [k: string]: unknown;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsReferenceAddArguments".
 */
export interface AssistantToolsReferenceAddArguments {
  nodeId: CoreId;
  sourceNodeId: CoreId;
  basisRef: CoreId;
  sourceBasisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsReferenceRemoveArguments".
 */
export interface AssistantToolsReferenceRemoveArguments {
  nodeId: CoreId;
  referenceId: CoreId;
  basisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsCreationSubmitArguments".
 */
export interface AssistantToolsCreationSubmitArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  wait?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsNodeSelectResultArguments".
 */
export interface AssistantToolsNodeSelectResultArguments {
  nodeId: CoreId;
  resultVersionId: CoreId;
  basisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsGenerationBasisSnapshot".
 */
export interface AssistantToolsGenerationBasisSnapshot {
  scope: 'generation_current';
  projectId: CoreId;
  nodeId: CoreId;
  configuration: {
    [k: string]: unknown;
  };
  modelSettingsRevision: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsPreflightBasisSnapshot".
 */
export interface AssistantToolsPreflightBasisSnapshot {
  scope: 'generation_preflight';
  projectId: CoreId;
  nodeId: CoreId;
  specId: CoreId;
  inputBasisFingerprint: CoreFingerprint;
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditContextArguments".
 */
export interface AssistantToolsMediaEditContextArguments {
  nodeId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditArguments".
 */
export interface AssistantToolsMediaEditArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  operation: AssistantToolsMediaEditIntent;
  wait?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMediaEditBasisSnapshot".
 */
export interface AssistantToolsMediaEditBasisSnapshot {
  scope: 'media_edit_current';
  projectId: CoreId;
  nodeId: CoreId;
  context: CanvasMediaEditContextResponse;
  geometry: AssistantToolsMediaEditGeometry | null;
  frameBounds: {
    first: CoreCounter;
    last: CoreCounter;
  } | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasMediaEditContextResponse".
 */
export interface CanvasMediaEditContextResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  node: CoreNode;
  /**
   * @minItems 1
   */
  expectedVersions: [CoreObjectVersion, ...CoreObjectVersion[]];
  operations: Items[];
  asset: ProjectAsset | null;
  sourceResultVersionId: CoreId | null;
  selectionRevision: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectImportSource".
 */
export interface ProjectImportSource {
  projectId: CoreId;
  projectName: string;
  assetId: CoreId;
  assetName: string;
  fingerprint: CoreFingerprint;
  assetCreatedAt: CoreTimestamp;
  sourceKind: 'upload' | 'manual' | 'generated' | 'edited' | 'rendered' | 'imported' | 'downloaded';
  originNode: {
    nodeId: string;
    kind: CoreNodeKind;
    titleAtCreation: string;
  };
  networkSource?: DownloadsSource;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineGetArguments".
 */
export interface AssistantToolsTimelineGetArguments {
  nodeId: CoreId;
  clipId?: CoreId;
  trackId?: CoreId;
  cursor?: string | null;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelinePlanArguments".
 */
export interface AssistantToolsTimelinePlanArguments {
  nodeId: CoreId;
  cursor?: string | null;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineBasisSnapshot".
 */
export interface AssistantToolsTimelineBasisSnapshot {
  scope: 'timeline_current' | 'timeline_plan';
  projectId: CoreId;
  nodeId: CoreId;
  /**
   * @maxItems 3
   */
  expectedVersions:
    | []
    | [CoreObjectVersion]
    | [CoreObjectVersion, CoreObjectVersion]
    | [CoreObjectVersion, CoreObjectVersion, CoreObjectVersion];
  context: AssistantToolsTimelineGetData | AssistantToolsTimelinePlanData;
  planFingerprint: CoreFingerprint | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineCreateArguments".
 */
export interface AssistantToolsTimelineCreateArguments {
  title?: string;
  /**
   * Optional placement anchor. Omit by default. Its basisRef must come from node_read of this anchor node, never timeline_get or timeline_plan.
   */
  anchor?: {
    nodeId: CoreId;
    basisRef: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineEditArguments".
 */
export interface AssistantToolsTimelineEditArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  operation: AssistantToolsTimelineEditIntent;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsTimelineRenderArguments".
 */
export interface AssistantToolsTimelineRenderArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  wait?: boolean;
  delivery?: JobsRenderDelivery;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryStatusArguments".
 */
export interface AssistantToolsHistoryStatusArguments {}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryBasisSnapshot".
 */
export interface AssistantToolsHistoryBasisSnapshot {
  scope: 'canvas_history';
  projectId: CoreId;
  status: AssistantToolsHistoryStatusData;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryUndoArguments".
 */
export interface AssistantToolsHistoryUndoArguments {
  basisRef: CoreId;
  actionId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsHistoryRedoArguments".
 */
export interface AssistantToolsHistoryRedoArguments {
  basisRef: CoreId;
  actionId: CoreId;
}
export interface AssistantToolsWebSearchArguments1 {
  query?: string;
  /**
   * @maxItems 5
   */
  domains?:
    | []
    | [string]
    | [string, string]
    | [string, string, string]
    | [string, string, string, string]
    | [string, string, string, string, string];
  freshness?: 'any' | 'day' | 'week' | 'month' | 'year';
  cursor?: string;
  limit?: number;
}
export interface AssistantToolsWebReadArguments1 {
  url?: string;
  cursor?: string;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsAssetImportUrlArguments".
 */
export interface AssistantToolsAssetImportUrlArguments {
  url: string;
  sourcePage?: string;
  sourceRef?: {
    snapshotId: CoreId;
    sourceId: CoreId;
  };
  title?: string;
  wait?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionGetArguments".
 */
export interface AssistantToolsMotionGetArguments {
  nodeId: CoreId;
  resultVersionId?: CoreId;
  scope?: 'formal' | 'working';
  section?: 'layers' | 'source' | 'content';
  layerId?: string;
  cursor?: string;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionEditArguments".
 */
export interface AssistantToolsMotionEditArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  operation:
    | {
        key: 'transform';
        layerId: string;
        pose: Pose;
      }
    | {
        key: 'move';
        layerId: string;
        startSeconds: number;
      }
    | {
        key: 'trim';
        layerId: string;
        startSeconds: number;
        sourceInSeconds: number;
        sourceOutSeconds: number;
      }
    | {
        key: 'undo' | 'redo' | 'publish' | 'discard' | 'rebase';
      }
    | {
        key: 'content';
        itemId: string;
        /**
         * @minItems 1
         * @maxItems 12
         */
        path:
          | [string | number]
          | [string | number, string | number]
          | [string | number, string | number, string | number]
          | [string | number, string | number, string | number, string | number]
          | [string | number, string | number, string | number, string | number, string | number]
          | [string | number, string | number, string | number, string | number, string | number, string | number]
          | [
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number
            ]
          | [
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number
            ]
          | [
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number
            ]
          | [
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number
            ]
          | [
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number
            ]
          | [
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number,
              string | number
            ];
        value: string | number | boolean;
      };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionPlanArguments".
 */
export interface AssistantToolsMotionPlanArguments {
  nodeId: CoreId;
  resultVersionId?: CoreId;
  delivery?: 'video_node' | 'image_node';
  /**
   * @minItems 1
   * @maxItems 5
   */
  frames?:
    | [('first' | 'last') | number]
    | [('first' | 'last') | number, ('first' | 'last') | number]
    | [('first' | 'last') | number, ('first' | 'last') | number, ('first' | 'last') | number]
    | [
        ('first' | 'last') | number,
        ('first' | 'last') | number,
        ('first' | 'last') | number,
        ('first' | 'last') | number
      ]
    | [
        ('first' | 'last') | number,
        ('first' | 'last') | number,
        ('first' | 'last') | number,
        ('first' | 'last') | number,
        ('first' | 'last') | number
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionRenderArguments".
 */
export interface AssistantToolsMotionRenderArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  wait?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionExtractFrameArguments".
 */
export interface AssistantToolsMotionExtractFrameArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  wait?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionBasisSnapshot".
 */
export interface AssistantToolsMotionBasisSnapshot {
  scope: 'motion_working' | 'motion_plan' | 'motion_repair' | 'motion_inspect';
  projectId: CoreId;
  nodeId: CoreId;
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  context: {
    [k: string]: unknown;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionRepairArguments".
 */
export interface AssistantToolsMotionRepairArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  wait?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionRepairPlanArguments".
 */
export interface AssistantToolsMotionRepairPlanArguments {
  nodeId: CoreId;
  sourceJobId: CoreId;
  feedback?: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionInspectArguments".
 */
export interface AssistantToolsMotionInspectArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  wait?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionInspectPlanArguments".
 */
export interface AssistantToolsMotionInspectPlanArguments {
  nodeId: CoreId;
  scope?: 'formal' | 'working' | 'candidate';
  resultVersionId?: CoreId;
  sourceJobId?: CoreId;
  /**
   * @minItems 1
   * @maxItems 7
   */
  frames?:
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number]
    | [number, number, number, number, number, number]
    | [number, number, number, number, number, number, number];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionInspectionGetArguments".
 */
export interface AssistantToolsMotionInspectionGetArguments {
  jobId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryListArguments".
 */
export interface AssistantToolsMotionLibraryListArguments {
  search?: string;
  source?: 'all' | 'builtin' | 'user';
  after?: MotionLibraryCursor | null;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryGetArguments".
 */
export interface AssistantToolsMotionLibraryGetArguments {
  libraryId: CoreId;
  version: number;
  section?: 'metadata' | 'source';
  offset?: number;
  limit?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryAddArguments".
 */
export interface AssistantToolsMotionLibraryAddArguments {
  libraryId: CoreId;
  version: number;
  basisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibrarySaveArguments".
 */
export interface AssistantToolsMotionLibrarySaveArguments {
  nodeId: CoreId;
  basisRef: CoreId;
  name: string;
  description?: string;
  libraryId?: CoreId | null;
  expectedVersion?: number | null;
  libraryBasisRef?: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "AssistantToolsMotionLibraryDeleteArguments".
 */
export interface AssistantToolsMotionLibraryDeleteArguments {
  libraryId: CoreId;
  version: number;
  basisRef: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasGetQuery".
 */
export interface CanvasGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'node.get';
  payload: {
    nodeId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasResultsQuery".
 */
export interface CanvasResultsQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'node.results';
  payload: {
    nodeId: CoreId;
    after?: CoreCounter;
    limit?: number;
    changeCursor?: CoreCounter | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasCapabilitiesQuery".
 */
export interface CanvasCapabilitiesQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'node.capabilities';
  payload: {
    nodeId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasDeletePreviewQuery".
 */
export interface CanvasDeletePreviewQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'nodes.delete_preview';
  payload: {
    /**
     * @minItems 1
     */
    nodeIds: [CoreId, ...CoreId[]];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasTextImportPreviewQuery".
 */
export interface CanvasTextImportPreviewQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'text.import_preview';
  payload: {
    nodeId: CoreId;
    importToken: CoreId;
    fileName: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasImportFilePreviewQuery".
 */
export interface CanvasImportFilePreviewQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'node.import_file_preview';
  payload: {
    nodeId: CoreId;
    importToken: CoreId;
    name: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetListQuery".
 */
export interface FilesAssetListQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'asset.list';
  payload: {
    after?: string | null;
    limit?: number;
    changeCursor?: CoreCounter | null;
    kind?: FilesUploadKind | null;
    search?: string;
    includeDeleted?: boolean;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetGetQuery".
 */
export interface FilesAssetGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'asset.get';
  payload: {
    assetId: CoreId;
    changeCursor?: CoreCounter | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetUsagesQuery".
 */
export interface FilesAssetUsagesQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'asset.usages';
  payload: {
    assetId: CoreId;
    after?: string | null;
    limit?: number;
    changeCursor?: CoreCounter | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasSearchQuery".
 */
export interface CanvasSearchQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'node.search';
  payload: {
    search?: string;
    kind?: string | null;
    limit?: number;
    after?: string | null;
    changeCursor?: CoreCounter | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetSummaryQuery".
 */
export interface FilesAssetSummaryQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'asset.summary';
  payload: {};
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasReferenceStatusQuery".
 */
export interface CanvasReferenceStatusQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'reference.status';
  payload: {
    [k: string]: unknown;
  } & {
    targetNodeId?: CoreId;
    referenceId?: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasReferenceCandidatesQuery".
 */
export interface CanvasReferenceCandidatesQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'reference.candidates';
  payload: {
    anchorNodeId: CoreId;
    direction: 'upstream' | 'downstream';
    prospectiveKind?: CoreNodeKind;
    candidateNodeIds?: CoreId[];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasCreationPreflightQuery".
 */
export interface CanvasCreationPreflightQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'creation.preflight';
  payload: {
    nodeId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasGenerationGetQuery".
 */
export interface CanvasGenerationGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'generation.get';
  payload: {
    nodeId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetDeletePreviewQuery".
 */
export interface FilesAssetDeletePreviewQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'assets.delete_preview';
  payload: {
    /**
     * @minItems 1
     * @maxItems 200
     */
    assetIds: [CoreId, ...CoreId[]];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasResultDetailQuery".
 */
export interface CanvasResultDetailQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'node.result_detail';
  payload: {
    nodeId: CoreId;
    resultVersionId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasEditorContextQuery".
 */
export interface CanvasEditorContextQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'node.editor_context';
  payload: {
    nodeId: CoreId;
    changeCursor?: CoreCounter;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasDocumentGetQuery".
 */
export interface CanvasDocumentGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'document.get';
  payload: {
    nodeId: CoreId;
    documentId: CoreId;
    revision?: CoreRevision;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsListQuery".
 */
export interface JobsListQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'job.list';
  payload: JobsListPayload;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsListPayload".
 */
export interface JobsListPayload {
  /**
   * @minItems 1
   */
  statuses?: [JobsStatus, ...JobsStatus[]];
  targetNodeId?: CoreId;
  limit?: number;
  after?: JobsPageCursor | null;
  bucket?: 'active' | 'attention' | 'finished';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsGetQuery".
 */
export interface JobsGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'job.get';
  payload: {
    jobId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsWaitQuery".
 */
export interface JobsWaitQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'job.wait';
  payload: {
    jobId: CoreId;
    afterRevision: CoreRevision;
    timeoutMs: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasGenerationCatalogQuery".
 */
export interface CanvasGenerationCatalogQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'generation.catalog';
  payload: {
    [k: string]: unknown;
  } & {
    nodeId?: CoreId;
    /**
     * Unsaved parameter context for read-only option derivation.
     */
    parameters?: {
      [k: string]: unknown;
    };
    kind?: 'text' | 'image' | 'video' | 'audio' | 'motion';
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncDeltaQuery".
 */
export interface SyncDeltaQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'project.delta';
  payload: {
    after: CoreCounter;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasMediaEditContextQuery".
 */
export interface CanvasMediaEditContextQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'media.edit_context';
  payload: {
    nodeId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasTimelineGetQuery".
 */
export interface CanvasTimelineGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'timeline.get';
  payload: {
    nodeId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasTimelinePlanQuery".
 */
export interface CanvasTimelinePlanQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'timeline.plan';
  payload: {
    nodeId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasHistoryListQuery".
 */
export interface CanvasHistoryListQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'history.list';
  payload: {
    before?: CoreCounter | null;
    limit: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasHistoryStatusQuery".
 */
export interface CanvasHistoryStatusQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'history.status';
  payload: {};
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasMotionGetQuery".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGetQuery".
 */
export interface MotionGetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'motion.get';
  payload: {
    nodeId: CoreId;
    resultVersionId?: CoreId;
    includeProgram?: boolean;
    includeBundle?: boolean;
    scope?: 'formal' | 'working';
    includeContent?: boolean;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasMotionPlanQuery".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionPlanQuery".
 */
export interface MotionPlanQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'motion.plan';
  payload: {
    nodeId: CoreId;
    resultVersionId?: CoreId;
    includeProgram?: boolean;
    includeBundle?: boolean;
    scope?: 'formal' | 'working';
    delivery?: 'image_node' | 'video_node' | 'download';
    frame?: number;
    width?: number;
    height?: number;
    background?: string;
    /**
     * @minItems 1
     * @maxItems 5
     */
    frames?:
      | [number]
      | [number, number]
      | [number, number, number]
      | [number, number, number, number]
      | [number, number, number, number, number];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasMotionAssetQuery".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAssetQuery".
 */
export interface MotionAssetQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'motion.asset';
  payload: {
    assetId: CoreId;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionRepairPlanQuery".
 */
export interface MotionRepairPlanQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'motion.repair_plan';
  payload: {
    nodeId: CoreId;
    sourceJobId: CoreId;
    feedback?: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectPlanQuery".
 */
export interface MotionInspectPlanQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'motion.inspect_plan';
  payload: {
    nodeId: CoreId;
    scope?: 'formal' | 'working' | 'candidate';
    resultVersionId?: CoreId;
    sourceJobId?: CoreId;
    /**
     * @minItems 1
     * @maxItems 7
     */
    frames?:
      | [number]
      | [number, number]
      | [number, number, number]
      | [number, number, number, number]
      | [number, number, number, number, number]
      | [number, number, number, number, number, number]
      | [number, number, number, number, number, number, number];
    expectedCandidateFingerprint?: CoreFingerprint;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectionQuery".
 */
export interface MotionInspectionQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'motion.inspection';
  payload: {
    jobId: CoreId;
    includeContact?: boolean;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasGetResponse".
 */
export interface CanvasGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  node: CoreNode;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasResultsResponse".
 */
export interface CanvasResultsResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  results: ProjectResultVersion[];
  nextAfter: CoreCounter | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectResultVersion".
 */
export interface ProjectResultVersion {
  id: string;
  projectId: string;
  schemaVersion: 1;
  createdAt: string;
  nodeId: string;
  sequence: number;
  kind: 'uploaded' | 'manual' | 'generated' | 'edited' | 'rendered' | 'referenced';
  asset: CoreAssetRef;
  operationId: string;
  jobId: string | null;
  inputSnapshotId: string | null;
  outputIndex: number | null;
  sourceResultVersionId: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasCapabilitiesResponse".
 */
export interface CanvasCapabilitiesResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  revision: CoreRevision;
  operations: {
    key: string;
    available: boolean;
    reason: string | null;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasDeleteImpact".
 */
export interface CanvasDeleteImpact {
  nodeIds: CoreId[];
  specIds: CoreId[];
  documentIds: CoreId[];
  referenceIds: CoreId[];
  updatedSpecIds: CoreId[];
  lockedNodeIds: CoreId[];
  retainedAssetIds: CoreId[];
  retainedResultVersionIds: CoreId[];
  expectedVersions: CoreObjectVersion[];
  impactFingerprint: CoreFingerprint;
  canDelete: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasDeletePreviewResponse".
 */
export interface CanvasDeletePreviewResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  impact: CanvasDeleteImpact;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasTextImportPreviewResponse".
 */
export interface CanvasTextImportPreviewResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  text: string;
  format: 'plain' | 'markdown';
  fileName: string;
  fileFingerprint: CoreFingerprint;
  decodedTextFingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasImportFilePreviewResponse".
 */
export interface CanvasImportFilePreviewResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  expectedVersions: CoreObjectVersion[];
  incomingReferenceIds: CoreId[];
  impactFingerprint: CoreFingerprint | null;
  upload: FilesUploadReceipt;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasSearchEntry".
 */
export interface CanvasSearchEntry {
  node: CoreNode;
  asset: ProjectAsset | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasSearchResponse".
 */
export interface CanvasSearchResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  /**
   * @maxItems 200
   */
  items: CanvasSearchEntry[];
  total: CoreCounter;
  counts: {
    [k: string]: CoreCounter;
  };
  nextAfter: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasReferenceInputFact".
 */
export interface CanvasReferenceInputFact {
  sourceNodeId: CoreId;
  role: string;
  order: CoreCounter;
  asset: CoreAssetRef;
  resultVersionId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasReferenceStatusEntry".
 */
export interface CanvasReferenceStatusEntry {
  reference: CoreReference;
  targetNodeId: CoreId;
  state: 'matched' | 'pending' | 'stale' | 'unavailable' | 'unknown';
  reason:
    | 'INPUT_MATCHED'
    | 'NOT_USED'
    | 'NO_GENERATION_EVIDENCE'
    | 'INPUT_CHANGED'
    | 'INPUT_NOT_READY'
    | 'REFERENCE_UNAVAILABLE'
    | 'GENERATION_EVIDENCE_UNAVAILABLE'
    | 'REFERENCE_ASSET_DELETED';
  currentInput: CanvasReferenceInputFact | null;
  usedInput: CanvasReferenceInputFact | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreReference".
 */
export interface CoreReference {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  targetSpecId: string;
  sourceNodeId: string;
  binding: 'follow_current';
  role: 'reference';
  /**
   * Server-assigned insertion sequence. Immutable after creation; display and input enumeration only, excluded from historical content matching.
   */
  order: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasReferenceStatusResponse".
 */
export interface CanvasReferenceStatusResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  targetNodeId: CoreId;
  specId: CoreId | null;
  currentResultVersionId: CoreId | null;
  items: CanvasReferenceStatusEntry[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasReferenceCandidatesResponse".
 */
export interface CanvasReferenceCandidatesResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  anchorNodeId: CoreId;
  direction: 'upstream' | 'downstream';
  typeCandidates: {
    kind: CoreNodeKind;
    allowed: boolean;
    reason: string | null;
  }[];
  nodeCandidates: {
    nodeId: CoreId;
    kind: CoreNodeKind;
    allowed: boolean;
    reason: string | null;
    hasCurrentResult: boolean;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasGenerationGetResponse".
 */
export interface CanvasGenerationGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  node: CoreNode;
  spec: CoreGenerationSpec | null;
  references: CoreReference[];
  /**
   * @minItems 1
   */
  expectedVersions: [CoreObjectVersion, ...CoreObjectVersion[]];
  operations: {
    key: string;
    available: boolean;
    reason: string | null;
  }[];
  modelAvailability: {
    available: boolean;
    reason: string | null;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasResultDetailInput".
 */
export interface CanvasResultDetailInput {
  referenceId: CoreId | null;
  sourceNodeId: CoreId | null;
  sourceTitle: string;
  sourceNodeState: 'visible' | 'hidden' | 'deleted' | 'library';
  resultVersionId: CoreId | null;
  role: string;
  order: CoreCounter;
  asset: ProjectAsset | null;
  assetStatus: CanvasResultAssetStatus;
  sourceLibrary?: MotionLibrarySelection;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasResultInputComparison".
 */
export interface CanvasResultInputComparison {
  sourceNodeId: CoreId | null;
  role: string;
  historical: CanvasResultDetailInput | null;
  current: CanvasResultDetailInput | null;
  state: 'matched' | 'changed' | 'removed' | 'added' | 'unavailable';
  sourceLibrary?: MotionLibrarySelection;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasResultDetailResponse".
 */
export interface CanvasResultDetailResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  result: ProjectResultVersion;
  asset: ProjectAsset;
  assetStatus: CanvasResultAssetStatus;
  isCurrent: boolean;
  isLatest: boolean;
  origin: {
    nodeId: CoreId;
    titleAtCreation: string;
    currentTitle: string | null;
    state: 'visible' | 'hidden' | 'deleted';
  };
  snapshot: ProjectInputSnapshot | null;
  evidenceState: 'recorded' | 'not_applicable' | 'unavailable';
  historicalInputs: CanvasResultDetailInput[];
  current: {
    node: CoreNode | null;
    spec: CoreGenerationSpec | null;
    references: CoreReference[];
  };
  comparison: {
    state: 'matched' | 'changed' | 'not_applicable' | 'unavailable';
    changedFields: ('prompt' | 'model' | 'parameters' | 'references')[];
    inputs: CanvasResultInputComparison[];
  };
  canAdopt: boolean;
  adoptionReason:
    | (
        | 'NODE_DELETED'
        | 'NODE_LOCKED'
        | 'ASSET_DELETED'
        | 'ASSET_FILE_MISSING'
        | 'ASSET_FILE_CORRUPT'
        | 'ASSET_UNAVAILABLE'
        | 'ALREADY_CURRENT'
      )
    | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasEditorOperation".
 */
export interface CanvasEditorOperation {
  key: string;
  available: boolean;
  reason: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasEditorDocumentInfo".
 */
export interface CanvasEditorDocumentInfo {
  documentId: CoreId;
  kind: string;
  revision: CoreRevision;
  primary: boolean;
  editor: RuntimeDocumentEditor | null;
  editable: boolean;
  editingReason: string | null;
  operations: CanvasEditorOperation[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasEditorContextResponse".
 */
export interface CanvasEditorContextResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  node: CoreNode;
  state: 'bound' | 'not_bound';
  primaryDocumentId: CoreId | null;
  documents: CanvasEditorDocumentInfo[];
  operations: CanvasEditorOperation[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasDocumentGetResponse".
 */
export interface CanvasDocumentGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  nodeRevision: CoreRevision;
  documentId: CoreId;
  document: ProjectEditorDocument;
  context: CanvasEditorDocumentInfo;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasGenerationCapability".
 */
export interface CanvasGenerationCapability {
  key: string;
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
  adapterKey: string;
  adapterVersion: string;
  inputKinds: ('text' | 'image' | 'video' | 'audio' | 'motion')[];
  parameterSchemaKey: string | null;
  parameterSchema: {
    [k: string]: unknown;
  } | null;
  defaults: {
    [k: string]: unknown;
  };
  execution: {
    available: boolean;
    reason: string | null;
  };
  controls: JobsExecutorCapabilities;
  modelInputKinds?: ('text' | 'image' | 'video' | 'audio' | 'motion')[] | null;
  outputSizing?: {
    parameterKeys: string[];
    presets: {
      width: number;
      height: number;
      selection: string[];
      basis: 'estimated' | 'placeholder';
    }[];
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsExecutorCapabilities".
 */
export interface JobsExecutorCapabilities {
  cancel: boolean;
  reconcile: boolean;
  resumeModes: JobsRecoveryMode[];
  /**
   * @minItems 1
   */
  motionDeliveries?: ['image_node' | 'video_node' | 'download', ...('image_node' | 'video_node' | 'download')[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasGenerationCatalogResponse".
 */
export interface CanvasGenerationCatalogResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId | null;
  kind: CoreNodeKind;
  modelSettingsRevision: CoreCounter;
  defaultModelConfigId: CoreId | null;
  items: {
    modelConfigId: CoreId;
    modelId: string;
    modelRevision: CoreRevision;
    providerId: string;
    hasKey: boolean;
    capabilities: CanvasGenerationCapability[];
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasTimelineGetResponse".
 */
export interface CanvasTimelineGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  node: CoreNode;
  document: ProjectEditorDocument;
  subtitle: ProjectEditorDocument;
  expectedVersions: CoreObjectVersion[];
  duration: CoreCounter;
  capabilities: Capabilities;
  nodeId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasTimelinePlan".
 */
export interface CanvasTimelinePlan {
  version: string;
  ticksPerSecond: CoreCounter;
  output: Output;
  duration: CoreCounter;
  visualEnd: CoreCounter;
  visual: {
    clipId: CoreId;
    kind: 'image' | 'video' | 'color';
    assetId?: CoreId;
    start: CoreCounter;
    end: CoreCounter;
    sourceIn?: CoreCounter;
    sourceOut?: CoreCounter;
    fit?: 'contain';
    color?: string;
    available: boolean;
  }[];
  audio: {
    clipId: CoreId;
    assetId: CoreId;
    start: CoreCounter;
    end: CoreCounter;
    sourceIn: CoreCounter;
    sourceOut: CoreCounter;
    volume: number;
    muted: boolean;
    available: boolean;
    native: boolean;
  }[];
  subtitles: {
    clipId: CoreId;
    start: CoreCounter;
    end: CoreCounter;
    available: boolean;
    text: string;
    fontSize: CoreCounter;
    margin: CoreCounter;
    outline: CoreCounter;
    fontFingerprint: string;
    fontFamily: string;
  }[];
  fingerprint: string;
  issues: {
    code: string;
    clipId: CoreId;
    message: string;
  }[];
  motion: {
    clipId: CoreId;
    assetId: CoreId;
    fingerprint: CoreFingerprint;
    start: CoreCounter;
    end: CoreCounter;
    sourceIn: CoreCounter;
    sourceOut: CoreCounter;
    width: CoreCounter;
    height: CoreCounter;
    transform: ProjectTimelineMotionTransform;
    available: boolean;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasTimelinePlanResponse".
 */
export interface CanvasTimelinePlanResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  plan: CanvasTimelinePlan;
  /**
   * @maxItems 8
   */
  matchingOutputs:
    | []
    | [CanvasMatchingTimelineOutput]
    | [CanvasMatchingTimelineOutput, CanvasMatchingTimelineOutput]
    | [CanvasMatchingTimelineOutput, CanvasMatchingTimelineOutput, CanvasMatchingTimelineOutput]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ]
    | [
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput,
        CanvasMatchingTimelineOutput
      ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasHistoryState".
 */
export interface CanvasHistoryState {
  id: CoreId;
  projectId: CoreId;
  schemaVersion: 1;
  revision: CoreRevision;
  createdAt: CoreTimestamp;
  updatedAt: CoreTimestamp;
  /**
   * @maxItems 100
   */
  undoIds: CoreId[];
  /**
   * @maxItems 100
   */
  redoIds: CoreId[];
  branchRevision: CoreCounter;
  lastActionOperationId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasHistoryItem".
 */
export interface CanvasHistoryItem {
  id: CoreId;
  sequence: CoreCounter;
  operationId: CoreId;
  command: string;
  origin: 'ui' | 'agent' | 'cli' | 'system' | 'http';
  summary: string;
  createdAt: CoreTimestamp;
  state: 'applied' | 'undone' | 'abandoned' | 'event';
  kind: 'undoable' | 'barrier' | 'timeline' | 'event' | 'motion';
  outcome: 'applied' | 'accepted' | 'rejected';
  nodeIds: CoreId[];
  error: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasHistoryListResponse".
 */
export interface CanvasHistoryListResponse {
  contractVersion: 1;
  projectId: CoreId;
  revision: CoreCounter;
  nextBefore: CoreCounter | null;
  items: CanvasHistoryItem[];
  undo: CanvasHistoryControl;
  redo: CanvasHistoryControl;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasHistoryStatusResponse".
 */
export interface CanvasHistoryStatusResponse {
  contractVersion: 1;
  projectId: CoreId;
  revision: CoreCounter;
  undo: CanvasHistoryControl;
  redo: CanvasHistoryControl;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CanvasMotionReviewQuery".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionReviewQuery".
 */
export interface MotionReviewQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'motion.review';
  payload: {
    nodeId: CoreId;
    resultVersionId?: CoreId;
    scope?: 'formal' | 'working';
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsChangeSet".
 */
export interface CommandsChangeSet {
  contractVersion: 1;
  projectId: string;
  cursor: number;
  operationId: string;
  committedAt: string;
  /**
   * @minItems 1
   */
  changes: [CommandsChange, ...CommandsChange[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CommandsOperationQuery".
 */
export interface CommandsOperationQuery {
  contractVersion: 1;
  projectId: CoreId | null;
  query: 'operation.get';
  payload: {
    operationId: CoreId;
  };
}
export interface CommandsOperationResponse {
  contractVersion: 1;
  projectId: CoreId | null;
  operationId: CoreId;
  status: 'found' | 'not_found';
  receipt: CommandsReceipt | null;
}
export interface CommandsOperationRecord {
  schemaVersion: 1;
  requestFingerprint: CoreFingerprint;
  request: (CommandsCommand | CommandsLegacyCommand) | JobsEventCommand;
  receipt: CommandsReceipt;
  origin: 'ui' | 'agent' | 'cli' | 'system' | 'http';
  committedAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsEventCommand".
 */
export interface JobsEventCommand {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  command: 'job.record_event';
  /**
   * @minItems 1
   * @maxItems 1
   */
  expectedVersions: [
    {
      objectType: 'job';
      id: CoreId;
      revision: CoreRevision;
    }
  ];
  payload: {
    jobId: CoreId;
    executionId: CoreId | null;
    event:
      | 'hold'
      | 'claim'
      | 'progress'
      | 'submission'
      | 'cancel_request'
      | 'cancel_confirm'
      | 'interrupt'
      | 'fail'
      | 'resume'
      | 'reconcile'
      | 'outputs_ready'
      | 'outputs_registered'
      | 'control'
      | 'registration_failed'
      | 'registration_recovery';
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreProject".
 */
export interface CoreProject {
  id: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  name: string;
  archiveOrigin?: {
    projectId: string;
    referenceNamespace: string;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyPresentation".
 */
export interface CoreLegacyPresentation {
  x: number;
  y: number;
  width: number;
  height: number;
  zIndex: number;
  groupId: string | null;
  visible: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacySubjectNode".
 */
export interface CoreLegacySubjectNode {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'subject';
  title: string;
  presentation: CoreLegacyPresentation;
  locked: boolean;
  binding: {
    role: 'editor';
    documentId: string;
  };
  currentResultVersionId: null;
  selectionRevision: number;
  runEpoch: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyTimelineNode".
 */
export interface CoreLegacyTimelineNode {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  kind: 'timeline';
  title: string;
  presentation: CoreLegacyPresentation;
  locked: boolean;
  binding: {
    role: 'editor';
    documentId: string;
  };
  currentResultVersionId: string | null;
  selectionRevision: number;
  runEpoch: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "CoreLegacyReference".
 */
export interface CoreLegacyReference {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  targetSpecId: string;
  sourceNodeId: string;
  binding: 'follow_current';
  role: string;
  order: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "DownloadsSourceReference".
 */
export interface DownloadsSourceReference {
  snapshotId: CoreId;
  sourceId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "DownloadsSettings".
 */
export interface DownloadsSettings {
  contractVersion: 1;
  enabled: boolean;
  limits: {files: 6; fileBytes: 536870912; responseBytes: 1073741824; timeoutSeconds: 300};
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAudioWaveformData".
 */
export interface FilesAudioWaveformData {
  algorithm: 'peak-v1-512';
  fingerprint: CoreFingerprint;
  duration: {
    ticks: number;
    ticksPerSecond: number;
  };
  /**
   * @minItems 1
   * @maxItems 512
   */
  peaks: [number, ...number[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAudioWaveformResponse".
 */
export interface FilesAudioWaveformResponse {
  contractVersion: 1;
  projectId: CoreId;
  assetId: CoreId;
  waveform: FilesAudioWaveformData;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesPublishManifest".
 */
export interface FilesPublishManifest {
  schemaVersion: 1;
  request: FilesPublicationCommand;
  requestFingerprint: CoreFingerprint;
  asset: ProjectAsset;
  importToken: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesRecoveryOptions".
 */
export interface FilesRecoveryOptions {
  contractVersion: 1;
  resume: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesRecoveryReport".
 */
export interface FilesRecoveryReport {
  contractVersion: 1;
  projectId: CoreId;
  items: {
    operationId: CoreId | null;
    assetId: CoreId | null;
    status: 'pending' | 'committed' | 'rejected' | 'resumed' | 'issue';
    code: string;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetOrigin".
 */
export interface FilesAssetOrigin {
  nodeId: CoreId;
  titleAtCreation: string;
  currentTitle: string | null;
  state: 'visible' | 'hidden' | 'deleted';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetEntry".
 */
export interface FilesAssetEntry {
  asset: ProjectAsset;
  origin: FilesAssetOrigin;
  currentUseCount: CoreCounter;
  resultVersionCount: CoreCounter;
  deletion?: ProjectAssetDeletion | null;
  cleanupPending?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetDeletion".
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectAssetDeletion".
 */
export interface ProjectAssetDeletion {
  id: CoreId;
  projectId: CoreId;
  schemaVersion: 1;
  createdAt: CoreTimestamp;
  assetId: CoreId;
  operationId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetListResponse".
 */
export interface FilesAssetListResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  /**
   * @maxItems 200
   */
  items: FilesAssetEntry[];
  total: CoreCounter;
  nextAfter: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetGetResponse".
 */
export interface FilesAssetGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  assetId: CoreId;
  entry: FilesAssetEntry;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetUsagesResponse".
 */
export interface FilesAssetUsagesResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  assetId: CoreId;
  scope: 'current_nodes_and_result_versions' | 'project_dependencies';
  /**
   * @maxItems 200
   */
  items: FilesAssetUsage[];
  total: CoreCounter;
  nextAfter: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetSummaryResponse".
 */
export interface FilesAssetSummaryResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  total: CoreCounter;
  counts: {
    [k: string]: CoreCounter;
  };
  cover: FilesAssetEntry | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesArchivePrepareInput".
 */
export interface FilesArchivePrepareInput {
  contractVersion: 1;
  /**
   * @minItems 1
   * @maxItems 200
   */
  assetIds: [CoreId, ...CoreId[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesArchivePrepared".
 */
export interface FilesArchivePrepared {
  contractVersion: 1;
  projectId: CoreId;
  /**
   * @minItems 1
   * @maxItems 200
   */
  assetIds: [CoreId, ...CoreId[]];
  downloadToken: CoreId;
  expiresAt: CoreTimestamp;
  sizeBytes: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetCopyEntry".
 */
export interface FilesAssetCopyEntry {
  source: ProjectAsset;
  targetAssetId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetCopyManifest".
 */
export interface FilesAssetCopyManifest {
  schemaVersion: 1;
  request: CommandsNodesAddAssetsCommand & {
    payload?: {
      [k: string]: unknown;
    };
    [k: string]: unknown;
  };
  requestFingerprint: CoreFingerprint;
  sourceProjectName: string;
  /**
   * @minItems 1
   * @maxItems 200
   */
  entries: [FilesAssetCopyEntry, ...FilesAssetCopyEntry[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesFileImportEntry".
 */
export interface FilesFileImportEntry {
  upload: FilesUploadReceipt;
  name: string;
  targetAssetId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesFileImportManifest".
 */
export interface FilesFileImportManifest {
  schemaVersion: 1;
  request: CommandsNodesImportFilesCommand;
  requestFingerprint: CoreFingerprint;
  /**
   * @minItems 1
   * @maxItems 200
   */
  entries: [FilesFileImportEntry, ...FilesFileImportEntry[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetDeleteReason".
 */
export interface FilesAssetDeleteReason {
  code: string;
  message: string;
  objectId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetDeleteItem".
 */
export interface FilesAssetDeleteItem {
  asset: ProjectAsset;
  deletion: ProjectAssetDeletion | null;
  cleanupPending: boolean;
  currentNodeIds: CoreId[];
  resultVersionCount: CoreCounter;
  dependencyCount: CoreCounter;
  activeJobIds: CoreId[];
  reasons: FilesAssetDeleteReason[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetDeleteImpact".
 */
export interface FilesAssetDeleteImpact {
  /**
   * @minItems 1
   * @maxItems 200
   */
  assetIds: [CoreId, ...CoreId[]];
  items: FilesAssetDeleteItem[];
  currentNodeCount: CoreCounter;
  resultVersionCount: CoreCounter;
  dependencyCount: CoreCounter;
  bytesToClean: CoreCounter;
  allowed: boolean;
  impactFingerprint: CoreFingerprint;
  expectedVersions: CommandsExpectedVersions;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetDeletePreviewResponse".
 */
export interface FilesAssetDeletePreviewResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  impact: FilesAssetDeleteImpact;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesAssetDeleteManifest".
 */
export interface FilesAssetDeleteManifest {
  schemaVersion: 1;
  request: CommandsAssetsDeleteCommand;
  requestFingerprint: CoreFingerprint;
  createdAt: CoreTimestamp;
  /**
   * @minItems 1
   * @maxItems 200
   */
  entries: [
    {
      asset: ProjectAsset;
      deletionId: CoreId;
    },
    ...{
      asset: ProjectAsset;
      deletionId: CoreId;
    }[]
  ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "FilesVideoFramesResponse".
 */
export interface FilesVideoFramesResponse {
  contractVersion: 1;
  projectId: CoreId;
  assetId: CoreId;
  fingerprint: string;
  ticksPerSecond: 1000000;
  /**
   * @minItems 1
   */
  positions: [number, ...number[]];
  sourceOffsetTicks: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostInstanceRecord".
 */
export interface HostInstanceRecord {
  contractVersion: 1;
  instanceId: CoreId;
  dataKey: string;
  pid: number;
  url: string;
  token: string;
  startedAt: CoreTimestamp;
  state: 'starting' | 'ready' | 'recovering' | 'stopping' | 'stopped' | 'failed';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostHostStatus".
 */
export interface HostHostStatus {
  contractVersion: 1;
  instanceId: CoreId;
  dataKey: string;
  state: 'starting' | 'ready' | 'recovering' | 'stopping' | 'stopped' | 'failed';
  activeRequests: CoreCounter;
  activeWork: CoreCounter;
  openProjects: CoreId[];
  issues: {
    code: string;
    projectId: CoreId | null;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostWorkspaceState".
 */
export interface HostWorkspaceState {
  formatVersion: 1;
  projectIds: CoreId[];
  lastProjectId?: CoreId | null;
  recentProjectIds?: CoreId[];
  pendingStartProjectIds?: CoreId[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostEmptyRequest".
 */
export interface HostEmptyRequest {
  contractVersion: 1;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostBootstrapResponse".
 */
export interface HostBootstrapResponse {
  contractVersion: 1;
  url: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostExchangeRequest".
 */
export interface HostExchangeRequest {
  contractVersion: 1;
  code: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostSessionResponse".
 */
export interface HostSessionResponse {
  contractVersion: 1;
  instanceId: CoreId;
  csrfToken: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostProjectOpened".
 */
export interface HostProjectOpened {
  contractVersion: 1;
  project: CoreProject;
  recovery: FilesRecoveryReport;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostProjectClosed".
 */
export interface HostProjectClosed {
  contractVersion: 1;
  projectId: CoreId;
  closed: true;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostStopResponse".
 */
export interface HostStopResponse {
  contractVersion: 1;
  state: 'stopping';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostWorkspaceEnterInput".
 */
export interface HostWorkspaceEnterInput {
  contractVersion: 1;
  projectId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostWorkspaceInfo".
 */
export interface HostWorkspaceInfo {
  contractVersion: 1;
  projectsRoot: string;
  legacyProjectsRoot: string | null;
  projectId: CoreId | null;
  recentProjectIds: CoreId[];
  projects: CoreProject[];
  issues: Issues;
  pendingStartProjectIds: CoreId[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostWorkspaceEntered".
 */
export interface HostWorkspaceEntered {
  contractVersion: 1;
  workspace: HostWorkspaceInfo;
  state: ProjectProjectState | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectProjectState".
 */
export interface ProjectProjectState {
  formatVersion: 2;
  project: CoreProject;
  changeCursor: number;
  nodes: CoreNode[];
  groups: ProjectGroup[];
  assets: ProjectAsset[];
  resultVersions: ProjectResultVersion[];
  generationSpecs: CoreGenerationSpec[];
  references: CoreReference[];
  editorDocuments: ProjectEditorDocument[];
  documentVersions: ProjectDocumentVersion[];
  inputSnapshots: ProjectInputSnapshot[];
  jobs: ProjectJob[];
  adoptionRecords: ProjectAdoptionRecord[];
  assetDeletions: ProjectAssetDeletion[];
  historyStates: CanvasHistoryState[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectGroup".
 */
export interface ProjectGroup {
  id: string;
  projectId: string;
  schemaVersion: 1;
  revision: number;
  createdAt: string;
  updatedAt: string;
  title: string;
  parentGroupId: string | null;
  position: CorePosition;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostViewport".
 */
export interface HostViewport {
  x: number;
  y: number;
  zoom: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostProjectViewInput".
 */
export interface HostProjectViewInput {
  contractVersion: 1;
  viewport: HostViewport;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostProjectView".
 */
export interface HostProjectView {
  contractVersion: 1;
  projectId: CoreId;
  viewport: HostViewport | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostProjectViewRecord".
 */
export interface HostProjectViewRecord {
  version: 1;
  projectId: CoreId;
  viewport: HostViewport;
}
/**
 * Authenticated challenge response for liveness, independent of job/project locks; does not report business progress.
 *
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostHostLiveness".
 */
export interface HostHostLiveness {
  contractVersion: 1;
  instanceId: CoreId;
  dataKey: string;
  state: 'starting' | 'ready' | 'recovering' | 'stopping' | 'stopped' | 'failed';
  challenge: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostWorkspaceStartCompleteInput".
 */
export interface HostWorkspaceStartCompleteInput {
  contractVersion: 1;
  projectId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "HostWorkspaceActivityInput".
 */
export interface HostWorkspaceActivityInput {
  contractVersion: 1;
  clientId: CoreId;
  projectId: CoreId | null;
  busy: boolean;
  sequence: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsListResponse".
 */
export interface JobsListResponse {
  contractVersion: 1;
  projectId: CoreId;
  items: JobsObservation[];
  nextCursor: JobsPageCursor | null;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsWaitResponse".
 */
export interface JobsWaitResponse {
  contractVersion: 1;
  projectId: CoreId;
  task: JobsObservation;
  timedOut: boolean;
  changeCursor: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsOutputManifest".
 */
export interface JobsOutputManifest {
  schemaVersion: 1;
  id: CoreId;
  projectId: CoreId;
  jobId: CoreId;
  inputSnapshotId: CoreId;
  executionId: CoreId;
  outputIndex: CoreCounter;
  kind: 'text' | 'image' | 'video' | 'audio' | 'motion';
  fingerprint: string;
  sizeBytes: CoreCounter;
  stagingToken: CoreId;
  createdAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "JobsPublicationManifest".
 */
export interface JobsPublicationManifest {
  schemaVersion: 1;
  projectId: CoreId;
  jobId: CoreId;
  inputSnapshotId: CoreId;
  executionOutcome: 'completed' | 'failed' | 'cancelled' | 'interrupted';
  entries: {
    output: JobsOutputManifest;
    asset: ProjectAsset;
    resultVersionId: CoreId;
  }[];
  /**
   * @minItems 1
   */
  checks: [JobsOutputCheck, ...JobsOutputCheck[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsProvider".
 */
export interface ModelsProvider {
  id: string;
  name: string;
  defaultUrl: string;
  /**
   * @minItems 1
   */
  kinds: [ModelsKind, ...ModelsKind[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsModel".
 */
export interface ModelsModel {
  id: string;
  connectionId: string;
  providerId: string;
  url: string;
  modelName: string;
  hasKey: boolean;
  revision: number;
  verification: 'untested' | 'passed' | 'failed';
  testedAt: string | null;
  usageCount: number;
  capabilities: {
    chat: 'verified' | 'unknown';
    streaming: 'verified' | 'unknown';
    toolCalls: 'verified' | 'unknown';
    mediaInputs: {
      image: ModelsMediaInputCapability;
      video: ModelsMediaInputCapability;
      audio: ModelsMediaInputCapability;
    };
  };
  kind: ModelsKind;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsMediaInputCapability".
 */
export interface ModelsMediaInputCapability {
  model: 'verified' | 'unknown' | 'unsupported';
  adapter: boolean;
  status: 'verified' | 'unknown' | 'unsupported';
  scope: 'visual' | 'none';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsCatalog".
 */
export interface ModelsCatalog {
  contractVersion: 1;
  revision: number;
  providers: ModelsProvider[];
  models: ModelsModel[];
  defaultModelIds: ModelsDefaultModelIds;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsDefaultModelIds".
 */
export interface ModelsDefaultModelIds {
  text: string | null;
  image: string | null;
  video: string | null;
  audio: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsConnectionInput".
 */
export interface ModelsConnectionInput {
  id: string | null;
  providerId: string;
  modelName: string;
  keyAction: 'keep' | 'replace' | 'clear';
  apiKey?: string;
  kind: ModelsKind;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsSave".
 */
export interface ModelsSave {
  contractVersion: 1;
  action: 'save';
  operationId: string;
  expectedRevision: number;
  config: ModelsConnectionInput;
  testToken: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsDelete".
 */
export interface ModelsDelete {
  contractVersion: 1;
  action: 'delete';
  operationId: string;
  expectedRevision: number;
  id: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsDefault".
 */
export interface ModelsDefault {
  contractVersion: 1;
  action: 'default';
  operationId: string;
  expectedRevision: number;
  id: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsDiscover".
 */
export interface ModelsDiscover {
  contractVersion: 1;
  action: 'discover';
  config: ModelsConnectionInput;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsTest".
 */
export interface ModelsTest {
  contractVersion: 1;
  action: 'test';
  config: ModelsConnectionInput;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsOperation".
 */
export interface ModelsOperation {
  contractVersion: 1;
  action: 'operation';
  operationId: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsVoices".
 */
export interface ModelsVoices {
  contractVersion: 1;
  action: 'voices';
  id: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsMutationResponse".
 */
export interface ModelsMutationResponse {
  contractVersion: 1;
  action: 'save' | 'delete' | 'default';
  operationId: string;
  catalog: ModelsCatalog;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsDiscoveryResponse".
 */
export interface ModelsDiscoveryResponse {
  contractVersion: 1;
  action: 'discover';
  /**
   * @maxItems 2000
   */
  models: {
    id: string;
    name: string;
  }[];
  kind: ModelsKind;
  source: 'remote' | 'builtin';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsTestResponse".
 */
export interface ModelsTestResponse {
  contractVersion: 1;
  action: 'test';
  token: string;
  state: 'passed' | 'failed';
  testedAt: string;
  message: string;
  kind: 'text';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsOperationResponse".
 */
export interface ModelsOperationResponse {
  contractVersion: 1;
  action: 'operation';
  operationId: string;
  receipt: ModelsMutationResponse | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsMessage".
 */
export interface ModelsMessage {
  role: 'user' | 'assistant';
  content: string;
  modelId: string;
  reasoning_content?: string;
  raw?: {
    [k: string]: unknown;
  };
  complete: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsSession".
 */
export interface ModelsSession {
  id: string;
  projectId: string;
  modelId: string | null;
  messages: ModelsMessage[];
  state: 'idle' | 'running' | 'completed' | 'cancelled' | 'failed' | 'interrupted';
  requestId: string | null;
  error: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsChatState".
 */
export interface ModelsChatState {
  contractVersion: 1;
  session: ModelsSession | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsChatRequest".
 */
export interface ModelsChatRequest {
  contractVersion: 1;
  projectId: string;
  sessionId: string | null;
  modelId: string;
  requestId: string;
  text: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsCancelRequest".
 */
export interface ModelsCancelRequest {
  contractVersion: 1;
  projectId: string;
  requestId: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsCancelResponse".
 */
export interface ModelsCancelResponse {
  contractVersion: 1;
  cancelled: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsImageParameters".
 */
export interface ModelsImageParameters {
  mode: NoName;
  aspect_ratio: NoName1;
  area: NoName2;
  size: 'auto';
  n: 1;
  output_format: 'jpeg';
  output_compression: 95;
  aigc_watermark: false;
  response_format: 'url';
  stream: false;
  prompt_enhanced: true;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsVideoParameters".
 */
export interface ModelsVideoParameters {
  mode: 'frames' | 'reference';
  ratio: 'adaptive' | '21:9' | '16:9' | '4:3' | '1:1' | '3:4' | '9:16';
  resolution: '480P' | '768P' | '2K';
  duration: number;
  aigc_watermark: false;
  response_format: 'task';
  prompt_expansion_mode: 'balanced';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsAudioParameters".
 */
export interface ModelsAudioParameters {
  voice_id: NoName3 | NoName4 | NoName5 | NoName6 | NoName7 | NoName8;
  speed: 1;
  vol: 1;
  pitch: 0;
  sample_rate: 32000;
  bitrate: 128000;
  format: 'mp3';
  channel: 1;
  stream: false;
  output_format: 'url';
  subtitle_enable: false;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ModelsRevisionResponse".
 */
export interface ModelsRevisionResponse {
  contractVersion: 1;
  revision: CoreCounter;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionGetResponse".
 */
export interface MotionGetResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  bundle: MotionBundle | null;
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  /**
   * @maxItems 256
   */
  operations: CanvasEditorOperation[];
  canRender: boolean;
  reason: string | null;
  program?: MotionCompiledProgram | null;
  /**
   * @minItems 3
   * @maxItems 3
   */
  tools?: [MotionToolAvailability, MotionToolAvailability, MotionToolAvailability];
  working?: {
    baseResultVersionId: CoreId | null;
    baseSelectionRevision: number;
    revision: number;
    dirty: boolean;
    conflict: boolean;
    undoCount: number;
    redoCount: number;
  } | null;
  diagnostic?: {
    code: string;
    message: string;
  } | null;
  content?: MotionContentProjection;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionCompiledProgram".
 */
export interface MotionCompiledProgram {
  rendererVersion: 'motion-2d-v1';
  sourceFingerprint: CoreFingerprint;
  scene: Scene;
  resources: Resources;
  /**
   * @minItems 1
   * @maxItems 512
   */
  calls: [MotionCompiledCall, ...MotionCompiledCall[]];
  fontFingerprint?: CoreFingerprint;
  spatialPolicy?: MotionSpatialPolicy;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionToolAvailability".
 */
export interface MotionToolAvailability {
  key: 'extractFrame' | 'exportVideo' | 'download';
  available: boolean;
  reason: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionContentProjection".
 */
export interface MotionContentProjection {
  /**
   * @minItems 1
   * @maxItems 512
   */
  calls: [MotionSourceCall, ...MotionSourceCall[]];
  /**
   * @maxItems 8192
   */
  items: Items1[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionPlanResponse".
 */
export interface MotionPlanResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  bundle: MotionBundle | null;
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  /**
   * @maxItems 256
   */
  operations: CanvasEditorOperation[];
  canRender: boolean;
  reason: string | null;
  program?: MotionCompiledProgram | null;
  /**
   * @minItems 3
   * @maxItems 3
   */
  tools?: [MotionToolAvailability, MotionToolAvailability, MotionToolAvailability];
  working?: {
    baseResultVersionId: CoreId | null;
    baseSelectionRevision: number;
    revision: number;
    dirty: boolean;
    conflict: boolean;
    undoCount: number;
    redoCount: number;
  } | null;
  diagnostic?: {
    code: string;
    message: string;
  } | null;
  plan?: MotionFrozenPlan | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionFrozenPlan".
 */
export interface MotionFrozenPlan {
  sourceResultVersionId: CoreId;
  sourceAsset: CoreAssetRef;
  rendererVersion: 'motion-2d-v1';
  output: MotionOutputSettings;
  background: string;
  frameCount: number;
  inputFingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionParameters".
 */
export interface MotionParameters {
  ratio: '16:9' | '9:16' | '1:1';
  duration: number;
  resolution?: '720p' | '1080p' | '2K';
  visualStyle?: 'none' | 'pixel' | 'storybook' | 'editorial' | 'commercial' | 'particles' | 'glitch' | 'explainer';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAssetResponse".
 */
export interface MotionAssetResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  assetId: CoreId;
  fingerprint: CoreFingerprint;
  program: MotionCompiledProgram;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionSequence".
 */
export interface MotionSequence {
  property:
    | 'offsetX'
    | 'offsetY'
    | 'zoom'
    | 'angle'
    | 'opacity'
    | 'progress'
    | 'scaleX'
    | 'scaleY'
    | 'width'
    | 'height'
    | 'radius'
    | 'reveal'
    | 'blur'
    | 'textProgress'
    | 'counter'
    | 'dashOffset'
    | 'pathProgress'
    | 'color'
    | 'sampleProgress'
    | 'noiseProgress';
  from: number | string;
  to: number | string;
  start: number;
  end: number;
  ease: 'linear' | 'power2.out' | 'power2.inOut' | 'sine.inOut' | 'power3.out' | 'sine.out' | 'expo.out';
  /**
   * @minItems 1
   * @maxItems 32
   */
  targets?: [string, ...string[]];
  stagger?: number;
  repeat?: number;
  delay?: number;
  yoyo?: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionReviewResponse".
 */
export interface MotionReviewResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  resultVersionId: CoreId | null;
  review: MotionReview | null;
  evidenceSourceJobId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorGeometry".
 */
export interface MotionAuthorGeometry {
  type?: 'plane' | 'box' | 'sphere' | 'cylinder' | 'cone' | 'torus' | 'knot' | 'orbit';
  /**
   * @minItems 2
   * @maxItems 3
   */
  size: [number, number] | [number, number, number];
  segments?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorMaterial".
 */
export interface MotionAuthorMaterial {
  type?: 'basic' | 'standard';
  color: string;
  opacity?: number;
  roughness?: number;
  metalness?: number;
  emissive?: string;
  texture?: string | MotionSpatialSurface | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorSpatialPose".
 */
export interface MotionAuthorSpatialPose {
  /**
   * @minItems 3
   * @maxItems 3
   */
  position?: [number, number, number];
  /**
   * @minItems 3
   * @maxItems 3
   */
  rotation?: [number, number, number];
  scale?: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorLayer".
 */
export interface MotionAuthorLayer {
  id: string;
  label?: string;
  parentId?: string | null;
  width?: number;
  height?: number;
  pose?: {
    x?: number;
    y?: number;
    scale?: number;
    rotation?: number;
  };
  anchors?: {
    /**
     * @minItems 2
     * @maxItems 2
     */
    [k: string]: [number, number];
  };
  startFrame?: number;
  durationFrames?: number;
  sourceInFrame?: number;
  sourceDurationFrames?: number;
  /**
   * @maxItems 511
   */
  content?: MotionAuthorCall[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorDocument".
 */
export interface MotionAuthorDocument {
  format: 'motion.author.v1';
  background: string;
  seed?: number;
  resources?: {
    [k: string]: CoreId;
  };
  /**
   * @minItems 1
   * @maxItems 128
   */
  layers: [MotionAuthorLayer, ...MotionAuthorLayer[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionAuthorPatch".
 */
export interface MotionAuthorPatch {
  format: 'motion.author.patch.v1';
  baseFingerprint: CoreFingerprint;
  /**
   * @minItems 1
   * @maxItems 64
   */
  changes: [
    {
      path: string;
      value: unknown;
    },
    ...{
      path: string;
      value: unknown;
    }[]
  ];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionRepairPlanResponse".
 */
export interface MotionRepairPlanResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  sourceJobId: CoreId;
  canRepair: boolean;
  reason: string | null;
  inputFingerprint: CoreFingerprint | null;
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  /**
   * @maxItems 32
   */
  diagnostics: MotionGenerationDiagnostic[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectPlanResponse".
 */
export interface MotionInspectPlanResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  nodeId: CoreId;
  canInspect: boolean;
  reason: string | null;
  inputFingerprint: CoreFingerprint | null;
  /**
   * @maxItems 256
   */
  expectedVersions: CoreObjectVersion[];
  /**
   * @minItems 0
   * @maxItems 7
   */
  frames:
    | []
    | [number]
    | [number, number]
    | [number, number, number]
    | [number, number, number, number]
    | [number, number, number, number, number]
    | [number, number, number, number, number, number]
    | [number, number, number, number, number, number, number];
  cachedJobId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionInspectionResponse".
 */
export interface MotionInspectionResponse {
  contractVersion: 1;
  projectId: CoreId;
  changeCursor: CoreCounter;
  jobId: CoreId;
  nodeId: CoreId;
  status: 'queued' | 'running' | 'interrupted' | 'succeeded' | 'failed' | 'cancelled' | 'expired';
  evidence: MotionInspectionEvidence | null;
  contact: string | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryListRequest".
 */
export interface MotionLibraryListRequest {
  contractVersion: 1;
  search: string;
  source: 'all' | 'builtin' | 'user';
  after: MotionLibraryCursor | null;
  limit: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryGetRequest".
 */
export interface MotionLibraryGetRequest {
  contractVersion: 1;
  libraryId: CoreId;
  version: number | null;
  projectId?: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryGetResponse".
 */
export interface MotionLibraryGetResponse {
  contractVersion: 1;
  item: MotionLibraryItem;
  bundle: MotionBundle;
  program: MotionCompiledProgram;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibrarySaveRequest".
 */
export interface MotionLibrarySaveRequest {
  contractVersion: 1;
  operationId: CoreId;
  projectId: CoreId;
  nodeId: CoreId;
  resultVersionId: CoreId;
  selectionRevision: number;
  name: string;
  description: string;
  libraryId: CoreId | null;
  expectedVersion: number | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryDeleteRequest".
 */
export interface MotionLibraryDeleteRequest {
  contractVersion: 1;
  operationId: CoreId;
  libraryId: CoreId;
  expectedVersion: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryAddManifest".
 */
export interface MotionLibraryAddManifest {
  schemaVersion: 1;
  request: MotionLibraryAddCommand;
  requestFingerprint: CoreFingerprint;
  nodeId: CoreId;
  item: MotionLibraryItem;
  bundle: MotionBundle;
  /**
   * @minItems 1
   * @maxItems 65
   */
  assets: [ProjectAsset, ...ProjectAsset[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibrarySavePreviewRequest".
 */
export interface MotionLibrarySavePreviewRequest {
  contractVersion: 1;
  name: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibrarySavePreviewResponse".
 */
export interface MotionLibrarySavePreviewResponse {
  contractVersion: 1;
  match: MotionLibraryItem | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "MotionLibraryReferenceManifest".
 */
export interface MotionLibraryReferenceManifest {
  schemaVersion: 1;
  request: CommandsGenerationSaveCommand;
  requestFingerprint: CoreFingerprint;
  /**
   * @minItems 1
   * @maxItems 4096
   */
  assets: [ProjectAsset, ...ProjectAsset[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectLegacyProjectState".
 */
export interface ProjectLegacyProjectState {
  formatVersion: 1;
  project: CoreProject;
  changeCursor: number;
  nodes: CoreLegacyNode[];
  groups: ProjectGroup[];
  assets: ProjectAsset[];
  resultVersions: ProjectResultVersion[];
  generationSpecs: CoreGenerationSpec[];
  references: CoreLegacyReference[];
  editorDocuments: ProjectEditorDocument[];
  documentVersions: ProjectDocumentVersion[];
  inputSnapshots: ProjectInputSnapshot[];
  jobs: ProjectJob[];
  adoptionRecords: ProjectAdoptionRecord[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveFile".
 */
export interface ProjectArchiveFile {
  path: string;
  sizeBytes: number;
  sha256: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveManifest".
 */
export interface ProjectArchiveManifest {
  format: 'opendirector-project';
  archiveVersion: 1;
  createdAt: string;
  producer: {
    application: 'OpenDirector';
    version: string;
  };
  requiredCapabilities: (
    'project-v1' | 'motion-v1' | 'timeline-v2' | 'library-dependencies-v1' | 'assistant-transcript-v1'
  )[];
  projectName: string;
  files: ProjectArchiveFile[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveIdentity".
 */
export interface ProjectArchiveIdentity {
  id: string;
  collection: string;
  lastRevision: number | null;
  deleted: boolean;
  highestCounters: {
    [k: string]: number;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveDocument".
 */
export interface ProjectArchiveDocument {
  state: ProjectProjectState;
  identities: ProjectArchiveIdentity[];
  history: {
    [k: string]: unknown;
  }[];
  operationHistory: {
    [k: string]: unknown;
  }[];
  context: {
    [k: string]: unknown;
  };
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveExportRequest".
 */
export interface ProjectArchiveExportRequest {
  contractVersion: 1;
  projectId: string;
  operationId: string;
  includeAssistant: boolean;
  filename?: ProjectArchiveFilename;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveImportRequest".
 */
export interface ProjectArchiveImportRequest {
  contractVersion: 1;
  operationId: string;
  uploadId: string;
  name: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveTaskRequest".
 */
export interface ProjectArchiveTaskRequest {
  contractVersion: 1;
  operationId: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveTask".
 */
export interface ProjectArchiveTask {
  contractVersion: 1;
  operationId: string;
  kind: 'export' | 'import';
  status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  phase: string;
  progress: number;
  error: string | null;
  errorCode: string | null;
  projectId: string | null;
  filename: ProjectArchiveFilename | null;
  sizeBytes: number | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchivePreview".
 */
export interface ProjectArchivePreview {
  contractVersion: 1;
  uploadId: string;
  name: string;
  sourceProjectId: string;
  assetCount: number;
  nodeCount: number;
  totalBytes: number;
  includesAssistant: boolean;
  warnings: string[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchivePending".
 */
export interface ProjectArchivePending {
  task: ProjectArchiveTask;
  request: ProjectArchiveExportRequest | ProjectArchiveImportRequest;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveTaskList".
 */
export interface ProjectArchiveTaskList {
  contractVersion: 1;
  items: ProjectArchivePending[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectArchiveTranscript".
 */
export interface ProjectArchiveTranscript {
  sessions: {
    title: string;
    messages: {
      role: 'user' | 'assistant';
      text: string;
      createdAt: string;
    }[];
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectOperationsCreateProjectInput".
 */
export interface ProjectOperationsCreateProjectInput {
  name: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectOperationsProjectIdentityInput".
 */
export interface ProjectOperationsProjectIdentityInput {
  projectId: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectOperationsRenameProjectInput".
 */
export interface ProjectOperationsRenameProjectInput {
  projectId: string;
  name: string;
  expectedRevision: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "ProjectOperationsProjectList".
 */
export interface ProjectOperationsProjectList {
  projects: CoreProject[];
  issues: Issues;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEntry".
 */
export interface RecycleEntry {
  trashId: CoreId;
  project: CoreProject;
  deletedAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEntryRecord".
 */
export interface RecycleEntryRecord {
  trashId: CoreId;
  project: CoreProject;
  deletedAt: CoreTimestamp;
  status: 'prepared' | 'trashed' | 'restored' | 'cancelled' | 'purging';
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleList".
 */
export interface RecycleList {
  contractVersion: 1;
  items: RecycleEntry[];
  issues: {
    trashId: CoreId | null;
    code: string;
    message: string;
  }[];
  emptyBatches: RecycleEmptyBatch[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEmptyBatch".
 */
export interface RecycleEmptyBatch {
  contractVersion: 1;
  operationId: CoreId;
  createdAt: CoreTimestamp;
  updatedAt: CoreTimestamp;
  status: 'running' | 'partial' | 'completed';
  /**
   * @minItems 1
   */
  items: [RecycleEmptyItem, ...RecycleEmptyItem[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEmptyItem".
 */
export interface RecycleEmptyItem {
  trashId: CoreId;
  projectId: CoreId;
  name: string;
  status: 'queued' | 'clearing' | 'deleted' | 'failed' | 'skipped';
  error: {
    code: string;
    message: string;
  } | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleDeleteCheck".
 */
export interface RecycleDeleteCheck {
  contractVersion: 1;
  projectId: CoreId;
  project: CoreProject;
  allowed: boolean;
  reasons: {
    code: string;
    message: string;
  }[];
  pendingOperationIds: CoreId[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleAcknowledge".
 */
export interface RecycleAcknowledge {
  contractVersion: 1;
  projectId: CoreId;
  operationId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleAcknowledged".
 */
export interface RecycleAcknowledged {
  contractVersion: 1;
  acknowledged: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleOperationRecord".
 */
export interface RecycleOperationRecord {
  schemaVersion: 1;
  request: CommandsCommand;
  requestFingerprint: CoreFingerprint;
  entryId: CoreId;
  origin: 'ui' | 'agent' | 'cli' | 'system' | 'http';
  stage: 'prepared' | 'done';
  receipt: CommandsReceipt | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEmptyTarget".
 */
export interface RecycleEmptyTarget {
  trashId: CoreId;
  projectId: CoreId;
  revision: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEmptyRequest".
 */
export interface RecycleEmptyRequest {
  contractVersion: 1;
  operationId: CoreId;
  /**
   * @minItems 1
   */
  items: [RecycleEmptyTarget, ...RecycleEmptyTarget[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEmptyRetryRequest".
 */
export interface RecycleEmptyRetryRequest {
  contractVersion: 1;
  operationId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RecycleEmptyRecord".
 */
export interface RecycleEmptyRecord {
  request: RecycleEmptyRequest;
  requestFingerprint: CoreFingerprint;
  batch: RecycleEmptyBatch;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeCapabilityCatalog".
 */
export interface RuntimeCapabilityCatalog {
  contractVersion: 1;
  nodeTypes: RuntimeNodeTypeInfo[];
  capabilities: RuntimeCapabilityInfo[];
  projectFormats?: 2[];
  documentEditors?: RuntimeDocumentEditor[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeHealthResponse".
 */
export interface RuntimeHealthResponse {
  contractVersion: 1;
  application: 'OpenDirector';
  version: string;
  status: 'starting' | 'ready' | 'recovering' | 'stopping' | 'stopped' | 'failed';
  platform: string;
  /**
   * @minItems 1
   */
  browserSupport: ['chrome' | 'chromium' | 'arkweb', ...('chrome' | 'chromium' | 'arkweb')[]];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "RuntimeErrorResponse".
 */
export interface RuntimeErrorResponse {
  contractVersion: 1;
  code: string;
  message: string;
  capability: string | null;
  path: string;
  recovery?: 'query_operation';
  projectId?: CoreId | null;
  operationId?: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsCursor".
 */
export interface SkillsCursor {
  offset: number;
  fingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsListRequest".
 */
export interface SkillsListRequest {
  contractVersion: 1;
  search: string;
  source: 'all' | 'builtin' | 'user';
  after: SkillsCursor | null;
  limit: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsListResponse".
 */
export interface SkillsListResponse {
  contractVersion: 1;
  /**
   * @maxItems 100
   */
  items: SkillsMetadata[];
  total: number;
  nextCursor: SkillsCursor | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsGetRequest".
 */
export interface SkillsGetRequest {
  contractVersion: 1;
  skillId: CoreId;
  version: number | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsRegisterRequest".
 */
export interface SkillsRegisterRequest {
  contractVersion: 1;
  operationId: CoreId;
  action: 'register';
  skillId: CoreId | null;
  expectedVersion: number | null;
  document: SkillsDocument;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsImportRequest".
 */
export interface SkillsImportRequest {
  contractVersion: 1;
  operationId: CoreId;
  action: 'import';
  skillId: CoreId | null;
  expectedVersion: number | null;
  filename: string;
  contentBase64: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsCopyRequest".
 */
export interface SkillsCopyRequest {
  contractVersion: 1;
  operationId: CoreId;
  action: 'copy';
  skillId: CoreId;
  version: number | null;
  name: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsDeleteRequest".
 */
export interface SkillsDeleteRequest {
  contractVersion: 1;
  operationId: CoreId;
  action: 'delete';
  skillId: CoreId;
  expectedVersion: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsActionResponse".
 */
export interface SkillsActionResponse {
  contractVersion: 1;
  operationId: CoreId;
  action: 'register' | 'import' | 'copy' | 'delete';
  skill: SkillsMetadata;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsImportPreviewRequest".
 */
export interface SkillsImportPreviewRequest {
  contractVersion: 1;
  filename: string;
  contentBase64: string;
  targetSkillId: CoreId | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsImportPreviewResponse".
 */
export interface SkillsImportPreviewResponse {
  contractVersion: 1;
  documentFingerprint: CoreFingerprint;
  name: string;
  description: string;
  match: SkillsMetadata | null;
  target: SkillsMetadata | null;
  targetMatchesName: boolean;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsExportRequest".
 */
export interface SkillsExportRequest {
  contractVersion: 1;
  skillId: CoreId;
  version: number | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SkillsExportResponse".
 */
export interface SkillsExportResponse {
  contractVersion: 1;
  skill: SkillsMetadata;
  filename: string;
  contentBase64: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "StorageCollectionDefinition".
 */
export interface StorageCollectionDefinition {
  collection: string;
  recordType: string;
  schemaRef: string;
  storageVersion: number;
  mutable: boolean;
  immutableFields: string[];
  monotonicFields: string[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncSnapshotQuery".
 */
export interface SyncSnapshotQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'project.snapshot';
  payload: {};
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncSnapshotResponse".
 */
export interface SyncSnapshotResponse {
  contractVersion: 1;
  projectId: CoreId;
  state: ProjectProjectState;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncChangesQuery".
 */
export interface SyncChangesQuery {
  contractVersion: 1;
  projectId: CoreId;
  query: 'project.changes';
  payload: {
    after: CoreCounter;
    limit: number;
  };
}
export interface SyncChangeBatch {
  contractVersion: 1;
  projectId: CoreId;
  after: CoreCounter;
  cursor: CoreCounter;
  headCursor: CoreCounter;
  floorCursor: CoreCounter;
  status: 'ok' | 'resync_required';
  reason: null | 'history_truncated' | 'cursor_ahead' | 'history_gap';
  /**
   * @maxItems 256
   */
  changes: CommandsChangeSet[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncLegacyTextDraft".
 */
export interface SyncLegacyTextDraft {
  projectId: CoreId;
  clientId: CoreId;
  nodeId: CoreId;
  baseResultVersionId: CoreId | null;
  text: string;
  updatedAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncTextDraftV2".
 */
export interface SyncTextDraftV2 {
  projectId: CoreId;
  clientId: CoreId;
  nodeId: CoreId;
  text: string;
  format: 'plain' | 'markdown';
  baseResultVersionId: CoreId | null;
  baseSelectionRevision: CoreCounter;
  importSource: SyncImportSource | null;
  updatedAt: CoreTimestamp;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncImportSource".
 */
export interface SyncImportSource {
  importToken: CoreId;
  fileName: string;
  fileFingerprint: CoreFingerprint;
  decodedTextFingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncTextImportSource".
 */
export interface SyncTextImportSource {
  importToken: CoreId;
  fileName: string;
  fileFingerprint: CoreFingerprint;
  decodedTextFingerprint: CoreFingerprint;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "SyncDeltaResponse".
 */
export interface SyncDeltaResponse {
  contractVersion: 1;
  projectId: CoreId;
  after: CoreCounter;
  cursor: CoreCounter;
  status: 'ok' | 'resync_required';
  patch: null | ProjectProjectState;
  removed: {
    collection: string;
    id: CoreId;
  }[];
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebLimits".
 */
export interface WebLimits {
  searches: number;
  reads: number;
  responseBytes: number;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebFailure".
 */
export interface WebFailure {
  code: string;
  message: string;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebSearchData".
 */
export interface WebSearchData {
  requestId: CoreId;
  snapshotId: CoreId;
  query: string;
  providerId: string;
  fetchedAt: CoreTimestamp;
  /**
   * @maxItems 10
   */
  sources:
    | []
    | [WebSearchSource]
    | [WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource]
    | [WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource, WebSearchSource]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ]
    | [
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource,
        WebSearchSource
      ];
  resultCount: number;
  nextCursor: string | null;
  usage: WebUsage;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebReadData".
 */
export interface WebReadData {
  requestId: CoreId;
  snapshotId: CoreId;
  source: WebPageSource;
  part: 'text' | 'links';
  text: string;
  offset: CoreCounter;
  totalCharacters: CoreCounter;
  /**
   * @maxItems 10
   */
  links:
    | []
    | [WebLink]
    | [WebLink, WebLink]
    | [WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink]
    | [WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink, WebLink];
  linkCount: number;
  nextCursor: string | null;
  nextLinksCursor: string | null;
  usage: WebUsage;
}
export interface WebRequest1 {
  contractVersion: 1;
  projectId: CoreId;
  scopeId: CoreId;
  requestId: CoreId;
  operation: 'web.search' | 'web.read';
  arguments: {
    [k: string]: unknown;
  };
}
export interface WebRequestResponse1 {
  contractVersion: 1;
  projectId: CoreId;
  scopeId: CoreId;
  requestId: CoreId;
  status: 'dispatched' | 'succeeded' | 'failed';
  data: (WebSearchData | WebReadData) | null;
  error: WebFailure | null;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebLookupRequest".
 */
export interface WebLookupRequest {
  contractVersion: 1;
  projectId: CoreId;
  requestId: CoreId;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebStatus".
 */
export interface WebStatus {
  providerId: 'bing';
  searchEnabled: true;
  readEnabled: true;
  limits: WebLimits;
}
/**
 * This interface was referenced by `UrnOpendirectorContractsV1Bundle`'s JSON-Schema
 * via the `definition` "WebStatusResponse".
 */
export interface WebStatusResponse {
  contractVersion: 1;
  status: WebStatus;
}
