import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../../../backend/api.ts";
import { creationClient } from "../../../backend/creationClient.ts";
import {
  type EditingState, claimIdleProject, getEditingState, readEditingState, installEditingState, takeEditingOwnership,
} from "../../../backend/editSession.ts";
import { activeBackendProjectId, serializeSessionChange } from "../../../backend/projects.ts";
import type { WorkspaceRuntime } from "./runtimeTypes.ts";
import "./edit-session.css";

const OWNER_RELOAD_GRACE_MS = 2000;

export function useEditSession(rt: WorkspaceRuntime) {
  const { doc, ready, switching } = rt;
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);

  useEffect(() => {
    if (!ready || switching) return;
    let stopped = false;
    const controller = new AbortController();
    let pushVersion = 0;
    let hidden = false;
    let waiting = getEditingState(doc.id)?.mode === "preview";
    let claimTimer: number | undefined;
    const cancelClaim = () => {
      window.clearTimeout(claimTimer);
      claimTimer = undefined;
    };
    const active = () => !stopped && !hidden && activeBackendProjectId() === doc.id;
    const canClaim = () => active() && document.visibilityState === "visible" && document.hasFocus()
      && getEditingState(doc.id)?.available;
    const claim = () => {
      claimTimer = undefined;
      if (!waiting || !canClaim()) return;
      void run(() => serializeSessionChange(async () => {
        if (!waiting || !canClaim()) return;
        waiting = false;
        try {
          const response = await claimIdleProject(doc.id);
          waiting = response.mode === "preview";
        } finally {
          creationClient(doc.id).restartSubscription();
        }
      }));
    };
    const scheduleClaim = () => {
      if (waiting && canClaim() && claimTimer === undefined)
        claimTimer = window.setTimeout(claim, OWNER_RELOAD_GRACE_MS);
    };
    const apply = (state: EditingState) => {
      installEditingState(doc.id, state);
      if (state.mode === "edit") waiting = false;
      if (state.available) scheduleClaim();
      else cancelClaim();
    };
    const unlisten = creationClient(doc.id).listenEditSession((state) => {
      pushVersion++;
      if (active() && !pending.current) apply(state);
    });
    const onFocus = () => {
      waiting = getEditingState(doc.id)?.mode === "preview";
      scheduleClaim();
    };
    const onPageHide = () => {
      hidden = true;
      cancelClaim();
    };
    const onPageShow = (event: PageTransitionEvent) => {
      hidden = false;
      if (!event.persisted || !active() || pending.current) return;
      void serializeSessionChange(async () => {
        if (!active() || pending.current) return;
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]);
        const version = pushVersion;
        const previous = getEditingState(doc.id);
        const state = await readEditingState(doc.id, { signal });
        if (active() && !pending.current &&
            pushVersion === version && getEditingState(doc.id) === previous) {
          apply(state);
        }
      }).catch(() => {});
    };
    window.addEventListener("focus", onFocus);
    window.addEventListener("pagehide", onPageHide);
    window.addEventListener("pageshow", onPageShow);
    return () => {
      stopped = true;
      cancelClaim();
      controller.abort();
      unlisten();
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("pagehide", onPageHide);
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
    working,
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
