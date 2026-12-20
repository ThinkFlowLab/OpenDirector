export const BAILIAN_REGIONS = [
  "cn-beijing",
  "ap-southeast-1",
  "ap-northeast-1",
  "eu-central-1",
  "us-east-1",
  "cn-hongkong",
] as const;

export type BailianRegion = (typeof BAILIAN_REGIONS)[number];

export const BAILIAN_DEFAULT_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1";

const workspaceOrigin = /^https:\/\/((?:llm|ws)-[a-z0-9]{1,59})\.([a-z0-9-]+)\.maas\.aliyuncs\.com(?::443)?$/i;
const canonicalOrigin = /^https:\/\/(dashscope(?:-intl)?\.aliyuncs\.com)(?::443)?$/i;
const basePath = /^(?:\/compatible-mode\/v1|\/apps\/anthropic|\/api\/v1)?\/?$/;
const canonicalPath = /^(?:\/compatible-mode\/v1|\/api\/v1)?\/?$/;

export function bailianWorkspace(input: string): {
  id: string;
  region: BailianRegion;
  url: string;
} | null {
  const raw = input.trim();
  const pathStart = raw.indexOf("/", "https://".length);
  const origin = pathStart < 0 ? raw : raw.slice(0, pathStart);
  if (pathStart >= 0 && !basePath.test(raw.slice(pathStart))) return null;
  const match = workspaceOrigin.exec(origin);
  if (!match) return null;
  const id = match[1].toLowerCase();
  const region = BAILIAN_REGIONS.find((item) => item === match[2].toLowerCase());
  if (!region) return null;
  return { id, region, url: `https://${id}.${region}.maas.aliyuncs.com/api/v1` };
}

export function bailianCanonicalBase(input: string): string | null {
  const raw = input.trim();
  const pathStart = raw.indexOf("/", "https://".length);
  const origin = pathStart < 0 ? raw : raw.slice(0, pathStart);
  const path = pathStart < 0 ? "" : raw.slice(pathStart);
  const match = canonicalOrigin.exec(origin);
  if (!match || !canonicalPath.test(path)) return null;
  return `https://${match[1].toLowerCase()}/compatible-mode/v1`;
}

export function bailianCanonicalRegion(input: string): BailianRegion | null {
  const canonical = bailianCanonicalBase(input);
  if (!canonical) return null;
  return canonical.includes("dashscope-intl.") ? "ap-southeast-1" : "cn-beijing";
}

export function bailianUrlRegion(input: string): BailianRegion | null {
  const endpoint = bailianBaseUrl(input);
  if (!endpoint) return null;
  return endpoint.workspace?.region ?? bailianCanonicalRegion(input);
}

export function isBailianUrl(input: string): boolean {
  return bailianBaseUrl(input) !== null;
}

export function bailianCompatibleUrl(input: string): string | null {
  const workspace = bailianWorkspace(input);
  if (workspace) {
    return `https://${workspace.id}.${workspace.region}.maas.aliyuncs.com/compatible-mode/v1`;
  }
  return bailianCanonicalBase(input);
}

export function bailianBaseUrl(input: string): {
  workspace: { id: string; region: BailianRegion; url: string } | null;
  url: string;
} | null {
  const workspace = bailianWorkspace(input);
  if (workspace) return { workspace, url: workspace.url };
  const canonical = bailianCanonicalBase(input);
  return canonical ? { workspace: null, url: canonical } : null;
}

export function isBailianProtocol(protocol?: string | null): boolean {
  return protocol === "happywan_video"
    || protocol === "bailian_image"
    || protocol === "bailian_audio";
}

export const BAILIAN_WORKSPACE_PATTERN = new RegExp(
  "^https:\\/\\/(?:llm|ws)-[a-z0-9]{1,59}\\.(?:" + BAILIAN_REGIONS.join("|")
    + ")\\.maas\\.aliyuncs\\.com(?::443)?(?:\\/(?:compatible-mode\\/v1|apps\\/anthropic|api\\/v1))?\\/?$",
  "i",
);
