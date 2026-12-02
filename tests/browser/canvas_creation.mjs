import assert from "node:assert/strict";

/** Create a node through the same tool and type picker used on the canvas. */
export async function addCanvasNode(page, label) {
  const toolbar = page.getByRole("toolbar", { name: /^(Canvas creation tools|画布创作工具)$/ });
  await toolbar.getByRole("button", { name: /^(Add node|添加节点)$/ }).click();
  const menu = page.getByRole("menu", { name: /^(New node|新建节点)$/ });
  await menu.getByRole("menuitem", { name: label, exact: true }).click();
}
export async function clickBlankCanvas(page) {
  const pane = page.locator(".react-flow__pane");
  const point = await pane.evaluate((element) => {
    const bounds = element.getBoundingClientRect();
    for (const row of [0.7, 0.5, 0.3, 0.85, 0.15]) {
      for (const column of [0.75, 0.5, 0.25, 0.9, 0.1]) {
        const x = bounds.left + bounds.width * column;
        const y = bounds.top + bounds.height * row;
        if (document.elementFromPoint(x, y) === element) return { x, y };
      }
    }
    return null;
  });
  assert.ok(point, "A blank point must be visible on the canvas");
  await page.mouse.click(point.x, point.y);
}
