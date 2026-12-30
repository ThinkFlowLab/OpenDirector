import { useEffect, useRef } from "react";
import { cycleTabFocus, EDITOR_FOCUS_SELECTOR } from "../canvas/cycleTabFocus";
import { layoutCssVariables, type DirectorStageLayout } from "./directorStageLayout";
import type { DirectorStagePreviewMode } from "./directorStageViewState";

function dialogKeys(onEscape: () => void, selector?: string) {
  return (event: React.KeyboardEvent<HTMLDivElement>) => {
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      onEscape();
    } else {
      cycleTabFocus(event, event.currentTarget, selector);
    }
  };
}

export function StageDialog({ label, close, className = "cw-stage-lightbox", children }: {
  label: string;
  close: () => void;
  className?: string;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    const frame = requestAnimationFrame(() => {
      const root = ref.current;
      (root?.querySelector<HTMLElement>(EDITOR_FOCUS_SELECTOR) ?? root)?.focus();
    });
    return () => {
      cancelAnimationFrame(frame);
      if (previous instanceof HTMLElement && previous.isConnected) previous.focus();
    };
  }, []);
  return (
    <div
      ref={ref} className={className} role="dialog" aria-modal="true"
      aria-label={label} tabIndex={-1} onKeyDown={dialogKeys(close)}
    >
      {children}
    </div>
  );
}

type Props = {
  consoleRef: React.RefObject<HTMLDivElement | null>;
  consoleId: string;
  viewfinder: boolean;
  previewMode: DirectorStagePreviewMode;
  outputSize: { width: number; height: number };
  stageLayout: DirectorStageLayout;
  viewMenu: boolean;
  setViewMenu: (open: boolean) => void;
  onEscape: () => void;
  requestClose: () => void;
  rendering: boolean;
  children: React.ReactNode;
};
export function StageShell({
  consoleRef, consoleId, viewfinder, previewMode, outputSize,
  stageLayout, viewMenu, setViewMenu, onEscape, requestClose,
  rendering, children,
}: Props) {
  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    consoleRef.current?.focus();
    return () => {
      document.body.style.overflow = overflow;
      if (previous?.isConnected) previous.focus();
    };
  }, [consoleRef]);
  return (
    <div
      className="cw-domain-overlay"
      onPointerDown={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
    >
      <div
        ref={consoleRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={consoleId}
        tabIndex={-1}
        className={`cw-stage-console${viewfinder ? " is-viewfinder" : ""}`}
        data-preview-mode={previewMode}
        style={
          {
            "--stage-aspect": String(outputSize.width / outputSize.height),
            ...layoutCssVariables(stageLayout),
          } as React.CSSProperties
        }
        onPointerDown={(event) => {
          if (!viewMenu) return;
          const target = event.target;
          if (target instanceof Element && target.closest(".cw-stage-view-settings-anchor")) return;
          setViewMenu(false);
        }}
        onKeyDown={dialogKeys(onEscape, rendering ? ".cw-render-status button" : undefined)}
      >
        {children}
      </div>
    </div>
  );
}
