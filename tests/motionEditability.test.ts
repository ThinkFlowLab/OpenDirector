import assert from "node:assert/strict";
import test from "node:test";
import {
  canEditElementText,
  stripScriptElements,
  type MotionWebClipInfo,
  type TextEditableElementChildLike,
  type TextEditableElementLike,
} from "../src/canvas/motion/motionWebDoc.ts";
import {
  findNestedTextAtStagePoint,
  resolveBackdropOverlapClipId,
  type StageComputedStyleLike,
  type StageHitDocumentLike,
  type StageHitElementLike,
  type StageHitRect,
} from "../src/canvas/motion/motionStageHitTest.ts";
import {
  buildMotionSummarySegments,
  pickPrimaryUnlockedClipForSegment,
  toPackedClip,
} from "../src/canvas/motion/motionTimelineLayout.ts";

function makeChild(tagName: string, classes: string[] = []): TextEditableElementChildLike {
  const set = new Set(classes);
  return {
    tagName,
    classList: {
      contains: (token: string) => set.has(token),
    },
  };
}

function makeTextEl(opts: {
  editable?: string | null;
  hasRichVisual?: boolean;
  hasNestedClips?: boolean;
  children?: TextEditableElementChildLike[];
  textContent?: string | null;
}): TextEditableElementLike {
  return {
    getAttribute(name: string) {
      if (name === "data-editable") return opts.editable ?? null;
      return null;
    },
    querySelector(selector: string) {
      if (selector.includes("svg") && opts.hasRichVisual) return {};
      if (selector.includes("data-clip-id") && opts.hasNestedClips) return {};
      return null;
    },
    children: opts.children ?? [],
    textContent: opts.textContent ?? "",
  };
}

interface FakeDomNode extends StageHitElementLike<FakeDomNode> {
  id?: string;
  attrs: Record<string, string>;
  rect: StageHitRect;
  style: StageComputedStyleLike;
  children: FakeDomNode[];
  childNodes: Array<{ nodeType: number; textContent: string | null }>;
  parentElement: FakeDomNode | null;
}

function makeFakeNode(opts: {
  tagName: string;
  id?: string;
  attrs?: Record<string, string>;
  rect?: StageHitRect;
  style?: StageComputedStyleLike;
  textContent?: string;
  directText?: string;
  children?: FakeDomNode[];
}): FakeDomNode {
  const attrs = opts.attrs ?? {};
  const rect = opts.rect ?? { left: 0, top: 0, width: 960, height: 540 };
  const style = opts.style ?? { opacity: "1", visibility: "visible", display: "block" };
  const children = opts.children ?? [];
  const childNodes: Array<{ nodeType: number; textContent: string | null }> = [];
  if (opts.directText) {
    childNodes.push({ nodeType: 3, textContent: opts.directText });
  }
  for (const ch of children) {
    childNodes.push({ nodeType: 1, textContent: ch.textContent });
  }

  const node: FakeDomNode = {
    tagName: opts.tagName.toUpperCase(),
    id: opts.id,
    attrs,
    rect,
    style,
    children,
    childNodes,
    parentElement: null,
    textContent:
      opts.textContent ??
      opts.directText ??
      children.map((c) => c.textContent ?? "").join(" "),
    contains(other: FakeDomNode | null): boolean {
      let cur: FakeDomNode | null = other;
      while (cur) {
        if (cur === node) return true;
        cur = cur.parentElement;
      }
      return false;
    },
    closest(selector: string): FakeDomNode | null {
      if (selector !== "[data-clip-id]") return null;
      let cur: FakeDomNode | null = node;
      while (cur) {
        if ("data-clip-id" in cur.attrs) return cur;
        cur = cur.parentElement;
      }
      return null;
    },
    getAttribute(name: string): string | null {
      return name in attrs ? attrs[name] : null;
    },
    getBoundingClientRect(): StageHitRect {
      return rect;
    },
  };

  for (const ch of children) {
    ch.parentElement = node;
  }
  return node;
}

