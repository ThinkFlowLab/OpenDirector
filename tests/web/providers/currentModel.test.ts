import assert from "node:assert/strict";
import test from "node:test";
import { resolveCurrentModel } from "../../../apps/web/src/features/providers/currentModel.ts";
import { models as zhModels } from "../../../apps/web/src/i18n/messages/zh-CN/models.ts";
import { models as enModels } from "../../../apps/web/src/i18n/messages/en-US/models.ts";
import { getActiveLocale, setActiveLocale, tNow } from "../../../apps/web/src/i18n/messages.ts";

test("the current model always stays within the selected set", () => {
  assert.equal(resolveCurrentModel([], undefined), undefined);
  assert.equal(resolveCurrentModel([], "removed"), undefined);
  assert.equal(resolveCurrentModel(["first", "second"], undefined), "first");
  assert.equal(resolveCurrentModel(["first", "second"], "second"), "second");
  assert.equal(resolveCurrentModel(["first", "second"], "missing"), "first");
  assert.equal(resolveCurrentModel(["remaining"], "removed"), "remaining");
});

test("the first-run current model control is localized in both catalogs", () => {
  for (const catalog of [zhModels, enModels]) {
    assert.ok(catalog["models.service.currentModel"].length > 0);
    assert.match(catalog["models.service.currentModelAria"], /\{model\}/);
    assert.match(catalog["models.service.currentModelHint"], /\{model\}/);
  }
  const previous = getActiveLocale();
  try {
    setActiveLocale("en-US");
    assert.equal(tNow("models.service.currentModel"), "Current");
    assert.equal(
      tNow("models.service.currentModelAria", { model: "gpt-x" }),
      "Use gpt-x as the current model",
    );
    assert.equal(
      tNow("models.service.currentModelHint", { model: "gpt-x" }),
      "After saving, gpt-x will connect the assistant as the current model and continue to Harness setup.",
    );
    setActiveLocale("zh-CN");
    assert.equal(tNow("models.service.currentModel"), "当前");
    assert.equal(
      tNow("models.service.currentModelAria", { model: "gpt-x" }),
      "将 gpt-x 设为当前模型",
    );
    assert.equal(
      tNow("models.service.currentModelHint", { model: "gpt-x" }),
      "保存后将使用 gpt-x 作为当前模型连接助手并继续配置 Harness。",
    );
  } finally {
    setActiveLocale(previous);
  }
});
