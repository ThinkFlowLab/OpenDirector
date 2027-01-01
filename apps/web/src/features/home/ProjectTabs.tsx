import { useLayoutEffect, useRef, useState, type KeyboardEvent } from "react";
import { useT } from "../../i18n/I18nProvider";
import { CanvasIcon } from "../canvas/CanvasIcon";
import { projectDisplayName } from "../canvas/projectDisplayName";
import type { ProjectTab } from "./projectSession";
import "./ProjectTabs.css";

interface ProjectTabsProps {
  tabs: ProjectTab[];
  activeId?: string;
  disabled: boolean;
  onSelect: (id: string) => void;
  onClose: (id: string) => void;
}

export function ProjectTabs({ tabs, activeId, disabled, onSelect, onClose }: ProjectTabsProps) {
  const t = useT();
  const list = useRef<HTMLDivElement>(null);
  const [left, setLeft] = useState(false);
  const [right, setRight] = useState(false);

  useLayoutEffect(() => {
    const viewport = list.current;
    if (!viewport) return;
    const content = viewport.firstElementChild!;
    const measure = () => {
      const overflow = content.scrollWidth > viewport.parentElement!.clientWidth;
      setLeft(overflow && viewport.scrollLeft > .5);
      setRight(overflow && viewport.scrollWidth - viewport.clientWidth - viewport.scrollLeft > .5);
    };
    const reveal = () => {
      content.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest", inline: "nearest" });
      measure();
    };
    reveal();
    const observer = new ResizeObserver(reveal);
    observer.observe(viewport);
    observer.observe(content);
    viewport.addEventListener("scroll", measure);
    return () => {
      observer.disconnect();
      viewport.removeEventListener("scroll", measure);
    };
  }, [activeId, tabs.length]);

  if (!tabs.length) return null;

  function navigate(event: KeyboardEvent, index: number) {
    if (disabled || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey || event.nativeEvent.isComposing) return;
    const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: -1 }[event.key];
    if (next === undefined && event.key !== "Delete") return;
    event.preventDefault();
    event.stopPropagation();
    const buttons = [...list.current!.querySelectorAll<HTMLButtonElement>(".od-project-tab-open")];
    if (next !== undefined) buttons.at(next % buttons.length)?.focus();
    else if (!event.repeat) {
      (buttons[index + 1] ?? buttons[index - 1])?.focus();
      onClose(tabs[index].id);
    }
  }

  function scrollButton(previous: boolean) {
    if (!left && !right) return null;
    const label = t(previous ? "home.scrollTabsLeft" : "home.scrollTabsRight");
    return (
      <button type="button" className="od-project-tab-scroll" aria-label={label} title={label}
        disabled={disabled || !(previous ? left : right)} onClick={() => {
          const viewport = list.current!;
          viewport.scrollBy({ left: (previous ? -1 : 1) * viewport.clientWidth });
        }}>
        <CanvasIcon name={previous ? "chevronLeft" : "chevronRight"} size={15} />
      </button>
    );
  }

  return (
    <nav className="od-project-tabs" aria-label={t("home.openTabs")}
      onKeyDown={event => { if (event.key === " ") event.stopPropagation(); }}>
      {scrollButton(true)}
      <div className="od-project-tab-list" ref={list}>
        <div className="od-project-tab-track">
          {tabs.map((tab, index) => {
            const name = projectDisplayName(t, tab.name, tab.defaultNameIndex);
            const label = tab.unavailable ? t("home.retryTab", { name }) : name;
            const close = t("home.closeTab", { name });
            return (
              <div className="od-project-tab-item" data-tab-id={tab.id} key={tab.id} onKeyDown={event => navigate(event, index)}>
                <button type="button" className="od-project-tab-open" title={label} aria-label={label} disabled={disabled}
                  tabIndex={(activeId ?? tabs[0].id) === tab.id ? 0 : -1}
                  aria-current={activeId === tab.id ? "page" : undefined} onClick={() => onSelect(tab.id)}>
                  <CanvasIcon name={tab.unavailable ? "refresh" : "timeline"} size={15} /><span>{name}</span>
                </button>
                <button type="button" className="od-project-tab-close" disabled={disabled}
                  tabIndex={-1} aria-label={close} title={close} aria-keyshortcuts="Delete" onClick={() => onClose(tab.id)}>
                  <CanvasIcon name="close" size={14} />
                </button>
              </div>
            );
          })}
        </div>
      </div>
      {scrollButton(false)}
    </nav>
  );
}