function makeFakeDoc(
  stage: FakeDomNode,
  hitsAtPoint: (x: number, y: number) => FakeDomNode[],
): StageHitDocumentLike<FakeDomNode> {
  return {
    getElementById(id: string) {
      return id === "stage" ? stage : null;
    },
    elementsFromPoint(x: number, y: number) {
      return hitsAtPoint(x, y);
    },
    defaultView: {
      getComputedStyle(el: FakeDomNode) {
        return el.style;
      },
    },
  };
}

function makeClip(
  id: string,
  start: number,
  end: number,
  overrides: Partial<MotionWebClipInfo> = {},
): MotionWebClipInfo {
  return {
    id,
    name: overrides.name ?? id,
    track: overrides.track ?? "motion",
    tag: "div",
    start,
    end,
    hasExplicitEnd: true,
    enterEffect: "fade",
    enterDuration: 0.3,
    exitEffect: "fade",
    exitDuration: 0.2,
    loopEffect: "none",
    text: "",
    isTextEditable: false,
    isMedia: false,
    mediaStartOffset: 0,
    sourceOffset: 0,
    fit: "cover",
    dx: 0,
    dy: 0,
    scale: 1,
    rotation: 0,
    opacity: 1,
    hidden: false,
    locked: false,
    zIndex: 1,
    orderIndex: overrides.orderIndex ?? 0,
    ...overrides,
  };
}

test("canEditElementText allows leaf text, <br>, and .od-word-token spans while rejecting compound structural wrappers", () => {
  assert.equal(
    canEditElementText(makeTextEl({ editable: "text", textContent: "OpenDirector" }), "text"),
    true,
  );
  assert.equal(
    canEditElementText(
      makeTextEl({
        editable: "text",
        children: [makeChild("BR"), makeChild("br")],
        textContent: "Line 1 Line 2",
      }),
      "text",
    ),
    true,
  );
  assert.equal(
    canEditElementText(
      makeTextEl({
        children: [
          makeChild("SPAN", ["od-word-token"]),
          makeChild("SPAN", ["od-word-token", "is-accent"]),
        ],
        textContent: "Fast Motion",
      }),
      "text",
    ),
    true,
  );
  assert.equal(
    canEditElementText(
      makeTextEl({
        editable: "text",
        children: [makeChild("DIV", ["rail"])],
        textContent: "Headline Subtitle",
      }),
      "text",
    ),
    false,
  );
  assert.equal(
    canEditElementText(
      makeTextEl({
        children: [makeChild("H2"), makeChild("P")],
        textContent: "Title Body",
      }),
      "text",
    ),
    false,
  );
  assert.equal(
    canEditElementText(
      makeTextEl({
        editable: "text",
        children: [makeChild("SPAN", ["badge"])],
        textContent: "Badge",
      }),
      "text",
    ),
    false,
  );
  assert.equal(
    canEditElementText(
      makeTextEl({ editable: "text", hasRichVisual: true, textContent: "Logo" }),
      "text",
    ),
    false,
  );
  assert.equal(
    canEditElementText(
      makeTextEl({ editable: "text", hasNestedClips: true, textContent: "Group" }),
      "text",
    ),
    false,
  );
  assert.equal(
    canEditElementText(makeTextEl({ editable: "none", textContent: "Fixed" }), "text"),
    false,
  );
  assert.equal(
    canEditElementText(makeTextEl({ editable: "false", textContent: "Fixed" }), "text"),
    false,
  );
  assert.equal(
    canEditElementText(makeTextEl({ textContent: "Pill Label" }), "motion"),
    true,
  );
  assert.equal(
    canEditElementText(makeTextEl({ textContent: "   " }), "motion"),
    false,
  );
  assert.equal(
    canEditElementText(makeTextEl({ editable: "text", textContent: "Clip" }), "video"),
    false,
  );
});

