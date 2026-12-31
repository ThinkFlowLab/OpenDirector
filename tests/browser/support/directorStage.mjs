import assert from "node:assert/strict";

const { chromium } = await import(
  process.env.PLAYWRIGHT_MODULE ?? "playwright-core"
);

export const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
export const api = process.env.CREATION_API_URL ?? "http://127.0.0.1:8019";
export const headers = {
  "X-OpenDirector-Request": "1",
  "Content-Type": "application/json",
};

export async function call(path, body, extra = {}) {
  const response = await fetch(api + path, {
    headers: { ...headers, ...extra },
    ...(body ? { method: "POST", body: JSON.stringify(body) } : {}),
  });
  assert.ok(response.ok, `${response.status}: ${await response.clone().text()}`);
  return response.json();
}

export async function createStageProject(name) {
  assert.equal((await call("/api/creation-test-health")).isolated, true);
  const projectId = crypto.randomUUID();
  const path = `/api/creation/projects/${projectId}`;
  await call(`${path}/commands`, {
    commandId: crypto.randomUUID(),
    projectId,
    type: "project.create",
    payload: { name: `${name} ${projectId.slice(0, 8)}` },
  });
  return { projectId, state: () => call(path) };
}

export function launchStageBrowser() {
  return chromium.launch({
    headless: true,
    ...(process.env.CHROMIUM_PATH
      ? { executablePath: process.env.CHROMIUM_PATH }
      : {}),
    args: ["--no-sandbox", "--enable-unsafe-swiftshader"],
  });
}
