import type { ChatTool } from "../../backend/chat.ts";
import type { Translate } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import type { CommandRow } from "./commandRows.ts";

type ActionOf<Key> = Key extends `assistant.action.${infer Action}` ? Action : never;
type BusinessAction = ActionOf<MessageKey>;
type Values = Record<string, unknown>;

export interface BusinessTitle {
  action: string;
  object: string;
}

const COMMAND_ACTIONS: Record<string, BusinessAction> = {
  "project show": "project.view",
  "skill list": "skill.list",
  "skill show": "skill.read",
  "skill read": "skill.read",
  "skill exec": "script.run",
  "model list": "model.view",
  "model show": "model.view",
  "model availability": "model.view",
  "model local": "model.manage",
  "voice list": "voice.view",
  "voice create": "voice.create",
  "voice delete": "voice.delete",
  "asset read": "asset.read",
  "asset download": "asset.fetch",
  "asset import": "asset.import",
  "asset import-url": "asset.import",
  "asset linked": "asset.linked",
  "observation record": "asset.note",
  "canvas text create": "text.create",
  "canvas text show": "text.read",
  "canvas text update": "text.edit",
  "canvas text resize": "node.resize",
  "canvas add-material": "node.place",
  "canvas optimize-prompt": "prompt.improve",
  "canvas storyboard-preview": "board.preview",
  "canvas storyboard-diff": "board.diff",
  "canvas storyboard-place": "board.place",
  "video create": "node.create.video",
  "job show": "gen.status",
  "job wait": "gen.wait",
  "receipt show": "receipt.view",
  "timeline export": "timeline.export",
  "timeline import": "timeline.import",
  "motion skills": "skill.list",
  "motion skill-read": "skill.read",
  "motion scene": "motion.view",
  "motion inspect": "motion.check",
  "motion render": "motion.export",
  "motion save-files": "motion.edit",
  "motion set-theme": "motion.edit",
  "motion upsert-clip": "motion.edit",
  "motion remove-clips": "motion.edit",
  "motion reorder-clip": "motion.edit",
  "motion patch-clips": "motion.edit",
  "motion patch-css": "motion.edit",
  "motion patch-script": "motion.edit",
  "audio transcribe": "audio.transcribe",
  "audio transcription-task": "process.status",
  "video compress": "video.compress",
  "video compression-task": "process.status",
  "video structure-reference": "video.process",
  "video structure-reference-task": "process.status",
  "video blockout": "video.process",
  "video blockout-task": "process.status",
  "workshop run": "workshop.use",
  "ask-user": "ask",
  "plan save": "plan.save",
  "plan complete-step": "step.record",
};

const TYPE_ACTIONS: Record<string, BusinessAction> = {
  "project.get": "project.view",
  "project.rename": "project.rename",
  "asset.search": "asset.search",
  "asset.usage": "asset.view",
  "asset.preview": "asset.view",
  "asset.writeText": "text.save",
  "asset.updateMetadata": "asset.rename",
  "asset.delete": "asset.delete",
  "artifact.publish": "asset.import",
  "canvas.status": "gen.status",
  "canvas.versions": "node.view",
  "canvas.move": "node.move",
  "canvas.hide": "node.remove",
  "canvas.materialize": "node.asset",
  "canvas.layoutRuns": "canvas.layout",
  "canvas.layoutPipelines": "canvas.layout",
  "canvas.applyVersion": "version.switch",
  "canvas.exportVersion": "version.export",
  "canvas.configure": "spec.edit",
  "canvas.attachEditor": "editor.link",
  "canvas.detachEditor": "editor.unlink",
  "generationSpec.create": "spec.create",
  "generationSpec.update": "spec.edit",
  "generationSpec.restore": "spec.restore",
  "generationSpec.setPrompt": "prompt.edit",
  "generationSpec.versions": "spec.view",
  "reference.add": "ref.add",
  "reference.update": "ref.edit",
  "reference.restore": "ref.restore",
  "reference.remove": "ref.remove",
  "result.select": "result.adopt",
  "result.reject": "result.reject",
  "generation.precheck": "gen.check",
  "generation.submit": "gen.submit",
  "job.get": "gen.status",
  "job.status": "gen.status",
  "job.cancel": "gen.cancel",
  "job.recover": "gen.recover",
  "receipt.get": "receipt.view",
  "timeline.create": "timeline.create",
  "video.trim": "video.trim",
  "group.saveRunPlan": "segment.save",
  "group.publishRun": "segment.publish",
  "group.configureAssembly": "assembly.set",
  "group.assemble": "video.assemble",
  "pipeline.plan": "pipeline.view",
  "pipeline.execution.get": "pipeline.view",
  "pipeline.executions.list": "pipeline.view",
  "pipeline.start": "pipeline.start",
  "pipeline.retry": "pipeline.retry",
  "pipeline.pause": "pipeline.pause",
  "pipeline.resume": "pipeline.resume",
  "pipeline.cancel": "pipeline.cancel",
  "pipeline.adopt": "pipeline.adopt",
  "history.undo": "history.undo",
  "history.redo": "history.redo",
};

