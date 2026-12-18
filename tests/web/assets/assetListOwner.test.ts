import assert from "node:assert/strict";
import test from "node:test";
import { selectAssetOwner } from "../../../apps/web/src/features/library/assetListOwner.ts";
import { findAssetItem } from "../../../apps/web/src/features/canvas/canvasAssetPlacement.ts";
import type { ProjectSnapshot } from "../../../apps/web/src/contracts/generated.ts";
import projectFixture from "../../fixtures/creation-project.json" with { type: "json" };

const owners = [
  { itemId: "original", title: "站台 1", visible: true },
  { itemId: "copy", title: "雨夜远景", visible: true },
];

test("a search matching a copy selects that visible copy owner", () => {
  assert.equal(selectAssetOwner(owners, "雨夜远景")?.itemId, "copy");
  assert.equal(selectAssetOwner(owners, "远景")?.itemId, "copy");
  assert.equal(selectAssetOwner(owners, "站台 1")?.itemId, "original");
  assert.equal(selectAssetOwner(owners, "")?.itemId, "original");
});

test("owner selection prefers matching visible, then any visible, then matching hidden, then the first owner", () => {
  const hiddenCopy = { itemId: "copy", title: "雨夜远景", visible: false };
  const visibleOriginal = owners[0]!;
  assert.equal(
    selectAssetOwner([visibleOriginal, hiddenCopy], "雨夜远景")?.itemId,
    "original",
  );
  assert.equal(
    selectAssetOwner(
      [
        { itemId: "first-hidden", title: "其他", visible: false },
        { itemId: "visible", title: "站台 1", visible: true },
        hiddenCopy,
      ],
      "雨夜远景",
    )?.itemId,
    "visible",
  );
  assert.equal(
    selectAssetOwner(
      [
        { itemId: "first-hidden", title: "其他", visible: false },
        hiddenCopy,
      ],
      "雨夜远景",
    )?.itemId,
    "copy",
  );
  assert.equal(
    selectAssetOwner([hiddenCopy, { ...hiddenCopy, itemId: "second" }], "文件名")?.itemId,
    "copy",
  );
  assert.equal(selectAssetOwner([], "雨夜远景"), undefined);
});

test("locating the owner selected for a copy query reaches the copy node", () => {
  const project = structuredClone(projectFixture) as ProjectSnapshot;
  const result = project.results[0]!;
  const output = project.assets.find(
    (asset) => asset.id === result.asset.assetId,
  )!;
  const owner = project.canvasItems.find(
    (item) =>
      item.binding.role === "generation" &&
      item.binding.objectRef.id === result.specId,
  )!;
  const original = { ...owner, id: "original", title: "站台 1" };
  const copy = { ...owner, id: "copy", title: "雨夜远景" };
  const snapshot = { ...project, canvasItems: [original, copy] };
  const rowOwners = snapshot.canvasItems.map((item) => ({
    itemId: item.id,
    title: item.title,
    visible: item.visible,
  }));

  const selectedCopy = selectAssetOwner(rowOwners, "雨夜远景");
  assert.equal(selectedCopy?.itemId, "copy");
  assert.equal(findAssetItem(snapshot, output.id)?.id, "original");
  assert.equal(
    findAssetItem(snapshot, output.id, selectedCopy?.itemId)?.id,
    "copy",
  );

  const selectedOriginal = selectAssetOwner(rowOwners, "站台 1");
  assert.equal(selectedOriginal?.itemId, "original");
  assert.equal(
    findAssetItem(snapshot, output.id, selectedOriginal?.itemId)?.id,
    "original",
  );
});
