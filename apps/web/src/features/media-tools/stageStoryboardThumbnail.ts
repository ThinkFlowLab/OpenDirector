import {
  normalizeStoryboardTime, type LocalStageDocument, type StageObject, type StageShot,
} from "./stageDocument.ts";

export type StageStoryboardThumbnailShot =
  | { kind: "image"; image: string }
  | { kind: "failed" }
  | { kind: "wait" };

const picturedSubject = ({
  name: _name, locked: _locked, thumbnailCapture: _capture, thumbnailSource: _thumbnailSource,
  thumbnailAsset: _thumbnailAsset, source: _source, ...pictured
}: StageObject) => pictured;

export function prepareStageStoryboardThumbnailKeys(
  stage: LocalStageDocument,
  sceneRevision: number,
): (block: StageShot) => string {
  const scene = JSON.stringify({
    aspectRatio: stage.aspectRatio,
    background: stage.background,
    environment: stage.environment,
    lights: stage.lights,
    objects: stage.objects.map(picturedSubject),
    sceneRevision,
  });
  const cameras = new Map(stage.cameras.map(({ name: _name, ...camera }) => [
    camera.id,
    JSON.stringify(camera),
  ]));
  return (block) => {
    const interval = JSON.stringify([block.id, block.cameraId, normalizeStoryboardTime(block.start)]);
    return `${interval}\n${cameras.get(block.cameraId) ?? "null"}\n${scene}`;
  };
}

type StageStoryboardThumbnailState = "pending" | "ready" | "failed";

const THUMBNAIL_HEIGHT = 72;

export function stageStoryboardThumbnailSize(
  aspectRatio: LocalStageDocument["aspectRatio"],
): { width: number; height: number } {
  const [wide, tall] = aspectRatio.split(":").map(Number) as [number, number];
  return { width: Math.round((THUMBNAIL_HEIGHT * wide) / tall), height: THUMBNAIL_HEIGHT };
}

export class StageStoryboardThumbnailCache {
  private wanted = new Map<string, string>();
  private entries = new Map<string, { key: string; image: string | null }>();

  want(blockId: string, key: string): void {
    this.wanted.set(blockId, key);
  }

  retain(blockIds: readonly string[]): void {
    for (const blockId of [...this.wanted.keys()])
      if (!blockIds.includes(blockId)) {
        this.wanted.delete(blockId);
        this.entries.delete(blockId);
      }
  }

  store(blockId: string, key: string, image: string | null): boolean {
    if (this.wanted.get(blockId) !== key) return false;
    this.entries.set(blockId, { key, image });
    return true;
  }

  state(blockId: string): StageStoryboardThumbnailState {
    const entry = this.entries.get(blockId);
    if (!entry || entry.key !== this.wanted.get(blockId)) return "pending";
    return entry.image === null ? "failed" : "ready";
  }

  image(blockId: string): string | null {
    const entry = this.entries.get(blockId);
    return entry && entry.key === this.wanted.get(blockId) ? entry.image : null;
  }

  pending(): { blockId: string; key: string }[] {
    return [...this.wanted].filter(([blockId, key]) => this.entries.get(blockId)?.key !== key)
      .map(([blockId, key]) => ({ blockId, key }));
  }
}
