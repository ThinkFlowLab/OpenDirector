import { clientPartitionId, headers, request, sessionId } from "./api.ts";

const storageKey = (projectId: string) => `opendirector.editGuard.v1:${clientPartitionId}:${projectId}`;
const lockName = (guard: string) => `opendirector.editor.${guard}`;

function localBrowser() {
  return typeof window !== "undefined" && !window.opendirectorDesktop &&
    typeof document !== "undefined" && !document.querySelector('meta[name="opendirector-host"][content="lan"]');
}

let owner: { project: string; session: string; release?: () => void } | undefined;

export function forgetEditingPage() {
  owner?.release?.();
  owner = undefined;
}

export function guardEditingPage(project: string) {
  if (!localBrowser() || !globalThis.navigator?.locks) return;
  if (owner?.project === project && owner.session === sessionId) return;
  const guard = crypto.randomUUID();
  const current: NonNullable<typeof owner> = { project, session: sessionId };
  forgetEditingPage();
  owner = current;
  void navigator.locks.request(lockName(guard), { ifAvailable: true }, async lock => {
    const active = () => lock && owner === current && sessionId === current.session;
    const key = storageKey(project);
    for (let attempt = 0; attempt < 2 && active(); attempt++) {
      const previous = localStorage.getItem(key);
      const result = await request<{ ok: boolean }>(`/creation/projects/${project}/edit-session/guard`, {
        method: "POST", headers: { "X-OpenDirector-Guard": guard }, signal: AbortSignal.timeout(5000),
      }).catch(() => undefined);
      if (!result || previous !== localStorage.getItem(key)) continue;
      if (!result.ok || !active()) return;
      localStorage.setItem(key, guard);
      return new Promise<void>(resolve => { current.release = resolve; });
    }
  }).catch(() => {});
}

export async function withClosedEditor<T>(project: string, recover: (guard: string) => Promise<T>) {
  if (!localBrowser() || !globalThis.navigator?.locks) return;
  try {
    const guard = localStorage.getItem(storageKey(project));
    if (!guard || !/^[a-f0-9-]{36}$/.test(guard)) return;
    return await navigator.locks.request(lockName(guard), { ifAvailable: true }, async lock => {
      if (!lock || localStorage.getItem(storageKey(project)) !== guard) return;
      return recover(guard);
    });
  } catch {}
}

export function sendEditorExit(project: string) {
  if (!localBrowser()) return;
  void fetch(`/api/creation/projects/${project}/edit-session/exit`, {
    method: "POST", keepalive: true, headers,
  }).catch(() => {});
}
