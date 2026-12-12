import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { timelineZoomScrollLeft } from "../../../apps/web/src/features/timeline/timeline.ts";


test("timeline viewports pin the time axis to LTR", async () => {
  const editor = await readFile(
    new URL("../../../apps/web/src/features/timeline/TimelineEditor.tsx", import.meta.url),
    "utf8",
  );
  assert.match(editor, /dir="ltr"\s*\n\s*className="cw-timeline-scroll"/);
  const motion = await readFile(
    new URL("../../../apps/web/src/features/motion/MotionTimelinePanel.tsx", import.meta.url),
    "utf8",
  );
  assert.match(motion, /dir="ltr"[\s\S]{0,80}className="cw-mt-body"/);
});

test("long timeline: scroll far, then pointer zoom keeps anchor time", () => {
  const pixelsPerSecond = 10;
  const scrollLeft = 60_000;
  const anchorX = 300;
  const anchorTime = (scrollLeft + anchorX) / pixelsPerSecond;
  for (const next of [40, 2.5, 800, 0.5]) {
    const nextScrollLeft = timelineZoomScrollLeft(
      scrollLeft,
      anchorX,
      pixelsPerSecond,
      next,
    );
    assert.ok(nextScrollLeft >= 0, `scrollLeft stays non-negative at ${next}`);
    const restoredTime = (nextScrollLeft + anchorX) / next;
    assert.ok(
      Math.abs(restoredTime - anchorTime) < 1e-9,
      `anchor time preserved zooming to ${next}px/s`,
    );
  }
});

test("zoom at timeline start clamps to zero, never negative", () => {
  assert.equal(timelineZoomScrollLeft(0, 0, 10, 40), 0);
  assert.equal(timelineZoomScrollLeft(0, 300, 10, 1), 0);
});
