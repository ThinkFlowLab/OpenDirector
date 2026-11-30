// From the repository root: node plugins/deepseek-harness/test/original-review.browser.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { launchBrowser } from "../../../tests/browser/engine.mjs";

const root = new URL("../../../", import.meta.url);
const requireFromRoot = createRequire(new URL("package.json", root));
const { build } = createRequire(requireFromRoot.resolve("vite/package.json"))("esbuild");
const plugin = createRequire(import.meta.url).resolve("@opendirector/dsh-plugin/client");
const locale = process.argv[2] ?? "en";
assert.ok(["en", "zh"].includes(locale), "Expected en or zh");

// Mount the plugin's real chat slot with two saved results and a composer draft.
const host = await build({
  stdin: { resolveDir: fileURLToPath(root), contents: `
    import * as React from "react";
    import {createRoot} from "react-dom/client";
    let tail, inject, strings;
    const binding = { ctx: {} };
    const input = {
      requestDraftInitialization(_binding, { prompt }) {
        document.querySelector("#draft").textContent += "\\n" + prompt;
        return "applied";
      },
      for(ctx) {
        if (ctx !== binding.ctx) throw new Error("Wrong session");
        return {focus() {
          const editor = document.querySelector("#draft");
          editor.focus();
          window.getSelection().collapse(editor, 0);
        }};
      }
    };
    window.__ModuleLoader__ = {load({factory}) {
      factory(() => React).apply({
        effect: run => run(), get: name => ({sessions: {binding: () => binding}, conversation: {input}})[name],
        locale: {register: (_, locales) => { window.reviewLabels = strings = locales[window.reviewLocale]; }},
        slots: {inject: (_, register) => register(), register(slot, render) {
          if (slot.name === "conversation.chat.turnTail") { tail = render; inject = slot.inject; }
        }}
      });
    }};
    const root = createRoot(document.querySelector("main"));
    window.showResults = (results, generated = false) => {
      const calls = [{root: {callId: "show", name: generated ? "opendirector_job" : "opendirector_results", meta: {
        projectId: "coast", canvasUrl: "/canvas", ...(generated ? {jobId: "job", mediaPreview: {projectName: "Coast", candidates: results}} : {savedResults: {projectName: "Coast", results}})
      }}}];
      const source = {subscribe: () => () => {}, getSnapshot: () => calls};
      root.render(tail({
        turn: {turn: 1}, t: key => strings[key],
        useChat: select => select({nodes: {turnDataSource: () => source}}),
        ...inject("session")
      }));
    };` },
  bundle: true, write: false, define: { "process.env.NODE_ENV": '"production"' },
});

