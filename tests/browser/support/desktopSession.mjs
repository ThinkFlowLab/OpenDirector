import assert from "node:assert/strict";

const SUPPRESSED_DELETES_KEY = "opendirector.test.suppressedSessionDeletes";

export function trackPageHeader(page) {
  let current = "";
  page.on("request", (request) => {
    if (!request.url().includes("/api/creation/")) return;
    const header = request.headers()["x-opendirector-page"];
    if (header) current = header;
  });
  return () => current;
}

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

export async function suppressSessionDelete(page, session) {
  assert.ok(session, "session id is required");
  const path = `/api/creation/sessions/${session}`;
  await page.evaluate(({ path, key }) => {
    sessionStorage.removeItem(key);
    const originalFetch = window.fetch.bind(window);
    window.fetch = (input, init) => {
      const requestUrl = input instanceof Request ? input.url : String(input);
      const url = new URL(requestUrl, location.href);
      const method = String(init?.method ?? (input instanceof Request ? input.method : "GET")).toUpperCase();
      if (method === "DELETE" && url.pathname === path) {
        const entries = JSON.parse(sessionStorage.getItem(key) ?? "[]");
        entries.push({
          method,
          path: url.pathname,
          keepalive: Boolean(init?.keepalive),
          pageHeader: new Headers(init?.headers).get("X-OpenDirector-Page"),
        });
        sessionStorage.setItem(key, JSON.stringify(entries));
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      return originalFetch(input, init);
    };
  }, { path, key: SUPPRESSED_DELETES_KEY });
  return path;
}

export async function readSuppressedSessionDeletes(page) {
  return page.evaluate((key) => JSON.parse(sessionStorage.getItem(key) ?? "[]"), SUPPRESSED_DELETES_KEY);
}