test("resolveBackdropOverlapClipId prefers the unlocked clip owning the visible foreground child over topmost full-stage overlays", () => {
  const logoPath = makeFakeNode({
    tagName: "path",
    rect: { left: 400, top: 210, width: 160, height: 120 },
  });
  const bgPanel = makeFakeNode({
    tagName: "div",
    rect: { left: 0, top: 0, width: 960, height: 540 },
    style: { opacity: "1", visibility: "visible", backgroundColor: "rgb(20, 24, 32)" },
  });
  const cardBox = makeFakeNode({
    tagName: "div",
    rect: { left: 320, top: 360, width: 280, height: 120 },
    style: { opacity: "1", visibility: "visible", backgroundColor: "rgb(255, 255, 255)" },
  });
  const sceneBuild = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "s-build" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [bgPanel, logoPath, cardBox],
  });

  const hudTick = makeFakeNode({
    tagName: "div",
    rect: { left: 24, top: 24, width: 48, height: 18 },
    style: {
      opacity: "1",
      visibility: "visible",
      backgroundColor: "transparent",
      borderTopWidth: "2px",
      borderTopStyle: "solid",
      borderTopColor: "rgb(255, 255, 255)",
    },
  });
  const hudFrame = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "hud-frame" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [hudTick],
  });

  const capTitle = makeFakeNode({
    tagName: "h2",
    rect: { left: 60, top: 400, width: 200, height: 40 },
    directText: "Crafted Motion",
    style: { opacity: "1", visibility: "visible", backgroundColor: "rgba(0, 0, 0, 0)" },
  });
  const capRail = makeFakeNode({
    tagName: "div",
    rect: { left: 40, top: 360, width: 880, height: 120 },
    style: { opacity: "1", visibility: "visible", backgroundColor: "rgba(0, 0, 0, 0)" },
    children: [capTitle],
  });
  const capClip = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "cap-1" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [capRail],
  });

  const hiddenBadge = makeFakeNode({
    tagName: "div",
    rect: { left: 400, top: 210, width: 160, height: 120 },
    style: { opacity: "1", visibility: "visible", backgroundColor: "rgb(255, 0, 0)" },
  });
  const inactiveScene = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "s-inactive" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    style: { opacity: "0", visibility: "visible" },
    children: [hiddenBadge],
  });

  const stage = makeFakeNode({
    tagName: "div",
    id: "stage",
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [sceneBuild, hudFrame, capClip, inactiveScene],
  });

  const candidates = new Set(["s-build", "hud-frame", "cap-1", "s-inactive"]);

  const logoDoc = makeFakeDoc(stage, () => [hiddenBadge, capClip, hudFrame, logoPath, bgPanel, sceneBuild, stage]);
  assert.equal(resolveBackdropOverlapClipId(logoDoc, 1920, 1080, 960, 540, candidates), "s-build");

  const tickDoc = makeFakeDoc(stage, () => [capClip, hudTick, hudFrame, bgPanel, sceneBuild, stage]);
  assert.equal(resolveBackdropOverlapClipId(tickDoc, 1920, 1080, 60, 60, candidates), "hud-frame");

  const railOverCardDoc = makeFakeDoc(stage, () => [capRail, capClip, hudFrame, cardBox, bgPanel, sceneBuild, stage]);
  assert.equal(resolveBackdropOverlapClipId(railOverCardDoc, 1920, 1080, 800, 800, candidates), "s-build");

  const capTextDoc = makeFakeDoc(stage, () => [capTitle, capRail, capClip, hudFrame, bgPanel, sceneBuild, stage]);
  assert.equal(resolveBackdropOverlapClipId(capTextDoc, 1920, 1080, 200, 820, candidates), "cap-1");

  const emptyBgDoc = makeFakeDoc(stage, () => [capClip, hudFrame, bgPanel, sceneBuild, stage]);
  assert.equal(resolveBackdropOverlapClipId(emptyBgDoc, 1920, 1080, 100, 100, candidates), null);
});

