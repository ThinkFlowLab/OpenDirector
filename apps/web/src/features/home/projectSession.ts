import { createContext, useContext, useEffect, useRef, useState } from "react";
import type { LibraryView } from "./ProjectLibrary";

export type ProjectTab = { id: string; name: string; defaultNameIndex?: number | null; visit?: number; unavailable?: boolean };
const key = "opendirector.web.tabs.v1";

export function replaceProjectLocation(path: string) {
  const state = { ...window.history.state };
  delete state.homeCreation;
  window.history.replaceState(state, "", path);
}

function readTabs(): ProjectTab[] {
  if (window.opendirectorDesktop) return [];
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? "[]");
    if (!Array.isArray(saved)) return [];
    return saved.filter(item => typeof item?.name === "string" &&
      typeof item.id === "string" && /^[\da-f-]{36}$/i.test(item.id) &&
      (item.visit == null || Number.isSafeInteger(item.visit)) &&
      (item.defaultNameIndex == null || Number.isSafeInteger(item.defaultNameIndex)));
  } catch { return []; }
}

export function useProjectSession(onHome: () => void) {
  const [tabs, setTabs] = useState(readTabs);
  const library = useRef<LibraryView | undefined>(undefined);
  useEffect(() => {
    if (window.opendirectorDesktop) return;
    try { sessionStorage.setItem(key, JSON.stringify(tabs)); } catch { return; }
  }, [tabs]);

  function remove(id: string) {
    setTabs(items => items.filter(item => item.id !== id));
  }

  function rename(id: string, name: string) {
    setTabs(items => items.map(item => item.id === id ? { id, name, visit: item.visit } : item));
  }

  return { tabs, setTabs, remove, rename, library, onHome };
}

export const ProjectSession = createContext<ReturnType<typeof useProjectSession> | null>(null);

export function useOpenTabs() {
  const session = useContext(ProjectSession);
  if (!session) throw new Error("Missing ProjectSession");
  return session;
}