const images = ["first-take", "second-take"].map((resultId, i) => ({
  resultId, assetId: "asset-" + resultId, kind: "image", title: "Coast", version: i + 1,
}));
const writes = [];
const attempts = new Map();
const browser = await launchBrowser();
try {
  const page = await browser.newPage();
  await page.addInitScript(lang => { window.reviewLocale = lang; }, locale);
  await page.route("**/*", route => {
    const url = new URL(route.request().url());
    const json = value => route.fulfill({ json: value });
    if (route.request().method() === "POST") {
      writes.push({ path: url.pathname, body: route.request().postDataJSON() });
      if (url.pathname.endsWith("/creation")) return json({ status: "accepted", jobId: "edit" });
      if (writes.at(-1).body.resultId === "first-take") {
        return writes.at(-1).body.check ? json({ status: "applied" }) : route.abort("connectionreset");
      }
      const previous = attempts.get(url.pathname) ?? [];
      const { operationId, check } = writes.at(-1).body;
      attempts.set(url.pathname, [...previous, operationId]);
      if (previous.length === 0) {
        assert.equal(check, false);
        return route.abort("connectionreset");
      }
      assert.equal(operationId, previous[0], "Check and retry must reuse the original operation");
      assert.equal(check, previous.length === 1);
      return json({ status: check ? "missing" : "applied" });
    }
    switch (url.pathname) {
      case "/": return route.fulfill({ contentType: "text/html", body: '<div id="draft" contenteditable="true" role="textbox">Keep the coast.</div><main></main>' });
      case "/api/opendirector/media": return route.fulfill({ contentType: "image/svg+xml", body: '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>' });
      case "/api/opendirector/library": return json({ results: [{ ...images[1], selected: true }, images[0]] });
      case "/api/opendirector/creation": {
        const stopped = attempts.get("/api/opendirector/cancel")?.length === 3;
        return json(url.searchParams.has("job")
          ? { status: stopped ? "cancelled" : "running", cancelRequested: stopped, results: [] }
          : { models: [{ id: "image", modelId: "image", kind: "image", maxImages: 1, imageOutputs: [] }] });
      }
      default: return route.abort();
    }
  });
  await page.goto("http://127.0.0.1/");
  await page.addScriptTag({ content: host.outputFiles[0].text });
  await page.addScriptTag({ path: plugin });
  await page.evaluate(results => window.showResults(results), images);
  const labels = await page.evaluate(() => window.reviewLabels);
  assert.equal(labels.adoptImage, locale === "en" ? "Adopt this image" : "采用这张图");
  const button = (parent, name) => parent.getByRole("button", { name, exact: true });
  const card = id => page.locator(`figure[data-opendirector-result="${id}"]`);
  const viewer = page.getByRole("dialog", { name: labels.viewOriginal });
  await button(card("first-take"), labels.viewOriginal).click();
  await button(viewer, labels.nextImage).click();
  const retryAfterDisconnect = async (scope, action, lookup) => {
    await button(scope, action).click();
    await button(scope, lookup).click();
    await scope.getByText(labels.receiptMissing, { exact: true }).waitFor();
    await button(scope, action).click();
  };
  await retryAfterDisconnect(viewer, labels.adoptImage, labels.checkAdoption);
  await button(viewer, labels.selected).waitFor();
  assert.ok(await button(viewer, labels.previousImage).isDisabled(), "adopted image moved to the first position");
  assert.equal(new URL(await viewer.locator("img").evaluate(img => img.src)).searchParams.get("asset"), images[1].assetId);
  await button(viewer, labels.edit).click();
  const edit = page.getByRole("dialog", { name: labels.edit, exact: true });
  await edit.getByLabel(labels.brief).fill("Keep the scarf.");
  await Promise.all([page.waitForResponse(res => res.request().method() === "POST"), button(edit, labels.generate).click()]);
  await retryAfterDisconnect(edit, labels.stopGeneration, labels.checkStop);
  await edit.getByText(labels.localStopped, { exact: true }).waitFor();
  await button(edit, labels.close).click();
  await button(card("first-take"), labels.viewOriginal).click();
  await button(viewer, labels.previousImage).click();
  await button(viewer, labels.referenceInChat).click();
  await page.waitForFunction(() => document.activeElement === document.querySelector("#draft"));
  const before = await page.locator("#draft").textContent();
  await page.keyboard.type(" Continue.");
  const draft = await page.locator("#draft").textContent();
  assert.equal(draft.replaceAll("\u00a0", " "), before.replaceAll("\u00a0", " ") + " Continue.");
  assert.ok(draft.startsWith("Keep the coast.\n"));
  assert.equal(draft.match(/second-take/g)?.length, 1);
  assert.doesNotMatch(draft, /first-take/);
  assert.equal(attempts.get("/api/opendirector/adopt").length, 3);
  assert.equal(attempts.get("/api/opendirector/cancel").length, 3);
  assert.ok(writes.every(({ body }) => body.projectId === "coast"));
  assert.deepEqual(writes.map(({ body }) => body.resultId ?? body.sourceResultIds ?? body.jobId), [
    "second-take", "second-take", "second-take", ["second-take"], "edit", "edit", "edit",
  ]);
  // A delayed receipt confirms a past action. A different take is now current.
  await page.evaluate(results => window.showResults(results, true), images);
  await page.locator("[data-opendirector-image-results]").waitFor();
  await button(card("first-take"), labels.adopt).click();
  await button(card("first-take"), labels.checkAdoption).click();
  await button(card("second-take"), labels.selected).waitFor({timeout: 3500});
  assert.ok(await button(card("first-take"), labels.adopt).isEnabled());
  console.log("Verified recovery, current selection, and the edited and referenced take.");
} finally {
  await browser.close();
}