const COUNTED: Record<string, MessageKey> = {
  items: "assistant.object.node",
  objectIds: "assistant.object.task",
  specIds: "assistant.object.item",
  assetIds: "assistant.object.asset",
  operations: "assistant.object.change",
  questions: "assistant.object.question",
  steps: "assistant.object.step",
};

const TASK_ACTIONS: Record<string, BusinessAction> = {
  cancel: "process.cancel",
  publish: "node.place",
};

const LOOKUPS = new Set<unknown>(["object.get", "receipt.get"]);
const MAX_NAME = 200;
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

const values = (value: unknown): Values =>
  value && typeof value === "object" && !Array.isArray(value) ? value as Values : {};
const find = (table: Record<string, BusinessAction>, key: string) =>
  Object.hasOwn(table, key) ? table[key] : undefined;

function answer(call: ChatTool): Values {
  try {
    return values(JSON.parse(call.result ?? ""));
  } catch {
    return {};
  }
}

function newNode(kind: unknown): BusinessAction {
  return kind === "image" || kind === "video" || kind === "audio" || kind === "group" ? `node.create.${kind}` : "node.create";
}

const listed = (list: unknown, id: unknown) =>
  Array.isArray(list) ? list.map(values).find((entry) => id && entry.id === id) : undefined;

function shown(call: ChatTool, item: Values): BusinessAction {
  if (listed(call.arguments?.expectedVersions, item.id)) return "node.restore";
  const change = call.status === "complete" ? listed(answer(call).changed, item.id) : undefined;
  if (Number(change?.revision) > 1) return "node.restore";
  const unsure = call.targetName !== undefined || call.arguments?.type === "creation.batch";
  if (!change && unsure) return "node.show";
  return item.kind === "text" ? "text.create" : newNode(item.kind);
}

function renamed({ itemId, title, ...rest }: Values, current: string | undefined): boolean {
  if (typeof title !== "string" || !title) return false;
  if (current === undefined) return Object.keys(rest).length === 0;
  return Array.from(title.replace(/\s+/g, " ").trim()).slice(0, MAX_NAME).join("") !== current;
}

function viewed(call: ChatTool): BusinessAction {
  const object = answer(call);
  if ("position" in object) return "node.view";
  if ("purpose" in object) return "spec.view";
  if ("fingerprint" in object) return "asset.view";
  if ("inputSnapshot" in object) return "gen.status";
  if (object.kind === "motion") return "motion.view";
  return object.kind === "timeline" ? "timeline.view" : "item.view";
}

