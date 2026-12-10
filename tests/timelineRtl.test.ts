import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { timelineZoomScrollLeft } from "../src/canvas/timeline.ts";

// Regression: global RTL (ar-EG) must not flip the timeline time axis.
// In an RTL scroll container scrollLeft can go negative, while ruler/zoom
// math assumes non-negative LTR offsets and clamps to 0, breaking
// scroll-then-zoom on long timelines. The viewport is pinned dir="ltr";
// the Arabic shell around it stays RTL.

test("timeline viewports pin the time axis to LTR", async () => {
  const editor = await readFile(
    new URL("../src/canvas/TimelineEditor.tsx", import.meta.url),
    "utf8",
  );
  assert.match(editor, /dir="ltr"\s*\n\s*className="cw-timeline-scroll"/);
  const motion = await readFile(
    new URL("../src/canvas/motion/MotionTimelinePanel.tsx", import.meta.url),
    "utf8",
  );
  assert.match(motion, /dir="ltr"[\s\S]{0,80}className="cw-mt-body"/);
});

test("long timeline: scroll far, then pointer zoom keeps anchor time", () => {
  // 2-hour timeline at 10 px/s, scrolled deep into it, zoom anchored
  // 300px into the viewport (pointer position).
  const pixelsPerSecond = 10;
  const scrollLeft = 60_000; // t=6000s at the left edge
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
