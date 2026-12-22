import { updates } from "./updates.ts";
import { api } from "./api.ts";
import { assistant } from "./assistant.ts";
import { assistantQuestion } from "./assistantQuestion.ts";
import { availability } from "./availability.ts";
import { canvas } from "./canvas.ts";
import { canvasNodes } from "./canvasNodes.ts";
import { canvasShell } from "./canvasShell.ts";
import { screenplay } from "./screenplay.ts";
import { canvasWorkspace } from "./canvasWorkspace.ts";
import { common } from "./common.ts";
import { editors } from "./editors.ts";
import { errors } from "./errors.ts";
import { firstRun } from "./firstRun.ts";
import { generation } from "./generation.ts";
import { library } from "./library.ts";
import { localModels } from "./localModels.ts";
import { models } from "./models.ts";
import { modelSetup } from "./modelSetup.ts";
import { motion } from "./motion.ts";
import { settings } from "./settings.ts";
import { timeline } from "./timeline.ts";
import { tools } from "./tools.ts";
import { trace } from "./trace.ts";
import { voiceLibrary } from "./voiceLibrary.ts";
import { workshop } from "./workshop.ts";
import { workspaceModes } from "./workspaceModes.ts";
import type { MessageEntry } from "../../types.ts";

type ZhCatalog = typeof import("../zh-CN/index.ts").zhCN;

export const arEG: Record<keyof ZhCatalog, MessageEntry> = {
  ...updates,
  ...api,
  ...assistant,
  ...assistantQuestion,
  ...availability,
  ...canvas,
  ...canvasNodes,
  ...canvasShell,
  ...screenplay,
  ...canvasWorkspace,
  ...common,
  ...editors,
  ...errors,
  ...firstRun,
  ...generation,
  ...library,
  ...localModels,
  ...models,
  ...modelSetup,
  ...motion,
  ...settings,
  ...timeline,
  ...tools,
  ...trace,
  ...voiceLibrary,
  ...workshop,
  ...workspaceModes,
};
