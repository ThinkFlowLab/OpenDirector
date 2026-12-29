import React, { useEffect, useMemo, useRef } from "react";
import { useT } from "../../i18n/I18nProvider.tsx";
import type { MessageKey } from "../../i18n/types.ts";
import { CanvasIcon } from "../canvas/CanvasIcon.tsx";
import { partitionStreamPreviewAssets } from "./dramaPresets.ts";
import type {
  DramaAnchoredSegmentPreview,
  DramaAspectRatio,
  DramaAssetKind,
  DramaStreamAssetPreview,
  DramaStreamL3SegmentPreview,
  DramaStreamLivePreview,
  DramaStreamShotPreview,
} from "./dramaTypes.ts";

export interface DramaAssetLookupEntry {
  key: string;
  name: string;
  kind?: DramaAssetKind | string;
}

const AT_TOKEN_GLOBAL_RE =
  /@((?:char|scene|prop|loc|asset)_[A-Za-z0-9_\-\u4e00-\u9fff]+)(?:@v\d+)?/gi;
const PARTIAL_AT_TAIL_RE = /\s*@(?:[A-Za-z_][A-Za-z0-9_-]{0,18})?$/;
const SCENE_PREFIX_CHECK_RE =
  /^(?:#{1,3}\s*)?(?:\u7b2c\s*[0-9\u4e00-\u9fa5]+\s*\u573a|\u573a(?:\u6b21)?\s*[0-9\-\u4e00-\u9fa5]+|Scene\s+\d+|(?:INT|EXT)\.\s+)/i;
const DIALOGUE_SPLIT_RE =
  /^([^:\uff1a\uff08()【\[<>#*\x60]{1,20}(?:\s*[\uff08(][^()\uff08\uff09]{1,28}[\uff09)])?)\s*[:\uff1a]\s*(.+)$/;
const CJK_CHAR_RE = /[\u3400-\u9fff]/;

function inferFallbackLabel(
  rawKey: string,
  t: (key: MessageKey, params?: Record<string, string | number>) => string,
): string {
  const lower = rawKey.toLowerCase();
  const numMatch = /(\d+)/.exec(rawKey);
  const num = numMatch ? String(Number.parseInt(numMatch[1]!, 10)) : "";
  if (lower.startsWith("scene") || lower.startsWith("loc")) {
    return t("drama.vfx.refFallback.scene", { num: num || "1" });
  }
  if (lower.startsWith("prop")) {
    return t("drama.vfx.refFallback.prop", { num: num || "1" });
  }
  return t("drama.vfx.refFallback.character", { num: num || "1" });
}

function trimTightCjkBoundaryLeft(s: string): string {
  if (!s) return s;
  if (s.endsWith(" ") && s.length >= 2 && CJK_CHAR_RE.test(s[s.length - 2]!)) {
    return s.slice(0, -1);
  }
  return s;
}

function trimTightCjkBoundaryRight(s: string): string {
  if (!s) return s;
  if (s.startsWith(" ") && s.length >= 2 && CJK_CHAR_RE.test(s[1]!)) {
    return s.slice(1);
  }
  return s;
}

export function DramaInlineAssetText({
  text,
  assets,
  isStreamingTail = false,
  className,
}: {
  text: string | null | undefined;
  assets: readonly DramaAssetLookupEntry[];
  isStreamingTail?: boolean;
  className?: string;
}): React.ReactElement | null {
  const t = useT();
  const lookup = useMemo(() => {
    const map = new Map<string, DramaAssetLookupEntry>();
    for (const a of assets) {
      const clean = a.key.replace(/^@/, "").trim();
      if (clean) {
        map.set(clean, a);
        map.set(clean.toLowerCase(), a);
      }
    }
    return map;
  }, [assets]);

  if (!text) return null;
  const source = isStreamingTail ? text.replace(PARTIAL_AT_TAIL_RE, "") : text;
  if (!source) return null;

  const rawParts: Array<
    | { type: "text"; value: string }
    | { type: "name"; key: string; label: string }
  > = [];
  let lastIdx = 0;
  AT_TOKEN_GLOBAL_RE.lastIndex = 0;
  let match = AT_TOKEN_GLOBAL_RE.exec(source);

  while (match !== null) {
    if (match.index > lastIdx) {
      rawParts.push({
        type: "text",
        value: source.slice(lastIdx, match.index),
      });
    }
    const rawKey = match[1]!;
    const found = lookup.get(rawKey) ?? lookup.get(rawKey.toLowerCase());
    const label = found?.name?.trim() || inferFallbackLabel(rawKey, t);
    rawParts.push({
      type: "name",
      key: `${match.index}-${rawKey}`,
      label,
    });
    lastIdx = match.index + match[0].length;
    match = AT_TOKEN_GLOBAL_RE.exec(source);
  }

  if (lastIdx < source.length) {
    rawParts.push({ type: "text", value: source.slice(lastIdx) });
  }

  for (let i = 0; i < rawParts.length; i++) {
    const cur = rawParts[i]!;
    if (cur.type === "name" && CJK_CHAR_RE.test(cur.label)) {
      const prev = rawParts[i - 1];
      if (prev && prev.type === "text") {
        prev.value = trimTightCjkBoundaryLeft(prev.value);
      }
      const next = rawParts[i + 1];
      if (next && next.type === "text") {
        next.value = trimTightCjkBoundaryRight(next.value);
        const escapedLabel = cur.label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        next.value = next.value.replace(
          new RegExp(`^[\\u4e0e\\u548c\\u53ca\\u3001]\\s*${escapedLabel}`),
          "",
        );
      }
    }
  }

  return (
    <span className={className}>
      {rawParts.map((part, idx) =>
        part.type === "text" ? (
          <React.Fragment key={`t-${idx}`}>{part.value}</React.Fragment>
        ) : (
          <span key={part.key} className="cw-drama-inline-name">
            {part.label}
          </span>
        ),
      )}
    </span>
  );
}

export interface VfxPipelineStep {
  id: number;
  label: string;
  isDone: boolean;
  isActive: boolean;
}

export interface DramaBreakdownStageProps {
  analyzing: boolean;
  vfxCompleting: boolean;
  vfxElapsedSec: number;
  aspectRatio: DramaAspectRatio;
  modelDisplayLabel: string;
  liveStage: string;
  hasAnchored: boolean;
  coveredSegmentIndex: number;
  totalSegments: number;
  receivedTokens: number;
  receivedChars: number;
  displaySegments: readonly DramaAnchoredSegmentPreview[];
  activeSegmentCursorIndex: number;
  liveAssets: readonly DramaStreamAssetPreview[];
  liveL3Segments: readonly DramaStreamL3SegmentPreview[];
  l4CompletedSegments: number;
  l4TotalSegments: number;
  liveShots: readonly DramaStreamShotPreview[];
  streamingPreview: DramaStreamLivePreview | null;
  physicalProgressPct: number | null;
  activeVfxStageLabel: string;
  liveTelemetryText: string;
  vfxStages: readonly VfxPipelineStep[];
  onCancel: () => void;
}

interface FlowParticle {
  leg: "in" | "out";
  t: number;
  speed: number;
  radius: number;
  alpha: number;
}

function evalCubicBezier(
  p0x: number,
  p0y: number,
  p1x: number,
  p1y: number,
  p2x: number,
  p2y: number,
  p3x: number,
  p3y: number,
  t: number,
): { x: number; y: number } {
  const u = 1 - t;
  const tt = t * t;
  const uu = u * u;
  const uuu = uu * u;
  const ttt = tt * t;
  return {
    x: uuu * p0x + 3 * uu * t * p1x + 3 * u * tt * p2x + ttt * p3x,
    y: uuu * p0y + 3 * uu * t * p1y + 3 * u * tt * p2y + ttt * p3y,
  };
}

export function DramaBreakdownStage({
  analyzing,
  vfxCompleting,
  liveStage,
  hasAnchored,
  coveredSegmentIndex,
  totalSegments,
  receivedTokens,
  receivedChars,
  displaySegments,
  activeSegmentCursorIndex,
  liveAssets,
  liveL3Segments,
  liveShots,
  streamingPreview,
  physicalProgressPct,
  onCancel,
}: DramaBreakdownStageProps): React.ReactElement {
  const t = useT();
  const stageRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const docScrollRef = useRef<HTMLDivElement | null>(null);
  const activeLineRef = useRef<HTMLDivElement | null>(null);
  const engineOrbRef = useRef<HTMLDivElement | null>(null);
  const anchorsZoneRef = useRef<HTMLDivElement | null>(null);
  const latestCardRef = useRef<HTMLElement | null>(null);
  const cardsScrollRef = useRef<HTMLDivElement | null>(null);

  const { coreAnchors, secondaryAssets } = useMemo(
    () => partitionStreamPreviewAssets(liveAssets),
    [liveAssets],
  );

  const sceneProgress = useMemo(() => {
    const headingIndices: number[] = [];
    displaySegments.forEach((seg, idx) => {
      if (
        seg.kind === "scene_heading" ||
        SCENE_PREFIX_CHECK_RE.test(seg.preview.trim())
      ) {
        headingIndices.push(idx);
      }
    });
    if (headingIndices.length === 0) {
      const distinctScenes = new Set(
        liveL3Segments.map((s) => s.sceneId).filter(Boolean),
      );
      const total = Math.max(1, distinctScenes.size);
      const cur = Math.min(total, Math.max(1, liveShots.length > 0 ? total : 1));
      return { current: cur, total };
    }
    const cursor =
      activeSegmentCursorIndex >= 0
        ? activeSegmentCursorIndex
        : Math.max(0, coveredSegmentIndex - 1);
    let current = 1;
    for (let i = 0; i < headingIndices.length; i++) {
      if (cursor >= headingIndices[i]!) {
        current = i + 1;
      }
    }
    if (vfxCompleting || liveStage === "verifying" || liveStage === "complete") {
      current = headingIndices.length;
    }
    return {
      current: Math.min(headingIndices.length, Math.max(1, current)),
      total: headingIndices.length,
    };
  }, [
    displaySegments,
    liveL3Segments,
    liveShots.length,
    activeSegmentCursorIndex,
    coveredSegmentIndex,
    vfxCompleting,
    liveStage,
  ]);

  const phaseHeading = useMemo(() => {
    if (vfxCompleting || liveStage === "complete") {
      return t("drama.flow.phase.done");
    }
    if (!hasAnchored || liveStage === "connecting") {
      return t("drama.flow.phase.connecting");
    }
    if (liveStage === "verifying") {
      return t("drama.flow.phase.verifying");
    }
    if (liveStage === "staging_shots" || liveStage === "repairing") {
      return t("drama.flow.phase.shots");
    }
    return t("drama.flow.phase.assets");
  }, [vfxCompleting, liveStage, hasAnchored, t]);

  const conciseSummaryText = useMemo(() => {
    if (liveShots.length === 0 && coreAnchors.length > 0) {
      return t("drama.flow.liveSummaryEarly", {
        anchors: coreAnchors.length,
      });
    }
    return t("drama.flow.liveSummary", {
      sceneCurrent: sceneProgress.current,
      sceneTotal: sceneProgress.total,
      anchors: coreAnchors.length,
      shots: liveShots.length,
    });
  }, [
    liveShots.length,
    coreAnchors.length,
    sceneProgress.current,
    sceneProgress.total,
    t,
  ]);

  const kineticRef = useRef({
    lastTokens: 0,
    lastChars: 0,
    lastItems: 0,
    energy: 0.25,
    isShotsPhase: false,
    completing: false,
  });

  useEffect(() => {
    const k = kineticRef.current;
    const itemCount = coreAnchors.length + liveShots.length;
    const tokenDelta = Math.max(0, receivedTokens - k.lastTokens);
    const charDelta = Math.max(0, receivedChars - k.lastChars);
    const itemDelta = Math.max(0, itemCount - k.lastItems);
    if (tokenDelta > 0 || charDelta > 0 || itemDelta > 0) {
      k.energy = Math.min(
        1,
        k.energy +
          Math.min(0.45, tokenDelta * 0.025 + charDelta * 0.004) +
          itemDelta * 0.28,
      );
    }
    k.lastTokens = receivedTokens;
    k.lastChars = receivedChars;
    k.lastItems = itemCount;
    k.isShotsPhase =
      liveStage === "staging_shots" ||
      liveStage === "verifying" ||
      liveShots.length > 0;
    k.completing = vfxCompleting;
  }, [
    receivedTokens,
    receivedChars,
    coreAnchors.length,
    liveShots.length,
    liveStage,
    vfxCompleting,
  ]);

  useEffect(() => {
    const wrap = docScrollRef.current;
    const row = activeLineRef.current;
    if (!wrap || !row || typeof wrap.scrollTo !== "function") return;
    const targetTop = Math.max(
      0,
      row.offsetTop - wrap.clientHeight * 0.42 + row.clientHeight * 0.5,
    );
    try {
      wrap.scrollTo({ top: targetTop, behavior: "smooth" });
    } catch {
      wrap.scrollTop = targetTop;
    }
  }, [activeSegmentCursorIndex, coveredSegmentIndex]);

  useEffect(() => {
    const scroller = cardsScrollRef.current;
    if (!scroller || liveShots.length === 0) return;
    const target = Math.max(0, scroller.scrollHeight - scroller.clientHeight);
    try {
      scroller.scrollTo({ top: target, behavior: "smooth" });
    } catch {
      scroller.scrollTop = target;
    }
  }, [liveShots.length]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const stageEl = stageRef.current;
    if (
      !canvas ||
      !stageEl ||
      typeof canvas.getContext !== "function" ||
      typeof globalThis.requestAnimationFrame !== "function"
    ) {
      return;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const particles: FlowParticle[] = Array.from({ length: 14 }, (_, idx) => ({
      leg: idx < 7 ? "in" : "out",
      t: (idx % 7) / 7,
      speed: 0.22 + (idx % 4) * 0.045,
      radius: 1.5 + (idx % 3) * 0.55,
      alpha: 0.35 + (idx % 4) * 0.14,
    }));

    let rafId = 0;
    let prevTs =
      typeof performance !== "undefined" ? performance.now() : Date.now();

    const frame = (nowTs: number) => {
      const dt = Math.min(0.05, Math.max(0.001, (nowTs - prevTs) / 1000));
      prevTs = nowTs;

      const stageRect =
        typeof stageEl.getBoundingClientRect === "function"
          ? stageEl.getBoundingClientRect()
          : { left: 0, top: 0, width: 1280, height: 720 };
      const w = Math.max(320, Math.round(stageRect.width || 1280));
      const h = Math.max(260, Math.round(stageRect.height || 720));
      const dpr = Math.min(2, globalThis.devicePixelRatio || 1);

      if (
        canvas.width !== Math.round(w * dpr) ||
        canvas.height !== Math.round(h * dpr)
      ) {
        canvas.width = Math.round(w * dpr);
        canvas.height = Math.round(h * dpr);
      }

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      const isLight =
        typeof document !== "undefined" &&
        document.documentElement?.getAttribute?.("data-theme") === "light";

      const k = kineticRef.current;
      k.energy = Math.max(k.completing ? 0.08 : 0.18, k.energy - dt * 0.55);

      let leftX = w * 0.345;
      let leftY = h * 0.46;
      const lineEl = activeLineRef.current ?? docScrollRef.current;
      if (lineEl && typeof lineEl.getBoundingClientRect === "function") {
        const lr = lineEl.getBoundingClientRect();
        const docRect =
          docScrollRef.current &&
          typeof docScrollRef.current.getBoundingClientRect === "function"
            ? docScrollRef.current.getBoundingClientRect()
            : lr;
        if (lr.width > 0) {
          leftX = docRect.right - stageRect.left;
          const rawY = lr.top - stageRect.top + lr.height * 0.5;
          leftY = Math.max(
            docRect.top - stageRect.top + 20,
            Math.min(docRect.bottom - stageRect.top - 20, rawY),
          );
        }
      }

      let centerX = w * 0.47;
      let centerY = h * 0.44;
      let orbRadius = 66;
      if (
        engineOrbRef.current &&
        typeof engineOrbRef.current.getBoundingClientRect === "function"
      ) {
        const er = engineOrbRef.current.getBoundingClientRect();
        if (er.width > 0) {
          centerX = er.left - stageRect.left + er.width * 0.5;
          centerY = er.top - stageRect.top + er.height * 0.5;
          orbRadius = er.width * 0.48;
        }
      }

      let rightX = w * 0.595;
      let rightY = h * 0.48;
      const targetEl = k.isShotsPhase
        ? (latestCardRef.current ?? cardsScrollRef.current)
        : (anchorsZoneRef.current ?? cardsScrollRef.current);
      if (targetEl && typeof targetEl.getBoundingClientRect === "function") {
        const rr = targetEl.getBoundingClientRect();
        const paneRect =
          cardsScrollRef.current &&
          typeof cardsScrollRef.current.getBoundingClientRect === "function"
            ? cardsScrollRef.current.getBoundingClientRect()
            : rr;
        if (rr.width > 0) {
          rightX = paneRect.left - stageRect.left;
          const rawRy = rr.top - stageRect.top + Math.min(44, rr.height * 0.5);
          rightY = Math.max(64, Math.min(h - 48, rawRy));
        }
      }

      const inEndX = centerX - orbRadius;
      const inEndY = centerY;
      const inSpan = Math.max(40, (inEndX - leftX) * 0.52);

      const outStartX = centerX + orbRadius;
      const outStartY = centerY;
      const outSpan = Math.max(40, (rightX - outStartX) * 0.52);

      const strokeColor = isLight
        ? `rgba(15, 23, 42, ${(0.08 + k.energy * 0.1).toFixed(3)})`
        : `rgba(226, 232, 240, ${(0.1 + k.energy * 0.14).toFixed(3)})`;
      const glowStroke = isLight
        ? `rgba(2, 132, 199, ${(0.08 + k.energy * 0.16).toFixed(3)})`
        : `rgba(186, 230, 253, ${(0.08 + k.energy * 0.18).toFixed(3)})`;

      ctx.save();
      ctx.beginPath();
      ctx.moveTo(leftX, leftY);
      ctx.bezierCurveTo(
        leftX + inSpan,
        leftY,
        inEndX - inSpan,
        inEndY,
        inEndX,
        inEndY,
      );
      ctx.lineWidth = 3;
      ctx.strokeStyle = glowStroke;
      ctx.stroke();
      ctx.lineWidth = 1.15;
      ctx.strokeStyle = strokeColor;
      ctx.stroke();

      ctx.beginPath();
      ctx.moveTo(outStartX, outStartY);
      ctx.bezierCurveTo(
        outStartX + outSpan,
        outStartY,
        rightX - outSpan,
        rightY,
        rightX,
        rightY,
      );
      ctx.lineWidth = 3;
      ctx.strokeStyle = glowStroke;
      ctx.stroke();
      ctx.lineWidth = 1.15;
      ctx.strokeStyle = strokeColor;
      ctx.stroke();

      const drawEndpointDot = (px: number, py: number) => {
        ctx.beginPath();
        ctx.arc(px, py, 3, 0, Math.PI * 2);
        ctx.fillStyle = isLight
          ? "rgba(2, 132, 199, 0.55)"
          : "rgba(226, 232, 240, 0.72)";
        ctx.fill();
      };
      drawEndpointDot(leftX, leftY);
      drawEndpointDot(rightX, rightY);

      const speedScale = 0.55 + k.energy * 1.35;
      for (const p of particles) {
        p.t += dt * p.speed * speedScale;
        if (p.t > 1) p.t -= 1;
        const pos =
          p.leg === "in"
            ? evalCubicBezier(
                leftX,
                leftY,
                leftX + inSpan,
                leftY,
                inEndX - inSpan,
                inEndY,
                inEndX,
                inEndY,
                p.t,
              )
            : evalCubicBezier(
                outStartX,
                outStartY,
                outStartX + outSpan,
                outStartY,
                rightX - outSpan,
                rightY,
                rightX,
                rightY,
                p.t,
              );

        const edgeFade = Math.sin(p.t * Math.PI);
        const alpha = p.alpha * edgeFade * (0.45 + k.energy * 0.55);
        if (alpha <= 0.02) continue;

        const halo = ctx.createRadialGradient(
          pos.x,
          pos.y,
          0,
          pos.x,
          pos.y,
          p.radius * 4,
        );
        if (isLight) {
          halo.addColorStop(0, `rgba(2, 132, 199, ${(alpha * 0.85).toFixed(3)})`);
          halo.addColorStop(1, "rgba(2, 132, 199, 0)");
        } else {
          halo.addColorStop(
            0,
            `rgba(226, 232, 240, ${(alpha * 0.95).toFixed(3)})`,
          );
          halo.addColorStop(
            0.5,
            `rgba(125, 211, 252, ${(alpha * 0.35).toFixed(3)})`,
          );
          halo.addColorStop(1, "rgba(125, 211, 252, 0)");
        }
        ctx.fillStyle = halo;
        ctx.beginPath();
        ctx.arc(pos.x, pos.y, p.radius * 4, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = isLight
          ? `rgba(15, 23, 42, ${(alpha * 0.7).toFixed(3)})`
          : `rgba(248, 250, 252, ${Math.min(1, alpha * 1.1).toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(pos.x, pos.y, p.radius, 0, Math.PI * 2);
        ctx.fill();
      }

      ctx.restore();
      rafId = globalThis.requestAnimationFrame(frame);
    };

    rafId = globalThis.requestAnimationFrame(frame);
    return () => {
      if (typeof globalThis.cancelAnimationFrame === "function") {
        globalThis.cancelAnimationFrame(rafId);
      }
    };
  }, []);

  const showShimmerCard = analyzing && !vfxCompleting;
  const shotPreview =
    streamingPreview?.kind === "shot" ? streamingPreview : null;

  return (
    <div
      ref={stageRef}
      className={`cw-flow-stage${vfxCompleting ? " is-complete" : ""}`}
      data-testid="drama-vfx-stage"
    >
      <canvas
        ref={canvasRef}
        className="cw-flow-bezier-canvas"
        aria-hidden="true"
      />

      <div className="cw-flow-columns">

        <section className="cw-flow-col cw-flow-col-script">
          <header className="cw-flow-col-head">
            <span className="cw-flow-col-title">
              {t("drama.flow.scriptTitle")}
            </span>
            {totalSegments > 0 && (
              <span className="cw-flow-col-meta">
                {t("drama.flow.scriptProgress", {
                  covered: Math.min(totalSegments, coveredSegmentIndex),
                  total: totalSegments,
                })}
              </span>
            )}
          </header>

          <div ref={docScrollRef} className="cw-flow-doc-sheet">
            <div className="cw-flow-doc-content">
              {displaySegments.map((seg, idx) => {
                const isRead =
                  vfxCompleting ||
                  liveStage === "verifying" ||
                  liveStage === "complete" ||
                  (hasAnchored && idx < coveredSegmentIndex);
                const isActive =
                  !vfxCompleting &&
                  hasAnchored &&
                  idx === activeSegmentCursorIndex;
                const rawLine = seg.preview.trim();
                const isScene =
                  seg.kind === "scene_heading" ||
                  SCENE_PREFIX_CHECK_RE.test(rawLine);
                const isTitle = seg.kind === "title" || /^#\s+/.test(rawLine);
                const dlgMatch =
                  !isScene && !isTitle ? DIALOGUE_SPLIT_RE.exec(rawLine) : null;
                const cleanAction = rawLine.replace(/^[△▲]\s*/, "");

                return (
                  <div
                    key={seg.id}
                    ref={isActive ? activeLineRef : undefined}
                    data-segment-id={seg.id}
                    data-active-cursor={isActive ? "true" : undefined}
                    className={`cw-flow-doc-line${isTitle ? " is-title" : ""}${isScene ? " is-scene" : ""}${dlgMatch ? " is-dialogue" : ""}${isRead ? " is-read" : ""}${isActive ? " is-active" : ""}${!isRead && !isActive && hasAnchored ? " is-unread" : ""}`}
                  >
                    {isTitle ? (
                      <strong className="cw-flow-doc-h1">
                        {rawLine.replace(/^#+\s*/, "")}
                      </strong>
                    ) : isScene ? (
                      <strong className="cw-flow-doc-scene">
                        {rawLine.replace(/^#+\s*/, "")}
                      </strong>
                    ) : dlgMatch ? (
                      <>
                        <span className="cw-flow-doc-speaker">
                          {dlgMatch[1]}：
                        </span>
                        <span className="cw-flow-doc-speech">
                          {dlgMatch[2]}
                        </span>
                      </>
                    ) : (
                      <span className="cw-flow-doc-prose">{cleanAction}</span>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        <section className="cw-flow-col cw-flow-col-engine">
          <div className="cw-flow-engine-center">
            <div
              ref={engineOrbRef}
              className={`cw-flow-engine-orb${analyzing && !vfxCompleting ? " is-streaming" : ""}`}
              aria-hidden="true"
            >
              <span className="cw-flow-orb-halo" />
              <span className="cw-flow-orb-ring cw-flow-orb-ring-outer" />
              <span className="cw-flow-orb-ring cw-flow-orb-ring-mid" />
              <span className="cw-flow-orb-arc cw-flow-orb-arc-a" />
              <span className="cw-flow-orb-arc cw-flow-orb-arc-b" />
              <span className="cw-flow-orb-core">
                <CanvasIcon
                  name={vfxCompleting ? "check" : "sparkle"}
                  size={20}
                />
              </span>
            </div>

            <div className="cw-flow-engine-status">
              <div className="cw-flow-phase-row">
                <h3 className="cw-flow-phase-title">{phaseHeading}</h3>
                {physicalProgressPct !== null && (
                  <span
                    className="cw-flow-phase-pct"
                    data-testid="drama-live-pct"
                  >
                    {physicalProgressPct}%
                  </span>
                )}
              </div>

              <div
                className={`cw-flow-progress-track${physicalProgressPct === null ? " is-indeterminate" : ""}`}
                role="progressbar"
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={physicalProgressPct ?? undefined}
              >
                <div
                  className="cw-flow-progress-fill"
                  style={
                    physicalProgressPct !== null
                      ? { width: `${physicalProgressPct}%` }
                      : undefined
                  }
                />
              </div>

              <p
                className="cw-flow-live-counts"
                data-testid="drama-live-telemetry"
              >
                {conciseSummaryText}
              </p>

              {!vfxCompleting && (
                <button
                  type="button"
                  className="cw-flow-cancel-btn"
                  onClick={onCancel}
                >
                  {t("common.cancel")}
                </button>
              )}
            </div>
          </div>
        </section>

        <section className="cw-flow-col cw-flow-col-cards">
          <div ref={cardsScrollRef} className="cw-flow-cards-scroll">

            {coreAnchors.length > 0 && (
              <div
                ref={anchorsZoneRef}
                className="cw-flow-anchors-block"
                data-testid="drama-live-assets"
              >
                <div className="cw-flow-section-head">
                  <span className="cw-flow-section-title">
                    {t("drama.flow.anchorsHeading")}
                  </span>
                  <span className="cw-flow-section-count">
                    {coreAnchors.length}
                  </span>
                </div>

                <div className="cw-flow-anchors-grid">
                  {coreAnchors.map((asset) => (
                    <div
                      key={asset.key}
                      className={`cw-flow-anchor-card is-${asset.kind}`}
                    >
                      <span className="cw-flow-anchor-icon">
                        <CanvasIcon
                          name={
                            asset.kind === "character" ? "subject" : "image"
                          }
                          size={13}
                        />
                      </span>
                      <div className="cw-flow-anchor-copy">
                        <span className="cw-flow-anchor-name">
                          {asset.name}
                        </span>
                        <small className="cw-flow-anchor-kind">
                          {t(`drama.assets.kind.${asset.kind}` as MessageKey)}
                        </small>
                      </div>
                    </div>
                  ))}
                </div>

                {secondaryAssets.length > 0 && (
                  <p className="cw-flow-secondary-note">
                    {t("drama.flow.secondaryFoldedNote", {
                      count: secondaryAssets.length,
                    })}
                  </p>
                )}
              </div>
            )}

            <div className="cw-flow-shots-block">
              <div className="cw-flow-section-head">
                <span className="cw-flow-section-title">
                  {t("drama.flow.shotsHeading")}
                </span>
                {liveShots.length > 0 && (
                  <span className="cw-flow-section-count">
                    {liveShots.length}
                  </span>
                )}
              </div>

              {liveShots.length === 0 && !showShimmerCard ? null : (
                <div className="cw-flow-shots-list">
                  {liveShots.map((shot, idx) => {
                    const isLatest =
                      idx === liveShots.length - 1 && !showShimmerCard;
                    const durSec = Math.max(
                      1,
                      Math.round((shot.durationMs ?? 5000) / 1000),
                    );
                    const framingShort = shot.shotSizeAndAngle
                      ? shot.shotSizeAndAngle.split(/[·・]/)[0]!.trim()
                      : null;

                    return (
                      <article
                        key={`${shot.number}-${idx}`}
                        ref={
                          isLatest
                            ? (el) => {
                                latestCardRef.current = el;
                              }
                            : undefined
                        }
                        className="cw-flow-shot-card"
                        data-testid="drama-live-shot-card"
                      >
                        <div className="cw-flow-shot-meta">
                          <strong className="cw-flow-shot-num">
                            {t("drama.flow.shotTitle", { num: shot.number })}
                          </strong>
                          <span className="cw-flow-shot-dot">·</span>
                          <span>{durSec}s</span>
                          {framingShort && (
                            <>
                              <span className="cw-flow-shot-dot">·</span>
                              <span>{framingShort}</span>
                            </>
                          )}
                          {shot.sceneTitle && (
                            <span className="cw-flow-shot-scene">
                              {shot.sceneTitle}
                            </span>
                          )}
                        </div>

                        <p className="cw-flow-shot-body">
                          <DramaInlineAssetText
                            text={shot.visualSnippet}
                            assets={liveAssets}
                          />
                        </p>

                        {shot.dialogueSnippet && (
                          <p className="cw-flow-shot-dialogue">
                            <DramaInlineAssetText
                              text={shot.dialogueSnippet}
                              assets={liveAssets}
                            />
                          </p>
                        )}
                      </article>
                    );
                  })}

                  {showShimmerCard && (
                    <article
                      ref={(el) => {
                        latestCardRef.current = el;
                      }}
                      className="cw-flow-shot-card is-streaming-shimmer"
                      data-testid="drama-live-developing-card"
                    >
                      {shotPreview &&
                      (shotPreview.visualText ||
                        shotPreview.dialogueText ||
                        shotPreview.number) ? (
                        <>
                          <div className="cw-flow-shot-meta">
                            <strong className="cw-flow-shot-num">
                              {shotPreview.number
                                ? t("drama.flow.shotTitle", {
                                    num: shotPreview.number,
                                  })
                                : t("drama.flow.streamingCardHint")}
                            </strong>
                            {shotPreview.shotSizeAndAngle && (
                              <>
                                <span className="cw-flow-shot-dot">·</span>
                                <span>
                                  {
                                    shotPreview.shotSizeAndAngle
                                      .split(/[·・]/)[0]!
                                      .trim()
                                  }
                                </span>
                              </>
                            )}
                          </div>
                          {shotPreview.visualText ? (
                            <p className="cw-flow-shot-body">
                              <DramaInlineAssetText
                                text={shotPreview.visualText}
                                assets={liveAssets}
                                isStreamingTail
                              />
                            </p>
                          ) : (
                            <div className="cw-flow-skeleton-lines">
                              <span className="cw-flow-skeleton-bar is-wide" />
                            </div>
                          )}
                          {shotPreview.dialogueText && (
                            <p className="cw-flow-shot-dialogue">
                              <DramaInlineAssetText
                                text={shotPreview.dialogueText}
                                assets={liveAssets}
                                isStreamingTail
                              />
                            </p>
                          )}
                        </>
                      ) : (
                        <>
                          <p
                            className="cw-flow-waiting-copy"
                            data-testid={
                              liveShots.length === 0
                                ? "drama-live-reel-waiting"
                                : undefined
                            }
                          >
                            {coreAnchors.length === 0 && liveShots.length === 0
                              ? t("drama.flow.waitingFirstCard")
                              : t("drama.flow.streamingCardHint")}
                          </p>
                          <div className="cw-flow-skeleton-lines">
                            <span className="cw-flow-skeleton-bar is-wide" />
                            <span className="cw-flow-skeleton-bar is-mid" />
                          </div>
                        </>
                      )}
                    </article>
                  )}
                </div>
              )}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
