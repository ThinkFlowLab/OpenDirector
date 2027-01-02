import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { creationClient } from "../../backend/creationClient";
import type { ChatMessage } from "../../backend/chat";
import type { ResultFeedbackReason } from "../../contracts/generated.ts";
import { timelinesForResultAssets } from "./assistantResultEditors.ts";
import { assistantResultsByTurn, withPublishedAssistantResults, withResultReasons } from "./assistantResults";
import { readTurnFeedback } from "./traceFeedback.ts";

export function useAssistantResults(projectId: string, enabled: boolean, messages: readonly ChatMessage[]) {
  const client = enabled ? creationClient(projectId) : null;
  const subscribe = useCallback(
    (notify: () => void) => client ? client.listen(notify) : () => {},
    [client],
  );
  const snapshot = useSyncExternalStore(subscribe, () => client?.snapshot);
  const live = useMemo(() => assistantResultsByTurn(snapshot), [snapshot]);
  const [reasons, setReasons] = useState<ReadonlyMap<string, ResultFeedbackReason | null>>(() => new Map());
  useEffect(() => {
    if (!enabled || !live.size) {
      setReasons(previous => previous.size ? new Map() : previous);
      return;
    }
    const active = [...live.entries()].filter(([, cards]) =>
      cards.some(card => card.resultId !== null && card.reason !== null)).map(([turnId]) => turnId);
    if (!active.length) {
      setReasons(previous => previous.size ? new Map() : previous);
      return;
    }
    const controller = new AbortController();
    const options = { headers: { "X-OpenDirector-Request": "1" }, signal: controller.signal };
    const projectPath = encodeURIComponent(projectId);
    void Promise.all(active.map(turnId =>
      fetch(`/api/creation/projects/${projectPath}/assistant/turns/${encodeURIComponent(turnId)}/result-feedback`, options)
        .then(readTurnFeedback, () => null))).then((payloads) => {
      if (controller.signal.aborted) return;
      const next = new Map<string, ResultFeedbackReason | null>();
      for (const payload of payloads) {
        if (!payload) continue;
        for (const row of payload.results) next.set(row.resultId, row.reason ?? null);
      }
      setReasons(previous => {
        if (previous.size === next.size && [...next].every(([id, reason]) =>
          previous.has(id) && previous.get(id)?.code === reason?.code &&
          previous.get(id)?.detail === reason?.detail)) return previous;
        return next;
      });
    });
    return () => controller.abort();
  }, [enabled, live, projectId]);
  const timelines = useMemo(() => timelinesForResultAssets(snapshot), [snapshot]);
  const results = useMemo(
    () => withPublishedAssistantResults(withResultReasons(live, reasons), messages, snapshot),
    [live, reasons, messages, snapshot],
  );
  return { results, timelines, snapshot };
}
