import {useEffect, useMemo, useState, type SetStateAction} from 'react';

export type RightPanel = 'tasks' | 'help';
type Panels = {key: string; rightPanel: RightPanel | null; assistantOpen: boolean; writable: boolean};
function load(key: string): Panels {
  const empty: Panels = {key, rightPanel: null, assistantOpen: false, writable: true};
  if (!key) return empty;
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return empty;
    const value = JSON.parse(raw);
    if (value.version !== 2 || ![null, 'tasks', 'help'].includes(value.rightPanel) || typeof value.assistantOpen !== 'boolean')
      return {...empty, writable: false};
    return {...empty, rightPanel: value.rightPanel, assistantOpen: value.assistantOpen};
  } catch {return {...empty, writable: false}}
}

/** Device-only panel state. It never changes project revisions or stored creation documents. */
export function useProjectPanels(root: string | undefined, projectId: string | undefined) {
  const key = root && projectId ? `opendirector:panels:v1:${root}:${projectId}` : '';
  const [stored, setStored] = useState<Panels>(() => load(key));
  const panels = useMemo(() => stored.key === key ? stored : load(key), [key, stored]);
  useEffect(() => {if (stored.key !== key) setStored(load(key))}, [key, stored.key]);
  useEffect(() => {
    if (stored.key !== key || !key || !stored.writable) return;
    try {localStorage.setItem(key, JSON.stringify({version: 2, rightPanel: stored.rightPanel, assistantOpen: stored.assistantOpen}))} catch { /* View preferences do not affect saved project facts. */ }
  }, [key, stored]);
  const setRightPanel = (value: SetStateAction<RightPanel | null>) => setStored(previous => {
    const base = previous.key === key ? previous : load(key);
    return {...base, rightPanel: typeof value === 'function' ? value(base.rightPanel) : value};
  });
  const setAssistantOpen = (value: SetStateAction<boolean>) => setStored(previous => {
    const base = previous.key === key ? previous : load(key);
    return {...base, assistantOpen: typeof value === 'function' ? value(base.assistantOpen) : value};
  });
  return {...panels, setRightPanel, setAssistantOpen};
}