function typeAction(type: string, payload: Values, call: ChatTool): BusinessAction | undefined {
  const item = values(payload.item);
  switch (type) {
    case "object.get":
      return viewed(call);
    case "canvas.show":
      return shown(call, item);
    case "canvas.createGeneration":
      return newNode(item.kind);
    case "canvas.update":
      if (renamed(payload, call.targetName)) return "node.rename";
      if (payload.width || payload.height) return "node.resize";
      return payload.position ? "node.move" : "node.adjust";
    case "editor.create":
    case "editor.save": {
      const document = values(payload.document).kind;
      if (document !== "motion" && document !== "timeline") return undefined;
      return `${document}.${type === "editor.save" ? "edit" : "create"}`;
    }
    case "creation.batch": {
      const operations = Array.isArray(payload.operations) ? payload.operations.map(values) : [];
      const actions = new Set(operations.map((operation) => typeAction(String(operation.type), values(operation.payload), call)));
      return (actions.size === 1 ? [...actions][0] : undefined) ?? "batch";
    }
    default:
      return find(TYPE_ACTIONS, type);
  }
}

function mainCall(calls: readonly ChatTool[]): ChatTool {
  const steps = calls.filter((call) => !LOOKUPS.has(call.arguments?.type));
  return steps.filter((call) => call.arguments?.type).at(-1) ?? steps.at(-1) ?? calls.at(-1)!;
}

function savedStep(command: string, call: ChatTool): BusinessAction | undefined {
  if (call.invocationId || command === "query" || command === "execute_command") return undefined;
  const { type, referenceIds } = call.arguments ?? {};
  if (type === "object.get") return viewed(call);
  if (type === "receipt.get") return "receipt.view";
  if (type === "asset.writeText" && command !== "asset write-text") return "text.save";
  const reads = !Object.keys(call.arguments ?? {}).length && /^(node|motion)\./.test(find(COMMAND_ACTIONS, command) ?? "");
  return reads || !type && referenceIds ? "project.view" : undefined;
}

function businessAction(command: string, call: ChatTool): BusinessAction | undefined {
  const { type, payload, create, action } = call.arguments ?? {};
  if (command === "motion save-files" && create) return "motion.create";
  const known = find(COMMAND_ACTIONS, command);
  if (known === "process.status") return find(TASK_ACTIONS, String(action)) ?? known;
  if (known) return known;
  const direct = command === "query" || command === "execute_command";
  if (typeof type === "string" && (direct || !LOOKUPS.has(type))) return typeAction(type, values(payload), call);
  return typeAction(command.replace(/-(\w)/g, (_, letter: string) => letter.toUpperCase()).replace(" ", "."), {}, call);
}

function givenName(action: BusinessAction, call: ChatTool): unknown {
  const input = call.arguments ?? {};
  const payload = values(input.payload);
  const step = input.type === "asset.writeText" && action !== "text.save";
  return values(payload.item).title || payload.title || (!step && payload.name) || input.title || input.name;
}

function objectName(action: BusinessAction, call: ChatTool, calls: readonly ChatTool[], t: Translate): string {
  if (action === "board.place") return "";
  const input = { ...call.arguments, ...values(call.arguments?.payload) };
  for (const [field, unit] of Object.entries(COUNTED)) {
    const list = input[field];
    if (Array.isArray(list) && list.length > 1) return t(unit, { count: list.length });
  }
  const current = (action === "text.read" || action === "text.edit" ? calls[0]! : call).targetName;
  const given = givenName(action, call);
  const name = action.endsWith(".rename") ? given || current : current ?? given;
  if (typeof name !== "string" || UUID.test(name.trim())) return "";
  return name.replace(/\s+/g, " ").trim();
}

export function businessTitle(row: CommandRow, t: Translate): BusinessTitle | null {
  const command = row.name.startsWith("opendirector ") ? row.name.slice("opendirector ".length) : row.name;
  if (command === row.name && command !== "query" && command !== "execute_command") return null;
  const calls = row.calls ?? [row];
  const call = mainCall(calls);
  const step = savedStep(command, call);
  if (step) return { action: t(`assistant.action.${step}`), object: "" };
  const action = businessAction(command, call);
  return action ? { action: t(`assistant.action.${action}`), object: objectName(action, call, calls, t) } : null;
}
