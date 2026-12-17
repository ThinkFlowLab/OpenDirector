import {
  normalizeStoryboardTime,
  type LocalStageDocument,
  type StageObject,
  type StageShot,
} from "./stageDocument.ts";

/**
 * A subject as the cameras see it. Its name, its lock, the card thumbnail the
 * editor shows for it and the browser URL its model is served from are editor
 * business: the model is pinned by its asset, and the picture follows that.
 */
const picturedSubject = ({
  name: _name,
  locked: _locked,
  thumbnailCapture: _capture,
  thumbnailSource: _thumbnailSource,
  thumbnailAsset: _thumbnailAsset,
  source: _source,
  ...pictured
}: StageObject) => pictured;

/**
 * What one Storyboard block's thumbnail pictures, as a comparable value.
 *
 * `sceneRevision` counts what the live scene gained that the document alone does not
 * announce, such as a model that finished loading or a background that arrived. A
 * picture made before such a change would otherwise stand until the document changed.
 * It is view state and never a field of the stage.
 */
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
    // JSON escapes newlines in values, so the three segments remain unambiguous.
    return `${interval}\n${cameras.get(block.cameraId) ?? "null"}\n${scene}`;
  };
}

/** Whether a block's thumbnail is a picture, nothing yet, or nothing possible. */
export type StageStoryboardThumbnailState = "pending" | "ready" | "failed";

/** How tall a thumbnail's picture is, in pixels. It is shown at a third of this or
 * smaller, so it stays sharp on a high-density screen and still costs little to make. */
const THUMBNAIL_HEIGHT = 72;

/** A thumbnail's picture in the stage's output frame: the output aspect ratio, small. */
export function stageStoryboardThumbnailSize(
  aspectRatio: LocalStageDocument["aspectRatio"],
): { width: number; height: number } {
  const [wide, tall] = aspectRatio.split(":").map(Number) as [number, number];
  return {
    width: Math.round((THUMBNAIL_HEIGHT * wide) / tall),
    height: THUMBNAIL_HEIGHT,
  };
}

/** The thumbnails of one open editor. It lives beside the document, never in it. */
export class StageStoryboardThumbnailCache {
  private wanted = new Map<string, string>();
  private entries = new Map<string, { key: string; image: string | null }>();

  /** The key a block's thumbnail must show now. */
  want(blockId: string, key: string): void {
    this.wanted.set(blockId, key);
  }

  /** Forget every block that is not named, and with it what was made for it. */
  retain(blockIds: readonly string[]): void {
    for (const blockId of [...this.wanted.keys()])
      if (!blockIds.includes(blockId)) {
        this.wanted.delete(blockId);
        this.entries.delete(blockId);
      }
  }

  /** Keep what was made for one key. A result whose key the block has already
   * left is dropped, so a late picture never stands in for a newer one. */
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

  /** The blocks still waiting for the key they show. */
  pending(): { blockId: string; key: string }[] {
    return [...this.wanted]
      .filter(([blockId, key]) => this.entries.get(blockId)?.key !== key)
      .map(([blockId, key]) => ({ blockId, key }));
  }
}