test("findNestedTextAtStagePoint treats preferredClipId as priority preference and falls back through overlays to unlocked visible leaf text", () => {
  const buildHeading = makeFakeNode({
    tagName: "h2",
    rect: { left: 100, top: 120, width: 300, height: 50 },
    directText: "Brand System",
    style: {
      opacity: "1",
      visibility: "visible",
      fontSize: "48px",
      fontWeight: "700",
      color: "rgb(255, 255, 255)",
      textAlign: "left",
    },
  });
  const buildInner = makeFakeNode({
    tagName: "div",
    rect: { left: 80, top: 100, width: 400, height: 140 },
    children: [buildHeading],
  });
  const sceneBuild = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "s-build" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [buildInner],
  });

  const hudFrame = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "hud-frame" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [],
  });

  const lockedLabel = makeFakeNode({
    tagName: "span",
    rect: { left: 100, top: 120, width: 120, height: 30 },
    directText: "LOCKED",
    style: { opacity: "1", visibility: "visible", fontSize: "18px", fontWeight: "600" },
  });
  const lockedClip = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "watermark", "data-locked": "true" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [lockedLabel],
  });

  const invisibleHeading = makeFakeNode({
    tagName: "h2",
    rect: { left: 100, top: 120, width: 300, height: 50 },
    directText: "Inactive Beat",
    style: { opacity: "1", visibility: "visible" },
  });
  const inactiveScene = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "s-old" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    style: { opacity: "0", visibility: "visible" },
    children: [invisibleHeading],
  });

  const svgTspan = makeFakeNode({
    tagName: "tspan",
    rect: { left: 100, top: 120, width: 180, height: 40 },
    directText: "SVG Metric",
  });
  const svgText = makeFakeNode({
    tagName: "text",
    attrs: { fill: "#F5C249" },
    rect: { left: 100, top: 120, width: 180, height: 40 },
    textContent: "SVG Metric",
    style: { opacity: "1", visibility: "visible", fontSize: "36px", fontWeight: "700" },
    children: [svgTspan],
  });
  const svgClip = makeFakeNode({
    tagName: "div",
    attrs: { "data-clip-id": "s-chart" },
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [svgText],
  });

  const stage = makeFakeNode({
    tagName: "div",
    id: "stage",
    rect: { left: 0, top: 0, width: 960, height: 540 },
    children: [sceneBuild, svgClip, hudFrame, lockedClip, inactiveScene],
  });

  const editableCheck = (id: string) => id !== "watermark";

  const overlayFallbackDoc = makeFakeDoc(stage, () => [
    invisibleHeading,
    lockedLabel,
    hudFrame,
    buildHeading,
    buildInner,
    sceneBuild,
    stage,
  ]);
  const fallbackRes = findNestedTextAtStagePoint(
    overlayFallbackDoc,
    1920,
    1080,
    300,
    280,
    "hud-frame",
    editableCheck,
  );
  assert.ok(fallbackRes);
  assert.equal(fallbackRes.target.clipId, "s-build");
  assert.deepEqual(fallbackRes.target.childPath, [0, 0]);
  assert.equal(fallbackRes.target.origText, "Brand System");
  assert.deepEqual(fallbackRes.target.rect, { x: 200, y: 240, w: 600, h: 100 });

  const priorityDoc = makeFakeDoc(stage, () => [
    buildHeading,
    svgTspan,
    svgText,
    svgClip,
    sceneBuild,
    stage,
  ]);
  const preferredRes = findNestedTextAtStagePoint(
    priorityDoc,
    1920,
    1080,
    300,
    280,
    "s-chart",
    editableCheck,
  );
  assert.ok(preferredRes);
  assert.equal(preferredRes.target.clipId, "s-chart");
  assert.deepEqual(preferredRes.target.childPath, [0]);
  assert.equal(preferredRes.target.origText, "SVG Metric");
  assert.equal(preferredRes.target.computed.color, "#F5C249");
  assert.equal(preferredRes.domNode, svgText);
});

