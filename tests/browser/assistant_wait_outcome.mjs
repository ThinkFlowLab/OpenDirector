import assert from "node:assert/strict";
import { launchBrowser } from "./engine.mjs";

const base = process.env.CREATION_WEB_URL ?? "http://127.0.0.1:5179";
const browser = await launchBrowser();
const page = await browser.newPage({ locale: "en-US", viewport: { width: 900, height: 900 } });
page.setDefaultTimeout(10000);
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
const wait = (id, settled) => ({
  id, name: "opendirector job wait", textOffset: 0, status: "complete",
  arguments: { type: "job.status", waitSeconds: 60 },
  waitOutcome: { kind: "job.status", settled, statuses: settled ? { succeeded: 2 } : { running: 2 } },
});
const tools = [
  wait("cli:1", false),
  wait("cli:2", false),
  wait("cli:3", true),
  { id: "cli:4", name: "opendirector project show", textOffset: 0, status: "complete" },
];
const reply = { id: "reply", role: "assistant", status: "complete", text: "Both images are ready.", tools };
const expected = {
  "en-US": { summary: "2/4 complete · 2 returned before jobs finished", record: "Not finished", done: "Complete" },
  "zh-CN": { summary: "2/4 已完成 · 2 次返回时任务未结束", record: "未结束", done: "已完成" },
};
try {
  await page.goto(base + "/tests/browser/assistant_activity.html");
  await page.evaluate(async () => {
    const { mountReply } = await import("/tests/browser/assistant_activity_fixture.tsx");
    window.replyFixture = mountReply(document.getElementById("activity-test"));
  });
  for (const [locale, text] of Object.entries(expected)) {
    await page.evaluate(({ value, locale }) => window.replyFixture.render(value, false, locale), { value: reply, locale });
    const history = page.locator(".cw-chat-execution-history");
    await history.locator(":scope > summary small").getByText(text.summary, { exact: true }).waitFor();
    await history.locator(":scope > summary").click();
    const group = history.locator(".cw-chat-tool-group > details");
    await group.locator(":scope > summary small").getByText(text.summary, { exact: true }).waitFor();
    await group.locator(":scope > summary").click();
    const records = group.locator(".cw-chat-tool-group-items > details");
    await records.first().locator(":scope > summary small").getByText(text.record, { exact: true }).waitFor();
    assert.equal(await records.count(), 4);
    assert.deepEqual(await records.evaluateAll((items) => items.map((item) => item.className)), [
      "cw-chat-activity is-unsettled", "cw-chat-activity is-unsettled",
      "cw-chat-activity is-complete", "cw-chat-activity is-complete"]);
    assert.deepEqual(await records.locator(":scope > summary small").allInnerTexts(),
      [text.record, text.record, text.done, text.done]);
    const other = locale === "en-US" ? expected["zh-CN"] : expected["en-US"];
    assert.equal(await page.getByText(other.record, { exact: true }).count(), 0);
    await group.locator(":scope > summary").click();
    await history.locator(":scope > summary").click();
  }
  assert.deepEqual(errors, []);
  console.log("assistant wait outcome: unsettled waits shown in en-US and zh-CN");
} finally {
  await browser.close();
}
