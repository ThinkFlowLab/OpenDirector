import { useCallback, useEffect, useRef } from "react";
import { matchesShortcut, type ShortcutId } from "../shortcuts";

const APP_SHORTCUTS: ShortcutId[] = [
  "new-project",
  "switch-project",
  "settings",
  "assistant",
];

function blocked(): boolean {
  return (
    document.querySelector("dialog[open],[role=dialog],.cw-modal-backdrop") !==
    null
  );
}

export function useAppShortcuts(input: {
  enabled: boolean;
  onNewProject: () => void;
  onSwitchProject: () => void;
  onSettings: () => void;
  onAssistant: () => void;
}) {
  const latest = useRef(input);
  latest.current = input;
  const run = useCallback((id: ShortcutId) => {
    const handlers = latest.current;
    if (!handlers.enabled || blocked()) return;
    if (id === "new-project") handlers.onNewProject();
    else if (id === "switch-project") handlers.onSwitchProject();
    else if (id === "settings") handlers.onSettings();
    else if (id === "assistant") handlers.onAssistant();
  }, []);
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      const handlers = latest.current;
      if (!handlers.enabled || event.isComposing || event.repeat) return;
      if (event.altKey) return;
      const id = APP_SHORTCUTS.find((candidate) =>
        matchesShortcut(event, candidate),
      );
      if (!id) return;
      if (blocked()) return;
      event.preventDefault();
      run(id);
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, [run]);
}
