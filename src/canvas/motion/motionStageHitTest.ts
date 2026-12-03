import type { MotionWebClipComputedStyle } from "./motionWebDoc.ts";

export interface StageHitRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

export interface StageComputedStyleLike {
  display?: string;
  visibility?: string;
  opacity?: string;
  color?: string;
  fill?: string;
  fontSize?: string;
  fontWeight?: string;
  textAlign?: string;
  backgroundColor?: string;
  backgroundImage?: string;
  boxShadow?: string;
  backdropFilter?: string;
  borderTopWidth?: string;
  borderTopStyle?: string;
  borderTopColor?: string;
  borderRightWidth?: string;
  borderRightStyle?: string;
  borderRightColor?: string;
  borderBottomWidth?: string;
  borderBottomStyle?: string;
  borderBottomColor?: string;
  borderLeftWidth?: string;
  borderLeftStyle?: string;
  borderLeftColor?: string;
}

export interface StageHitElementLike<TNode = unknown> {
  tagName: string;
  parentElement: TNode | null;
  children: ArrayLike<TNode>;
  childNodes?: ArrayLike<{ nodeType: number; textContent: string | null }>;
  textContent: string | null;
  contains(other: TNode | null): boolean;
  closest(selector: string): TNode | null;
  getAttribute(name: string): string | null;
  getBoundingClientRect(): StageHitRect;
}

export interface StageHitDocumentLike<TElement extends StageHitElementLike<TElement>> {
  getElementById(id: string): TElement | null;
  elementsFromPoint(x: number, y: number): readonly TElement[];
  defaultView?: {
    getComputedStyle(el: TElement): StageComputedStyleLike;
  } | null;
}

export interface NestedTextEditTarget {
  clipId: string;
  childPath: number[];
  rect: { x: number; y: number; w: number; h: number };
  computed: MotionWebClipComputedStyle;
  origText: string;
  rotation?: number;
}

export interface NestedTextHitResult<TElement extends StageHitElementLike<TElement>> {
  target: NestedTextEditTarget;
  domNode: TElement;
}

const SKIP_TEXT_TAGS = new Set([
  "svg",
  "path",
  "line",
  "circle",
  "rect",
  "polygon",
  "polyline",
  "defs",
  "lineargradient",
  "stop",
  "video",
  "img",
  "canvas",
  "hr",
  "br",
]);

const FOREGROUND_VISUAL_TAGS = new Set([
  "img",
  "video",
  "canvas",
  "svg",
  "path",
  "circle",
  "ellipse",
  "rect",
  "polygon",
  "polyline",
  "line",
  "text",
  "tspan",
  "use",
  "image",
  "hr",
  "button",
  "input",
  "textarea",
]);

function isTransparentCssColor(color: string | undefined | null): boolean {
  if (!color) return true;
  const trimmed = color.trim().toLowerCase();
  if (!trimmed || trimmed === "transparent" || trimmed === "none") return true;
  const rgba = /^rgba\(\s*[\d.]+\s*,\s*[\d.]+\s*,\s*[\d.]+\s*,\s*([\d.]+)\s*\)$/.exec(trimmed);
  if (rgba) return Number(rgba[1]) <= 0.01;
  const rgbSlash = /^rgb\([^/]+\/\s*([\d.]+)(%?)\s*\)$/.exec(trimmed);
  if (rgbSlash) {
    const alpha = Number(rgbSlash[1]);
    return rgbSlash[2] === "%" ? alpha <= 1 : alpha <= 0.01;
  }
  return false;
}

function hasVisibleBorder(cs: StageComputedStyleLike | undefined): boolean {
  if (!cs) return false;
  const sides: Array<[string | undefined, string | undefined, string | undefined]> = [
    [cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor],
    [cs.borderRightWidth, cs.borderRightStyle, cs.borderRightColor],
    [cs.borderBottomWidth, cs.borderBottomStyle, cs.borderBottomColor],
    [cs.borderLeftWidth, cs.borderLeftStyle, cs.borderLeftColor],
  ];
  return sides.some(
    ([width, style, color]) =>
      parseFloat(width || "0") > 0 && style !== "none" && !isTransparentCssColor(color),
  );
}

