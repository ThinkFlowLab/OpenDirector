import type { GenerationSettings } from "../providers/model";

export const AUDIO_TASKS = [
  "text2audio",
  "dubbing",
  "separation",
] as const;
export type AudioTask = (typeof AUDIO_TASKS)[number];

export const DUBBING_LANGUAGES = [
  "zh",
  "en",
  "ja",
  "ko",
  "es",
  "fr",
  "de",
  "it",
  "pt",
  "ru",
  "ar",
  "th",
  "vi",
  "id",
  "ms",
  "tr",
  "hi",
] as const;
export type DubbingLanguage = (typeof DUBBING_LANGUAGES)[number];

export const SUBTITLE_MIME = "application/x-subrip";

export const SEED_AUDIO_VOICE_PRESETS = [
  "zh_female_vv_uranus_bigtts",
  "zh_female_xiaohe_uranus_bigtts",
  "zh_male_m191_uranus_bigtts",
  "zh_male_liufei_uranus_bigtts",
  "zh_female_shuangkuaisisi_uranus_bigtts",
  "zh_female_tianmeitaozi_uranus_bigtts",
] as const;

const known = new Set<string>(AUDIO_TASKS);
const languages = new Set<string>(DUBBING_LANGUAGES);

export function validDubbingLanguage(
  value: string | undefined,
): DubbingLanguage | undefined {
  return value && languages.has(value) ? (value as DubbingLanguage) : undefined;
}

export function defaultDubbingTargetLanguage(
  sourceLanguage?: string,
): DubbingLanguage {
  return sourceLanguage === "en" ? "zh" : "en";
}

export function retitleDubbingLanguage(
  title: string,
  previous: string,
  next: string,
): string {
  if (!title || !previous || !next || previous === next) return title;
  const body = title.trimEnd();
  if (body.endsWith(previous)) {
    return `${body.slice(0, -previous.length)}${next}${title.slice(body.length)}`;
  }
  const token = `· ${previous}`;
  return title.includes(token) ? title.replace(token, `· ${next}`) : title;
}

