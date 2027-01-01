import assert from "node:assert/strict";

/** Track the per-document page id the client sends with creation requests. */
export function trackPageHeader(page) {
  let current = "";
  page.on("request", (request) => {
    if (!request.url().includes("/api/creation/")) return;
    const header = request.headers()["x-opendirector-page"];
    if (header) current = header;
  });
  return () => current;
}

/** Explicitly release the loaded page's edit session before switching the same
 * page into desktop mode. The old document's pagehide keepalive release then
 * targets a replaced page identity instead of racing the reloaded open-canvas. */
export async function releasePageSession({ page, base, pageHeader }) {
  assert.ok(pageHeader, "observe the current page header before releasing its session");
  const session = await page.evaluate(() =>
    sessionStorage.getItem("opendirector.session.v1"));
  assert.ok(session, "active page must have a session id");
  const response = await fetch(`${base}/api/creation/sessions/${session}`, {
    method: "DELETE",
    headers: {
      "X-OpenDirector-Request": "1",
      "X-OpenDirector-Page": pageHeader,
    },
  });
  assert.ok(response.ok, `session release returned HTTP ${response.status}`);
  assert.deepEqual(await response.json(), { ok: true });
  return session;
}

/** Hold the old document's keepalive DELETE until the reloaded page opens,
 * making the unload/open-canvas race deterministic for regression checks. */
export async function holdSessionDelete(page, base, session) {
  const url = `${base}/api/creation/sessions/${session}`;
  const pattern = `**/api/creation/sessions/${session}`;
  const held = [];
  let openGate;
  const gate = new Promise((resolve) => { openGate = resolve; });
  const handler = async (route) => {
    if (route.request().method() === "DELETE") {
      held.push(route.request());
      await gate;
    }
    await route.continue().catch(() => {});
  };
  await page.route(pattern, handler);
  return {
    held,
    async waitForHeld(timeout = 5000) {
      const deadline = Date.now() + timeout;
      while (!held.length) {
        assert.ok(Date.now() < deadline, `old page did not release ${url} during reload`);
        await new Promise((resolve) => setTimeout(resolve, 20));
      }
      return held[0];
    },
    async release() {
      openGate();
      await page.unroute(pattern, handler).catch(() => {});
    },
  };
}
