import { request, rotateSession } from "./api.ts";

export type EditingState = { mode: "edit" | "preview"; available?: true };

export const idleClaimHeaders: Record<string, string> = globalThis.window?.opendirectorDesktop
  ? {}
  : { "X-OpenDirector-Idle-Claim": "1" };

export function parseEditingState(value: unknown): EditingState {
  if (typeof value === "object" && value !== null && "mode" in value) {
    if (value.mode === "edit") return { mode: "edit" };
    if (value.mode === "preview")
      return "available" in value && value.available === true
        ? { mode: "preview", available: true }
        : { mode: "preview" };
  }
  throw new TypeError("Invalid editing session response");
}

let current: { projectId: string; state: EditingState } | undefined;
const listeners = new Set<() => void>();

export function subscribeEditingState(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}

export function getEditingState(projectId: string) {
  return current?.projectId === projectId ? current.state : undefined;
}

export function installEditingState(projectId: string, state: EditingState) {
  const previous = getEditingState(projectId);
  if (previous?.mode === state.mode && previous.available === state.available) return;
  current = { projectId, state };
  for (const listener of listeners) listener();
}

export async function readEditingState(projectId: string, init?: RequestInit) {
  return parseEditingState(await request<unknown>(`/creation/projects/${projectId}/edit-session`, {
    headers: idleClaimHeaders, ...init,
  }));
}

export async function claimIdleProject(projectId: string) {
  await rotateSession();
  return parseEditingState(await request<unknown>(`/creation/projects/${projectId}/edit-session/claim-if-free`, {
    method: "POST", headers: idleClaimHeaders, signal: AbortSignal.timeout(10000),
  }));
}

export async function takeEditingOwnership(projectId: string) {
  // Each takeover uses a fresh write identity, even when returning to the same tab.
  await rotateSession();
  return readEditingState(projectId, { method: "POST", signal: AbortSignal.timeout(10000) });
}
