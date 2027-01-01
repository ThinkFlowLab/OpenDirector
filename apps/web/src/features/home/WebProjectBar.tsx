import { useLayoutEffect } from "react";
import { useTabCatalog } from "./useTabCatalog";
import { useT } from "../../i18n/I18nProvider";
import { CanvasIcon } from "../canvas/CanvasIcon";
import { HomeIcon } from "./HomeIcon";
import { TabSwitcher } from "./TabSwitcher";
import { ProjectTabs } from "./ProjectTabs";
import { useOpenTabs, type ProjectTab } from "./projectSession";

type Props = {
  active: ProjectTab;
  disabled: boolean;
  onHome: (close?: boolean) => void;
  onSelect: (id: string) => Promise<boolean>;
  onBlank: () => void;
};

export function WebProjectBar({ active, disabled, onHome, onBlank, onSelect }: Props) {
  const t = useT();
  const { tabs, setTabs, remove } = useOpenTabs();
  const { id, name, defaultNameIndex } = active;
  useTabCatalog({ activeId: id });

  useLayoutEffect(() => {
    setTabs(items => {
      const visit = items.reduce((last, item) => Math.max(last, item.visit ?? 0), 0) + 1;
      const tab = { id, name, defaultNameIndex, visit };
      if (!items.some(item => item.id === id)) return [...items, tab];
      return items.map(item => item.id === id ? tab : item);
    });
  }, [id, name, defaultNameIndex, setTabs]);

  async function close(target: string) {
    if (target !== id) return remove(target);
    const index = tabs.findIndex(tab => tab.id === target);
    const next = tabs.slice(index + 1).find(tab => !tab.unavailable) ??
      tabs.slice(0, index).reverse().find(tab => !tab.unavailable);
    if (!next) return onHome(true);
    if (await onSelect(next.id)) remove(target);
  }

  return (
    <header className="od-workspace-bar">
      <button type="button" className="cw-home" disabled={disabled} onClick={() => onHome()}>
        <HomeIcon />{t("home.title")}
      </button>
      <ProjectTabs tabs={tabs} activeId={id} disabled={disabled} onClose={close}
        onSelect={target => { if (target !== id) void onSelect(target); }} />
      <button type="button" className="od-home-blank" title={t("home.blank")} disabled={disabled} onClick={onBlank}>
        <CanvasIcon name="plus" size={16} />{t("home.blank")}
      </button>
      <TabSwitcher activeId={id} disabled={disabled} onSelect={onSelect} />
    </header>
  );
}