function isComputedVisible(cs: StageComputedStyleLike | undefined): boolean {
  if (!cs) return true;
  if (cs.display === "none" || cs.visibility === "hidden") return false;
  if (cs.opacity !== undefined && cs.opacity !== "") {
    const op = Number(cs.opacity);
    if (Number.isFinite(op) && op <= 0.01) return false;
  }
  return true;
}

function isElementChainVisible<TElement extends StageHitElementLike<TElement>>(
  el: TElement,
  stopAt: TElement,
  getComputedStyleFn: ((node: TElement) => StageComputedStyleLike) | undefined,
): boolean {
  if (!getComputedStyleFn) return true;
  let cur: TElement | null = el;
  while (cur) {
    if (!isComputedVisible(getComputedStyleFn(cur))) return false;
    if (cur === stopAt) break;
    cur = cur.parentElement;
  }
  return true;
}

function isPaintedForegroundElement<TElement extends StageHitElementLike<TElement>>(
  el: TElement,
  cs: StageComputedStyleLike | undefined,
): boolean {
  const tag = el.tagName.toLowerCase();
  if (FOREGROUND_VISUAL_TAGS.has(tag)) return true;
  if (el.childNodes && el.childNodes.length > 0) {
    for (let i = 0; i < el.childNodes.length; i += 1) {
      const node = el.childNodes[i];
      if (node && node.nodeType === 3 && (node.textContent || "").trim().length > 0) {
        return true;
      }
    }
  } else if (el.children.length === 0 && (el.textContent || "").trim().length > 0) {
    return true;
  }
  if (!cs) return false;
  if (!isTransparentCssColor(cs.backgroundColor)) return true;
  if (cs.backgroundImage && cs.backgroundImage !== "none") return true;
  if (cs.boxShadow && cs.boxShadow !== "none") return true;
  if (cs.backdropFilter && cs.backdropFilter !== "none") return true;
  if (hasVisibleBorder(cs)) return true;
  return false;
}

export function resolveBackdropOverlapClipId<TElement extends StageHitElementLike<TElement>>(
  iframeDoc: StageHitDocumentLike<TElement> | null | undefined,
  bw: number,
  bh: number,
  sx: number,
  sy: number,
  candidateClipIds: ReadonlySet<string>,
): string | null {
  if (!iframeDoc || candidateClipIds.size <= 1) return null;
  const stageEl = iframeDoc.getElementById("stage");
  if (!stageEl) return null;
  const stageRect = stageEl.getBoundingClientRect();
  if (stageRect.width <= 1 || stageRect.height <= 1) return null;

  const clientX = stageRect.left + (sx / bw) * stageRect.width;
  const clientY = stageRect.top + (sy / bh) * stageRect.height;
  const hits = iframeDoc.elementsFromPoint(clientX, clientY);
  const stageClientArea = stageRect.width * stageRect.height;
  const view = iframeDoc.defaultView;
  const getComputedStyleFn = view ? (node: TElement) => view.getComputedStyle(node) : undefined;

  let fallbackDescendantClipId: string | null = null;

  for (const rawEl of hits) {
    if (!stageEl.contains(rawEl) || rawEl === stageEl) continue;
    const ownerClip = rawEl.closest("[data-clip-id]");
    if (!ownerClip || !stageEl.contains(ownerClip)) continue;
    if (rawEl === ownerClip) continue;

    const clipId = (ownerClip.getAttribute("data-clip-id") || "").trim();
    if (!clipId || !candidateClipIds.has(clipId)) continue;

    if (!isElementChainVisible(rawEl, ownerClip, getComputedStyleFn)) continue;

    const r = rawEl.getBoundingClientRect();
    if (r.width <= 1 || r.height <= 1) continue;
    const elArea = r.width * r.height;
    if (elArea >= stageClientArea * 0.85) continue;

    const cs = getComputedStyleFn?.(rawEl);
    if (isPaintedForegroundElement(rawEl, cs)) {
      return clipId;
    }
    if (!fallbackDescendantClipId) {
      fallbackDescendantClipId = clipId;
    }
  }

  return fallbackDescendantClipId;
}