test("pickPrimaryUnlockedClipForSegment selects single/unambiguous unlocked clips while preserving multi-clip segment selection", () => {
  const singleBeatClips = [
    makeClip("s-build", 0.0, 2.55, { orderIndex: 0 }),
    makeClip("s-palette", 2.45, 3.8, { orderIndex: 1 }),
    makeClip("s-phone", 3.7, 4.62, { orderIndex: 2 }),
  ];
  const singleSegments = buildMotionSummarySegments(
    singleBeatClips.map(toPackedClip),
    singleBeatClips,
    6.0,
    "Motion Scene",
  );
  assert.equal(singleSegments.length, 3);
  assert.equal(pickPrimaryUnlockedClipForSegment(singleSegments[0], 6.0)?.id, "s-build");
  assert.equal(pickPrimaryUnlockedClipForSegment(singleSegments[1], 6.0)?.id, "s-palette");
  assert.equal(pickPrimaryUnlockedClipForSegment(singleSegments[2], 6.0)?.id, "s-phone");

  const lockedPlusUnlocked = {
    clips: [
      toPackedClip(makeClip("bg-ground", 0, 4.0, { locked: true })),
      toPackedClip(makeClip("hero-card", 0.2, 3.8, { locked: false })),
    ],
  };
  assert.equal(pickPrimaryUnlockedClipForSegment(lockedPlusUnlocked, 8.0)?.id, "hero-card");

  const beatPlusPersistent = {
    clips: [
      toPackedClip(makeClip("hero-beat", 0.4, 3.6)),
      toPackedClip(makeClip("ambient-bg", 0, 10.0)),
    ],
  };
  assert.equal(pickPrimaryUnlockedClipForSegment(beatPlusPersistent, 10.0)?.id, "hero-beat");

  const multiClipBeat = {
    clips: [
      toPackedClip(makeClip("card-left", 0.2, 3.0)),
      toPackedClip(makeClip("card-right", 0.4, 3.2)),
    ],
  };
  assert.equal(pickPrimaryUnlockedClipForSegment(multiClipBeat, 10.0), null);

  const allLocked = {
    clips: [toPackedClip(makeClip("bg-only", 0, 6.0, { locked: true }))],
  };
  assert.equal(pickPrimaryUnlockedClipForSegment(allLocked, 6.0), null);
});