export function quotedSpeech(prompt: string | undefined): string | null {
  if (!prompt) return null;
  const lines = [...prompt.matchAll(/[“"]([^“”"\n]+)[”"]/g)]
    .map((match) => match[1].trim())
    .filter(Boolean);
  return lines.length ? lines.join("\n") : null;
}

export function validPublicVideoUrl(value: string | undefined): string | undefined {
  const url = value?.trim();
  if (!url || url.length > 2048 || /\s/.test(url)) return undefined;
  try {
    const parsed = new URL(url);
    if (
      (parsed.protocol !== "http:" && parsed.protocol !== "https:") ||
      !parsed.hostname ||
      parsed.username ||
      parsed.password
    )
      return undefined;
    return url;
  } catch {
    return undefined;
  }
}

export function declaredAudioTasks(declared?: readonly string[]): AudioTask[] {
  return (declared ?? []).filter((task): task is AudioTask => known.has(task));
}

export function chosenAudioTask(
  settings: Partial<GenerationSettings>,
  declared?: readonly string[],
): AudioTask {
  if (declared === undefined)
    return settings.audioTask === "dubbing" ||
      settings.audioTask === "separation"
      ? settings.audioTask
      : "text2audio";
  const available = declaredAudioTasks(declared);
  if (!available.length) return "text2audio";
  const chosen = settings.audioTask;
  if (
    chosen === "text2audio" ||
    chosen === "dubbing" ||
    chosen === "separation"
  )
    return available.includes(chosen) ? chosen : available[0];
  return available[0];
}

export interface AudioTaskParameters {
  taskType?: AudioTask;
  outputVideo?: boolean;
  targetLanguage?: DubbingLanguage;
  sourceLanguage?: DubbingLanguage;
  subtitleAssetId?: string;
  videoUrl?: string;
}

export function audioTaskParameters(
  settings: Partial<GenerationSettings>,
  declared?: readonly string[],
): AudioTaskParameters {
  const task = chosenAudioTask(settings, declared);
  const outputVideo =
    settings.outputVideo === true && task === "text2audio"
      ? { outputVideo: true }
      : {};
  const videoUrl =
    task === "separation" ? undefined : validPublicVideoUrl(settings.videoUrl);
  const linkedVideo = videoUrl ? { videoUrl } : {};
  if (task === "text2audio") return { ...outputVideo, ...linkedVideo };
  const sourceLanguage = validDubbingLanguage(settings.sourceLanguage);
  const dubbingFields =
    task === "dubbing"
      ? {
          targetLanguage:
            validDubbingLanguage(settings.targetLanguage) ??
            defaultDubbingTargetLanguage(sourceLanguage),
          ...(sourceLanguage ? { sourceLanguage } : {}),
        }
      : {};
  const subtitle =
    settings.subtitleAssetId && task === "dubbing"
      ? { subtitleAssetId: settings.subtitleAssetId }
      : {};
  return {
    taskType: task,
    ...outputVideo,
    ...linkedVideo,
    ...dubbingFields,
    ...subtitle,
  };
}

export function needsTargetLanguage(
  settings: Partial<GenerationSettings>,
  declared?: readonly string[],
): boolean {
  return chosenAudioTask(settings, declared) === "dubbing";
}

export function needsSubtitle(
  settings: Partial<GenerationSettings>,
  declared?: readonly string[],
): boolean {
  return chosenAudioTask(settings, declared) === "dubbing";
}

export interface SubtitleChoice {
  id: string;
  name: string;
  label: string;
  language?: DubbingLanguage;
  authored?: boolean;
  source?: boolean;
}

export function dubbingSubtitles(choices: readonly SubtitleChoice[]) {
  return choices.filter((choice) => !choice.source);
}

export function authoredSubtitle(source: string | undefined) {
  return ["upload", "manual", "agent_written", "imported"].includes(source ?? "");
}

export interface SubtitleMenuRow {
  value: string;
  language?: DubbingLanguage;
  choice?: SubtitleChoice;
}

export function subtitleMenuRows(
  choices: readonly SubtitleChoice[],
): SubtitleMenuRow[] {
  const visible = dubbingSubtitles(choices);
  const byLanguage = new Map<DubbingLanguage, SubtitleChoice>();
  for (const language of DUBBING_LANGUAGES) {
    const choice = subtitleForLanguage(visible, language);
    if (choice) byLanguage.set(language, choice);
  }
  const shown = new Set([...byLanguage.values()].map((choice) => choice.id));
  return [
    ...DUBBING_LANGUAGES.map((language) => {
      const choice = byLanguage.get(language);
      return { value: language, language, ...(choice ? { choice } : {}) };
    }),
    ...visible
      .filter((choice) => !shown.has(choice.id))
      .map((choice) => ({
        value: `asset:${choice.id}`,
        ...(choice.language ? { language: choice.language } : {}),
        choice,
      })),
  ];
}

export function subtitleForLanguage(
  choices: readonly SubtitleChoice[],
  language: string | undefined,
): SubtitleChoice | undefined {
  if (!language) return undefined;
  const matching = choices.filter(
    (choice) => choice.language === language && !choice.source,
  );
  for (let index = matching.length - 1; index >= 0; index--)
    if (matching[index].authored) return matching[index];
  return matching.length ? matching[matching.length - 1] : undefined;
}

export function subtitleForTargetLanguage(
  choices: readonly SubtitleChoice[],
  current: SubtitleChoice | undefined,
  language: string | undefined,
): SubtitleChoice | undefined {
  if (current) {
    if (current.language === undefined)
      return current.authored
        ? current
        : subtitleForLanguage(choices, language);
    if (current.language === language && !current.source) return current;
  }
  return subtitleForLanguage(choices, language);
}

export function repairedSubtitle(
  choices: readonly SubtitleChoice[],
  current: SubtitleChoice | undefined,
  language: string | undefined,
): SubtitleChoice | undefined {
  if (!current || current.authored) return current;
  if (current.language === language && !current.source) return current;
  return subtitleForLanguage(choices, language);
}

interface SubtitleSourceJob {
  id: string;
  execution?: {
    kind?: string;
    targetLanguage?: string | null;
    sourceLanguage?: string | null;
  } | null;
}

export function isSourceSubtitle(name: string): boolean {
  return /(?:^|[-_])source_(?:srt\.srt|jsonl\.jsonl)$/i.test(name);
}

export function subtitleAssetLanguage(
  asset: {
    name?: string;
    provenance?: { jobId?: string | null } | null;
  },
  jobs: readonly SubtitleSourceJob[] = [],
): DubbingLanguage | undefined {
  const name = asset.name ?? "";
  const jobId = asset.provenance?.jobId;
  const job = jobId ? jobs.find((entry) => entry.id === jobId) : undefined;
  if (job?.execution?.kind === "audio") {
    const lower = name.toLowerCase();
    if (isSourceSubtitle(lower))
      return validDubbingLanguage(job.execution.sourceLanguage ?? undefined);
    if (/(?:^|[-_])target_(?:srt\.srt|jsonl\.jsonl)$/.test(lower))
      return validDubbingLanguage(job.execution.targetLanguage ?? undefined);
  }
  const match = name.toLowerCase().match(/[-_.]([a-z]{2,3})(?:[-_][a-z]{2,4})?\.srt$/);
  return validDubbingLanguage(match?.[1]);
}

export function subtitleChoiceLabel(name: string) {
  const marker = "-subtitle-";
  const at = name.lastIndexOf(marker);
  const tail =
    at >= 0 ? name.slice(at + marker.length) : (name.split(/[\\/]/).pop() ?? name);
  return tail.length > 48 ? `${tail.slice(0, 47)}…` : tail;
}

export function subtitleChoices(
  assets: readonly {
    id: string;
    name?: string;
    kind?: string;
    mimeType?: string;
    language?: string;
    authored?: boolean;
    source?: boolean;
  }[],
  preferredId?: string | null,
): SubtitleChoice[] {
  const groups = new Map<
    string,
    {
      id: string;
      name: string;
      language?: DubbingLanguage;
      authored?: boolean;
      source?: boolean;
    }[]
  >();
  for (const asset of assets) {
    const name = asset.name ?? asset.id;
    if (
      asset.kind !== "text" ||
      !name.toLowerCase().endsWith(".srt") ||
      !(asset.mimeType ?? "").toLowerCase().startsWith(SUBTITLE_MIME)
    )
      continue;
    const label = subtitleChoiceLabel(name);
    const language = validDubbingLanguage(asset.language);
    const key = `${language ?? ""}\u0000${label}`;
    const item = {
      id: asset.id,
      name,
      language,
      ...(asset.authored ? { authored: true } : {}),
      ...(asset.source ?? (isSourceSubtitle(name) && !asset.authored)
        ? { source: true }
        : {}),
    };
    const group = groups.get(key);
    if (group) group.push(item);
    else groups.set(key, [item]);
  }
  return [...groups.values()].map((group) => {
    const chosen =
      (preferredId && group.find((item) => item.id === preferredId)) ||
      [...group].reverse().find((item) => !item.source) ||
      group[group.length - 1];
    return {
      id: chosen.id,
      name: chosen.name,
      label: subtitleChoiceLabel(chosen.name),
      ...(chosen.language ? { language: chosen.language } : {}),
      ...(chosen.authored ? { authored: true } : {}),
      ...(chosen.source ? { source: true } : {}),
    };
  });
}
