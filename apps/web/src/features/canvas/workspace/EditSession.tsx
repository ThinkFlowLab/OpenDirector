import { useEffect, useRef, useState } from "react";
import { errorMessage, sessionId } from "../../../backend/api.ts";
import { creationClient } from "../../../backend/creationClient.ts";
import {
  confirmEditHandoff,
  getEditingState,
  readEditingState,
  installEditingState,
  takeEditingOwnership,
  type EditHandoffNotice,
} from "../../../backend/editSession.ts";
import { activeBackendProjectId, serializeSessionChange } from "../../../backend/projects.ts";
import type { WorkspaceRuntime } from "./runtimeTypes.ts";
import { handoffKeptMessage, prepareWorkspaceHandoff } from "./editHandoff.ts";
import "./edit-session.css";

export function useEditSession(rt: WorkspaceRuntime) {
  const { doc, ready, switching } = rt;
  const [working, setWorking] = useState(false);
  const [handoffBusy, setHandoffBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);
  const handlingHandoff = useRef(false);
  const handledHandoffs = useRef(new Set<string>());
  const current = useRef(rt);
  current.current = rt;

  useEffect(() => {
    if (!ready || switching) return;
    let stopped = false;
    const controller = new AbortController();
    let pushVersion = 0;
    const client = creationClient(doc.id);
    const unlisten = client.listenEditSession((state) => {
      pushVersion++;
      if (!stopped && !pending.current && activeBackendProjectId() === doc.id) {
        installEditingState(doc.id, state);
      }
    });
    const handleHandoff = async (notice: EditHandoffNotice) => {
      if (notice.status !== "pending" || notice.fromSession !== sessionId) return;
      if (stopped || handlingHandoff.current || handledHandoffs.current.has(notice.id)) return;
      const active = current.current;
      if (activeBackendProjectId() !== doc.id || getEditingState(doc.id)?.mode !== "edit") return;
      handledHandoffs.current.add(notice.id);
      handlingHandoff.current = true;
      setHandoffBusy(true);
      let accepted = false;
      let reason = "save_failed";
      try {
        const result = await prepareWorkspaceHandoff(active);
        if (result.ok) accepted = true;
        else reason = result.reason;
      } catch {
        reason = getEditingState(doc.id)?.mode === "edit" ? "save_failed" : "lease_lost";
      }
      try {
        const state = await confirmEditHandoff(doc.id, notice.id, accepted, accepted ? "" : reason);
        if (stopped) return;
        installEditingState(doc.id, state);
        if (!accepted) active.notify(handoffKeptMessage(reason));
      } catch {
        if (!stopped && activeBackendProjectId() === doc.id) {
          if (accepted) active.notify(handoffKeptMessage("lease_lost"));
          else if (getEditingState(doc.id)?.mode === "edit")
            active.notify(handoffKeptMessage(reason));
        }
      } finally {
        handlingHandoff.current = false;
        if (!stopped) setHandoffBusy(false);
      }
    };
    const unlistenHandoff = client.listenEditHandoff((notice) => {
      void handleHandoff(notice);
    });
    const onPageShow = (event: PageTransitionEvent) => {
      if (!event.persisted || stopped || pending.current || activeBackendProjectId() !== doc.id) return;
      void serializeSessionChange(async () => {
        if (stopped || pending.current || activeBackendProjectId() !== doc.id) return;
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]);
        const version = pushVersion;
        const previous = getEditingState(doc.id);
        const state = await readEditingState(doc.id, { signal });
        if (!stopped && !pending.current && activeBackendProjectId() === doc.id &&
            pushVersion === version && getEditingState(doc.id) === previous) {
          installEditingState(doc.id, state);
        }
      }).catch(() => {});
    };
    window.addEventListener("pageshow", onPageShow);
    return () => {
      stopped = true;
      controller.abort();
      unlisten();
      unlistenHandoff();
      window.removeEventListener("pageshow", onPageShow);
    };
  }, [doc.id, ready, switching]);

  const run = async (operation: () => Promise<void>) => {
    if (pending.current) return;
    pending.current = true;
    setWorking(true);
    setError("");
    try {
      await operation();
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      pending.current = false;
      setWorking(false);
    }
  };

  return {
    working: working || handoffBusy,
    error,
    request: () => run(() => serializeSessionChange(async () => {
      if (activeBackendProjectId() !== doc.id) return;
      try {
        installEditingState(doc.id, await takeEditingOwnership(doc.id));
      } finally {
        creationClient(doc.id).restartSubscription();
      }
    })),
  };
}

export type EditSession = ReturnType<typeof useEditSession>;
