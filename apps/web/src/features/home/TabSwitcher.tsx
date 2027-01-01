import { useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useT } from "../../i18n/I18nProvider";
import { CanvasIcon } from "../canvas/CanvasIcon";
import { matchesProjectName, normalizeProjectName, projectDisplayName } from "../canvas/projectDisplayName";
import { useOpenTabs } from "./projectSession";
import "./TabSwitcher.css";

interface Props {
  activeId?: string;
  disabled: boolean;
  onSelect: (id: string) => void;
}

export function TabSwitcher({ activeId, disabled, onSelect }: Props) {
  const t = useT();
  const { tabs } = useOpenTabs();
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [highlight, setHighlight] = useState(0);

  const recent = useMemo(() => {
    const counts = new Map<string, number>();
    const entries = tabs.map((tab, index) => {
      const name = projectDisplayName(t, tab.name, tab.defaultNameIndex);
      counts.set(name, (counts.get(name) ?? 0) + 1);
      return { id: tab.id, name, index, unavailable: tab.unavailable, visit: tab.visit ?? 0 };
    });
    entries.sort((a, b) => b.visit - a.visit || b.index - a.index);
    const previous = activeId ? entries.find(entry => entry.id !== activeId && !entry.unavailable) : undefined;
    return { entries, counts, previous };
  }, [tabs, activeId, t]);

  const { previous } = recent;
  const needle = normalizeProjectName(query);
  const matches = useMemo(() => {
    if (needle) return recent.entries.filter(entry => matchesProjectName(entry.name, needle));
    return previous ? [previous, ...recent.entries.filter(entry => entry !== previous)] : recent.entries;
  }, [recent, needle, previous]);
  const selected = matches[highlight] ?? matches[0];

  useLayoutEffect(() => {
    const popup = panel.current;
    const button = trigger.current;
    if (!open || !popup || !button) return;
    if (disabled) return popup.hidePopover();
    const position = () => {
      const { bottom, right } = button.getBoundingClientRect();
      popup.style.top = `${bottom + 9}px`;
      popup.style.right = `${Math.max(10, Math.min(innerWidth - right, innerWidth - popup.offsetWidth - 10))}px`;
    };
    position();
    popup.querySelector("input")?.focus();
    window.addEventListener("resize", position);
    return () => window.removeEventListener("resize", position);
  }, [open, disabled]);

  useLayoutEffect(() => {
    if (open) panel.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  }, [open, selected?.id, query]);

  if (tabs.length < 2) return null;

  function choose(target: string) {
    panel.current?.hidePopover();
    if (!disabled && target !== activeId) onSelect(target);
  }

  function navigate(event: KeyboardEvent) {
    event.stopPropagation();
    if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) return;
    if (event.key === "Escape" || event.key === "Tab") {
      if (event.key === "Escape") event.preventDefault();
      panel.current?.hidePopover();
      trigger.current?.focus();
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (selected && !event.repeat) choose(selected.id);
    } else if (matches.length && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      setHighlight((highlight + delta + matches.length) % matches.length);
    }
  }

  const back = previous && t("home.backToProject", { name: previous.name });
  return (
    <div className="od-tab-actions">
      {previous && (
        <button type="button" className="od-tab-back" title={back} aria-label={back}
          disabled={disabled} onClick={() => choose(previous.id)}>
          <CanvasIcon name="swapHorizontal" size={16} />
          <span>{t("home.backToTab")}</span><strong>{previous.name}</strong>
        </button>
      )}
      <button type="button" className="od-tab-search" ref={trigger} popoverTarget={id}
        title={t("home.tabQuery")} aria-expanded={open} aria-haspopup="dialog" disabled={disabled}>
        <CanvasIcon name="search" size={15} /><span>{t("home.searchTabs")}</span><b>{tabs.length}</b>
      </button>
      <div className="od-tab-picker" ref={panel} id={id} popover="auto" role="dialog"
        aria-label={t("home.searchTabs")} onKeyDown={navigate}
        onToggle={event => {
          setOpen(event.newState === "open");
          setQuery("");
          setHighlight(0);
        }}>
        {open && <>
          <label>
            <CanvasIcon name="search" size={18} />
            <input role="combobox" aria-expanded="true" aria-autocomplete="list" autoComplete="off"
              aria-controls={id + "-tabs"} aria-label={t("home.tabQuery")} placeholder={t("home.tabQuery")}
              aria-activedescendant={selected ? id + selected.id : undefined}
              value={query} onChange={event => { setQuery(event.target.value); setHighlight(0); }} />
          </label>
          <div className="od-tab-caption">
            {t(needle ? "home.tabMatches" : "home.recentTabs")}
            <span role="status">{matches.length} / {tabs.length}</span>
          </div>
          <div role="listbox" aria-label={t("home.openTabs")} id={id + "-tabs"}>
            {matches.map((item, index) => (
              <div key={item.id} role="option" id={id + item.id}
                title={item.unavailable ? t("home.retryTab", { name: item.name }) : item.name}
                aria-selected={selected?.id === item.id}
                onMouseDown={event => event.preventDefault()}
                onMouseMove={() => setHighlight(index)}
                onClick={() => choose(item.id)}>
                <CanvasIcon name={item.unavailable ? "refresh" : "timeline"} size={16} />
                <span>{item.name}</span>
                {recent.counts.get(item.name)! > 1 && <small>{t("home.tabNumber", { index: item.index + 1 })}</small>}
                {item.unavailable ? <small>{t("common.retry")}</small> :
                  item.id === activeId ? <small>{t("home.currentTab")}</small> :
                  item.id === previous?.id && <small>{t("home.previousTab")}</small>}
              </div>
            ))}
          </div>
          {!matches.length && <p role="status">{t("home.noMatchingTabs")}</p>}
        </>}
      </div>
    </div>
  );
}