export function findNestedTextAtStagePoint<TElement extends StageHitElementLike<TElement>>(
  iframeDoc: StageHitDocumentLike<TElement> | null | undefined,
  bw: number,
  bh: number,
  sx: number,
  sy: number,
  preferredClipId: string | null,
  isClipEditable?: (clipId: string) => boolean,
): NestedTextHitResult<TElement> | null {
  if (!iframeDoc) return null;
  const stageEl = iframeDoc.getElementById("stage");
  if (!stageEl) return null;
  const stageRect = stageEl.getBoundingClientRect();
  if (stageRect.width <= 1 || stageRect.height <= 1) return null;

  const clientX = stageRect.left + (sx / bw) * stageRect.width;
  const clientY = stageRect.top + (sy / bh) * stageRect.height;
  const hits = iframeDoc.elementsFromPoint(clientX, clientY);
  const scaleX = bw / stageRect.width;
  const scaleY = bh / stageRect.height;
  const view = iframeDoc.defaultView;
  const getComputedStyleFn = view ? (node: TElement) => view.getComputedStyle(node) : undefined;

  let fallbackMatch: NestedTextHitResult<TElement> | null = null;

  for (const rawEl of hits) {
    if (!stageEl.contains(rawEl) || rawEl === stageEl) continue;
    const tag = rawEl.tagName.toLowerCase();
    if (SKIP_TEXT_TAGS.has(tag)) continue;

    const candidate = tag === "tspan" && rawEl.parentElement ? rawEl.parentElement : rawEl;
    const candTag = candidate.tagName.toLowerCase();
    if (SKIP_TEXT_TAGS.has(candTag)) continue;

    const ownerClip = candidate.closest("[data-clip-id]");
    if (!ownerClip || !stageEl.contains(ownerClip)) continue;
    const clipId = (ownerClip.getAttribute("data-clip-id") || "").trim();
    if (!clipId) continue;
    if (ownerClip === candidate) continue;

    const editable = isClipEditable
      ? isClipEditable(clipId)
      : ownerClip.getAttribute("data-locked") !== "true";
    if (!editable) continue;

    const isSvgText = candTag === "text";
    const hasOnlyText = isSvgText || candidate.children.length === 0;
    if (!hasOnlyText) continue;
    const textVal = (candidate.textContent || "").trim();
    if (!textVal) continue;

    if (!isElementChainVisible(candidate, ownerClip, getComputedStyleFn)) continue;
    const cs = getComputedStyleFn?.(candidate);

    const path: number[] = [];
    let cur: TElement | null = candidate;
    let valid = true;
    while (cur && cur !== ownerClip) {
      const parent: TElement | null = cur.parentElement;
      if (!parent) {
        valid = false;
        break;
      }
      const idx = Array.prototype.indexOf.call(parent.children, cur);
      if (idx < 0) {
        valid = false;
        break;
      }
      path.unshift(idx);
      cur = parent;
    }
    if (!valid || path.length === 0) continue;

    const r = candidate.getBoundingClientRect();
    const rect = {
      x: Math.round((r.left - stageRect.left) * scaleX * 10) / 10,
      y: Math.round((r.top - stageRect.top) * scaleY * 10) / 10,
      w: Math.max(80, Math.round(r.width * scaleX * 10) / 10),
      h: Math.max(36, Math.round(r.height * scaleY * 10) / 10),
    };
    const fillAttr = isSvgText ? candidate.getAttribute("fill") || undefined : undefined;
    const computedColor =
      cs?.color && !isSvgText
        ? cs.color
        : fillAttr && fillAttr.startsWith("#")
          ? fillAttr
          : cs?.fill || cs?.color || undefined;

    const match: NestedTextHitResult<TElement> = {
      domNode: candidate,
      target: {
        clipId,
        childPath: path,
        rect,
        origText: candidate.textContent || "",
        computed: {
          fontSize: cs ? Math.round(parseFloat(cs.fontSize || "32") * 10) / 10 : 32,
          fontWeight: cs ? parseInt(cs.fontWeight || "600", 10) || 600 : 600,
          color: computedColor,
          align:
            cs?.textAlign === "center" || cs?.textAlign === "right"
              ? cs.textAlign
              : "left",
        },
      },
    };

    if (!preferredClipId || clipId === preferredClipId) {
      return match;
    }
    if (!fallbackMatch) {
      fallbackMatch = match;
    }
  }
  return fallbackMatch;
}
