import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import { useI18n } from "../../i18n/I18nProvider.tsx";
import type { LocalStageDocument } from "./stageDocument.ts";

/** Space between the chooser and the `+` it opens from. */
const ANCHOR_GAP = 6;
/** Longer camera lists scroll inside the chooser instead of covering the stage. */
const MAX_HEIGHT = 260;
/** The chooser never touches the viewport edge, however short the window is. */
const VIEWPORT_MARGIN = 8;

export interface StageStoryboardChooserProps {
  /** The element id the `+` names through `aria-controls` while the chooser is open. */
  id: string;
  /** The `+` the chooser is anchored to. */
  anchor: RefObject<HTMLElement | null>;
  /** Every existing camera, in stored order. One selection reports one of them. */
  cameras: LocalStageDocument["cameras"];
  onSelect: (cameraId: string) => void;
  onClose: () => void;
}

interface Placement {
  left: number;
  bottom: number;
  maxHeight: number;
}

/**
 * Single-selection list of the stage's cameras, opened above the timeline's `+`.
 *
 * It is view state only: choosing a camera reports it to the caller, which appends
 * it through the shared command. The list closes after one choice, on Escape, on a
 * pointer-down outside, or when the caller's `+` is pressed again. It sits in fixed
 * viewport coordinates, so the scrolling track surface neither clips nor scrolls it.
 */
export function StageStoryboardChooser({
  id,
  anchor,
  cameras,
  onSelect,
  onClose,
}: StageStoryboardChooserProps) {
  const { t } = useI18n();
  const root = useRef<HTMLDivElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [placement, setPlacement] = useState<Placement | null>(null);
  const close = useRef(onClose);
  close.current = onClose;

  // Above the anchor with the left edges aligned and a small gap. The timeline can
  // be resized and scrolled while the chooser is open, so the anchor is measured again.
  useLayoutEffect(() => {
    const measure = () => {
      const bounds = anchor.current?.getBoundingClientRect();
      if (!bounds) return;
      setPlacement({
        left: bounds.left,
        bottom: window.innerHeight - bounds.top + ANCHOR_GAP,
        maxHeight: Math.min(
          MAX_HEIGHT,
          Math.max(ANCHOR_GAP, bounds.top - ANCHOR_GAP - VIEWPORT_MARGIN),
        ),
      });
    };
    measure();
    window.addEventListener("resize", measure);
    // Scroll events do not bubble; the capture phase still sees every scroll container.
    window.addEventListener("scroll", measure, true);
    return () => {
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [anchor]);

  useEffect(() => {
    const previous =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    search.current?.focus();
    const outside = (event: PointerEvent) => {
      const target = event.target;
      // A press on the anchor is the caller's toggle, not a dismissal.
      if (
        target instanceof Node &&
        (root.current?.contains(target) || anchor.current?.contains(target))
      )
        return;
      close.current();
    };
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("pointerdown", outside);
      if (previous?.isConnected) previous.focus();
    };
  }, [anchor]);

  const needle = query.trim().toLocaleLowerCase();
  const visible = cameras.filter(
    (camera) => !needle || camera.name.toLocaleLowerCase().includes(needle),
  );
  return (
    <div
      ref={root}
      id={id}
      className="cw-stage-storyboard-chooser"
      role="dialog"
      aria-label={t("editors.stage.ui.storyboardChooser")}
      style={
        placement
          ? {
              left: placement.left,
              bottom: placement.bottom,
              maxHeight: placement.maxHeight,
            }
          : { visibility: "hidden" }
      }
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.preventDefault();
        event.stopPropagation();
        close.current();
      }}
    >
      <input
        ref={search}
        className="cw-stage-storyboard-search"
        type="text"
        role="searchbox"
        aria-label={t("editors.stage.ui.storyboardSearch")}
        placeholder={t("editors.stage.ui.storyboardSearch")}
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <div className="cw-stage-storyboard-options">
        {visible.map((camera) => (
          <button
            key={camera.id}
            className="cw-stage-storyboard-option"
            type="button"
            onClick={() => onSelect(camera.id)}
          >
            {camera.name}
          </button>
        ))}
        {!visible.length && (
          <p className="cw-stage-storyboard-empty">
            {t("editors.stage.ui.storyboardSearchEmpty")}
          </p>
        )}
      </div>
    </div>
  );
}