test("motion-runtime-core enforces data-user-edited and overrides.text precedence over unguarded frame script counters", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const vm = await import("node:vm");
  const runtimeSrc = fs.readFileSync(
    path.resolve("packages/core/src/opendirector/application/motion_runtime/motion-runtime-core.js"),
    "utf8",
  );

  const makeEl = (tag: string, attrs: Record<string, string>, text: string, children: any[] = []) => {
    const styleObj: Record<string, any> = { setProperty() {} };
    const el: any = {
      tagName: tag.toUpperCase(),
      textContent: text,
      style: styleObj,
      children,
      classList: { contains: () => false },
      getAttribute(k: string) {
        return k in attrs ? attrs[k] : null;
      },
      hasAttribute(k: string) {
        return k in attrs;
      },
      setAttribute(k: string, v: string) {
        attrs[k] = String(v);
      },
      querySelector(sel: string) {
        if (sel === ".b2-num") return children.find((c) => c.getAttribute("class") === "b2-num") || null;
        return null;
      },
      querySelectorAll() {
        return [];
      },
      closest() {
        return null;
      },
      getBoundingClientRect() {
        return { left: 0, top: 0, width: 100, height: 50, right: 100, bottom: 50 };
      },
    };
    return el;
  };

  const editedNumSpan = makeEl("span", { class: "b2-num", "data-user-edited": "true" }, "12.5");
  const metricClip = makeEl(
    "div",
    { "data-clip-id": "b2-metric", "data-track": "motion", "data-start": "3.1", "data-end": "7.0", "data-enter": "none", "data-exit": "none" },
    "¥12.5亿",
    [editedNumSpan],
  );
  const titleClip = makeEl(
    "h1",
    { "data-clip-id": "b2-title", "data-track": "text", "data-editable": "text", "data-start": "3.0", "data-end": "7.0", "data-enter": "none", "data-exit": "none" },
    "Original",
  );
  const stageEl: any = {
    style: { setProperty() {} },
    querySelector(sel: string) {
      if (sel === ".b2-num") return editedNumSpan;
      if (sel === '[data-clip-id="b2-title"]') return titleClip;
      return null;
    },
    querySelectorAll(sel: string) {
      if (sel === "[data-clip-id]") return [metricClip, titleClip];
      if (sel === '[data-user-edited="true"]') return [editedNumSpan];
      return [];
    },
    getAnimations() {
      return [];
    },
  };

  const sandbox: any = {
    window: null,
    document: {
      documentElement: { style: { setProperty() {} }, setAttribute() {} },
      getElementById(id: string) {
        return id === "stage" ? stageEl : null;
      },
      querySelectorAll() {
        return [];
      },
      fonts: { ready: Promise.resolve() },
    },
    getComputedStyle() {
      return { transform: "none" };
    },
    addEventListener() {},
    console,
    Math,
    Number,
    String,
    Array,
    Map,
    Set,
    Promise,
    setTimeout,
    clearTimeout,
    requestAnimationFrame() {
      return 0;
    },
    cancelAnimationFrame() {},
  };
  sandbox.window = sandbox;
  sandbox.__OD_BOOT__ = {
    baseWidth: 1920,
    baseHeight: 1080,
    duration: 16,
    fps: 30,
    initialTime: 5.56,
    interactive: false,
    exportMode: false,
    theme: {},
    overrides: { "b2-title": { text: "Custom Patched Title" } },
    mediaBindings: [],
    script: `
      const m = ctx.clip('b2-metric');
      if (m) {
        const n = m.querySelector('.b2-num');
        if (n) n.textContent = (8.6 * ctx.clamp(ctx.clipT('b2-metric'), 0, 1)).toFixed(1);
      }
      const t = ctx.clip('b2-title');
      if (t) t.textContent = 'Stomped By Script';
    `,
  };

  vm.runInNewContext(runtimeSrc, sandbox);
  sandbox.__OD_MOTION__.seek(5.56, false);
  assert.equal(editedNumSpan.textContent, "12.5");
  assert.equal(titleClip.textContent, "Custom Patched Title");
});

test("stripScriptElements removes spaced end tags, nested reassembly, and unclosed script tags while preserving SVG", () => {
  let deepNested = "alert(deep)";
  for (let i = 0; i < 20; i += 1) {
    deepNested = `<scr<script></script>ipt>${deepNested}</script>`;
  }
  const input = [
    '<svg viewBox="0 0 100 100"><defs><linearGradient id="g"></linearGradient></defs></svg>',
    "<script>alert(1)</script >",
    '<SCRIPT type="text/javascript">alert(2)</script\tfoo>',
    "<<script></script>script>alert(3)<</script>/script>",
    "<scr<script></script>ipt>alert(4)</scr<script></script>ipt>",
    deepNested,
    "<script>unclosed()",
  ].join("");
  const out = stripScriptElements(input);
  assert.ok(out.includes("<linearGradient"));
  assert.ok(!out.toLowerCase().includes("<script"));
  assert.ok(!out.toLowerCase().includes("</script"));
  assert.ok(!out.includes("alert(1)"));
  assert.ok(!out.includes("alert(2)"));
  assert.ok(!out.includes("alert(3)"));
  assert.ok(!out.includes("alert(4)"));
  assert.ok(!out.includes("alert(deep)"));
  assert.ok(!out.includes("unclosed()"));
  assert.equal(stripScriptElements("\u0130<script>alert(1)</script>"), "\u0130");
  assert.equal(
    stripScriptElements('<script>var s = "\u0130";</script><div id="a">Hello</div>'),
    '<div id="a">Hello</div>',
  );
});

