import { useEffect, useState } from "react";
import { errorMessage } from "../../backend/api";
import { listWorkspaceProjects, type WorkspaceProjectList } from "../../backend/workspace";
import { useOpenTabs } from "./projectSession";

export function useTabCatalog({ reload = 0, activeId }: { reload?: number; activeId?: string }) {
  const { tabs, setTabs } = useOpenTabs();
  const [restored] = useState(() => activeId
    ? new Map(tabs.filter(tab => tab.id !== activeId).map(tab => [tab.id, tab]))
    : undefined);
  const [catalog, setCatalog] = useState<WorkspaceProjectList>();
  const [catalogError, setCatalogError] = useState("");
  const [settledReload, setSettledReload] = useState<number>();

  useEffect(() => {
    if (restored?.size === 0) return;
    let cancelled = false;
    setCatalogError("");
    listWorkspaceProjects({ fresh: true }).then(result => {
      if (cancelled) return;
      if (!restored) setCatalog(result);
      const projects = new Map(result.projects.map(project => [project.id, project]));
      const unavailable = new Set(result.unreadable.map(project => project.id));
      setTabs(items => items.flatMap(tab => {
        const { id, visit } = tab;
        const initial = restored?.get(id);
        if (restored && (!initial || initial.visit !== visit || initial.name !== tab.name)) return [tab];
        const project = projects.get(id);
        if (project) return [{ id, visit, name: project.name, defaultNameIndex: project.defaultNameIndex }];
        return unavailable.has(id) || unavailable.has(null) ? [{ ...tab, unavailable: true }] : [];
      }));
    }).catch(reason => {
      if (!cancelled && !restored) setCatalogError(errorMessage(reason));
    }).finally(() => { if (!cancelled && !restored) setSettledReload(reload); });
    return () => { cancelled = true; };
  }, [reload, restored, setTabs]);

  return { catalog, setCatalog, catalogError, loading: settledReload !== reload };
}
