import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import {
  LAYOUT_LIMITS,
  clampLayoutSize,
  maximumSidePanelWidth,
  constrainLayoutResize,
  layoutResizeRange,
  layoutCssVariables,
} from "../../../apps/web/src/features/media-tools/directorStageLayout.ts";
const layout = { leftWidth: 184, rightWidth: 153, timelineHeight: 176 };
test("layout CSS fallbacks agree with the geometry contract", () => {
  const css = readFileSync(
    new URL("../../../apps/web/src/features/media-tools/director-stage.css", import.meta.url),
    "utf8",
  );
  for (const [target, variable] of [
    ["left", "left-width"],
    ["right", "right-width"],
    ["timeline", "bottom-height"],
  ] as const) {
    assert.equal(
      Number(new RegExp(`--stage-${variable}: (\\d+)px;`).exec(css)?.[1]),
      LAYOUT_LIMITS[target].fallback,
    );
  }
  assert.deepEqual(layoutCssVariables(layout), {
    "--stage-bottom-height": "176px",
    "--stage-timeline-min-height": "140px",
  });
  assert.deepEqual(
    layoutCssVariables({
      leftWidth: 200,
      rightWidth: 170,
      timelineHeight: 216,
    }),
    {
      "--stage-left-width": "200px",
      "--stage-right-width": "170px",
      "--stage-bottom-height": "216px",
      "--stage-timeline-min-height": "140px",
    },
  );
});
test("layout reducer limits preserve nonfinite fallbacks and finite boundaries", () => {
  for (const target of ["left", "right", "timeline"] as const) {
    const limits = LAYOUT_LIMITS[target];
    assert.equal(clampLayoutSize(target, -1000), limits.min);
    assert.equal(clampLayoutSize(target, 1000), limits.max);
    for (const value of [NaN, Infinity, -Infinity])
      assert.equal(clampLayoutSize(target, value), limits.fallback);
  }
});
test("viewport constraints reserve the other rail and clamp to each side's limits", () => {
  assert.equal(maximumSidePanelWidth(layout, "left"), 420);
  assert.equal(maximumSidePanelWidth(layout, "right", 0), 345);
  assert.equal(maximumSidePanelWidth(layout, "left", 1000), 170);
  assert.equal(maximumSidePanelWidth(layout, "right", 1000), 146);
  assert.equal(maximumSidePanelWidth(layout, "left", 1200), 347);
  assert.equal(maximumSidePanelWidth(layout, "right", 1200), 316);
  assert.equal(maximumSidePanelWidth(layout, "left", 1700), 420);
  assert.equal(maximumSidePanelWidth(layout, "right", 1700), 345);
  // Interactions cap positive infinity before the reducer sees it; direct reducer inputs retain their fallback.
  assert.equal(constrainLayoutResize(layout, "left", Infinity, 1200), 347);
  assert.equal(
    constrainLayoutResize(layout, "timeline", Infinity, 1200),
    Infinity,
  );
  assert.ok(Number.isNaN(constrainLayoutResize(layout, "right", NaN, 1200)));
  assert.equal(constrainLayoutResize(layout, "left", -100, 1200), -100);
  assert.deepEqual(
    layoutResizeRange({ ...layout, leftWidth: 184.6 }, "left", 1200),
    { min: 170, max: 347, now: 185 },
  );
  assert.deepEqual(layoutResizeRange(layout, "timeline", 1200), {
    min: 140,
    max: 460,
    now: 176,
  });
});