test("motion runtime stores base media src in WeakMap without writing data-base-media-src DOM attributes", async () => {
  const fs = await import("node:fs");
  const path = await import("node:path");
  const vm = await import("node:vm");
  const runtimeSrc = fs.readFileSync(
    path.resolve("packages/core/src/opendirector/application/motion_runtime/motion-runtime-core.js"),
    "utf8",
  );
  assert.ok(!runtimeSrc.includes("data-base-media-src"));

  const makeEl = (tag: string, attrs: Record<string, string>, children: any[] = []) => {
    const attrMap = new Map<string, string>(Object.entries(attrs));
    const el: any = {
      tagName: tag.toUpperCase(),
      src: "",
      style: { setProperty() {}, removeProperty() {} },
      classList: { contains: () => false, add() {}, remove() {} },
      children,
      childElementCount: children.length,
      getAttribute(k: string) { return attrMap.get(k) ?? null; },
      hasAttribute(k: string) { return attrMap.has(k); },
      setAttribute(k: string, v: string) { attrMap.set(k, String(v)); },
      removeAttribute(k: string) { attrMap.delete(k); },
      closest() { return null; },
      querySelector(sel: string) {
        if (sel.includes("img")) return children.find((c) => c.tagName === "IMG") ?? null;
        return null;
      },
      querySelectorAll() { return []; },
      getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100, right: 100, bottom: 100 }; },
    };
    return el;
  };

  const imgEl = makeEl("img", { "data-media-index": "0" });
  const clipEl = makeEl(
    "div",
    { "data-clip-id": "m1", "data-track": "video", "data-media-kind": "image", "data-start": "0", "data-end": "4" },
    [imgEl],
  );
  const stageEl: any = {
    style: { setProperty() {} },
    querySelectorAll(sel: string) {
      if (sel === "[data-clip-id]") return [clipEl];
      if (sel.includes("img[data-media-slot]")) return [imgEl];
      return [];
    },
    querySelector() { return null; },
  };
  const sandbox: any = {
    console,
    Math,
    Number,
    String,
    Array,
    Object,
    Map,
    Set,
    WeakMap,
    Promise,
    parseFloat,
    parseInt,
    isFinite,
    isNaN,
    requestAnimationFrame: () => 0,
    cancelAnimationFrame: () => {},
    addEventListener: () => {},
    getComputedStyle: () => ({ opacity: "1", transform: "none" }),
    document: {
      documentElement: { style: { setProperty() {} } },
      body: { style: {} },
      getElementById: (id: string) => (id === "stage" ? stageEl : null),
      querySelector: () => null,
      querySelectorAll: () => [],
    },
  };
  sandbox.window = sandbox;
  sandbox.__OD_BOOT__ = {
    baseWidth: 640,
    baseHeight: 360,
    duration: 4,
    fps: 30,
    initialTime: 0.5,
    interactive: false,
    exportMode: false,
    theme: {},
    overrides: {},
    mediaBindings: [
      { id: "img-0", kind: "image", src: "https://example.com/base.png" },
      { id: "img-1", kind: "image", src: "https://example.com/alt.png" },
    ],
    script: "",
  };
  vm.runInNewContext(runtimeSrc, sandbox);
  assert.equal(imgEl.src, "https://example.com/base.png");
  assert.equal(imgEl.getAttribute("data-base-media-src"), null);

  sandbox.__OD_MOTION__.setOverrides({ m1: { mediaIndex: 1 } });
  assert.equal(imgEl.src, "https://example.com/alt.png");
  assert.equal(imgEl.getAttribute("data-base-media-src"), null);

  sandbox.__OD_MOTION__.setOverrides({});
  assert.equal(imgEl.src, "https://example.com/base.png");
  assert.equal(imgEl.getAttribute("data-base-media-src"), null);
});
