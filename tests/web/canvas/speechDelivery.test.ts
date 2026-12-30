import assert from "node:assert/strict";
import { test } from "node:test";
import { copySubject, copyGenerationSettings, sameNodeData, isGenerationSettings, validSpeechDelivery } from "../../../apps/web/src/features/canvas/dataBoundary.ts";
import { createDocument, createNode, DEFAULT_SETTINGS } from "../../../apps/web/src/features/providers/model.ts";
import { parseDocument, serializeDocument } from "../../../apps/web/src/features/canvas/storage.ts";

test("delivery defaults and line modes survive canvas save/reopen and are detected by autosave", () => {
  const subject = createNode("subject", undefined, { subject: {
    description: "", category: "character", auxiliaries: [], defaultSpeechInstructions: "Warm.",
  } });
  const lines = (["inherit", "override", "none"] as const).map((deliveryMode) => createNode("audio", undefined, {
    settings: { ...DEFAULT_SETTINGS, mode: "audio", speechSubjectId: subject.id,
      deliveryMode, deliveryInstructions: deliveryMode === "none" ? "" : "Warm." },
  }));
  const saved = serializeDocument({ ...createDocument(), nodes: [subject, ...lines] });
  assert.ok(saved.ok);
  const reopened = parseDocument(saved.value);
  assert.ok(reopened.ok);
  assert.deepEqual(reopened.value.nodes, [subject, ...lines]);
  assert.equal(copySubject(subject.data.subject!).defaultSpeechInstructions, "Warm.");
  assert.equal(sameNodeData(subject.data, { ...subject.data,
    subject: { ...subject.data.subject!, defaultSpeechInstructions: "Urgent." } }), false);
  assert.equal(sameNodeData(lines[0]!.data, { ...lines[0]!.data,
    settings: { ...lines[0]!.data.settings!, deliveryMode: "none", deliveryInstructions: "" } }), false);
  assert.equal(isGenerationSettings({ ...DEFAULT_SETTINGS, deliveryMode: "invalid" }), false);
  assert.equal(isGenerationSettings({ ...DEFAULT_SETTINGS, deliveryInstructions: "a".repeat(2001) }), false);
});

test("structured delivery survives save/reopen without sharing mutable character or line settings", () => {
  const delivery = { emotion: "happy" as const, speed: .9, pitch: -2, volume: .8 };
  const subject = createNode("subject", undefined, { subject: {
    description: "", category: "character", auxiliaries: [], defaultSpeechDelivery: delivery,
  } });
  const settings = { ...DEFAULT_SETTINGS, mode: "audio" as const, speechSubjectId: subject.id,
    speechDeliveryMode: "override" as const, speechDelivery: delivery };
  const line = createNode("audio", undefined, { settings });
  const saved = serializeDocument({ ...createDocument(), nodes: [subject, line] });
  assert.ok(saved.ok);
  const reopened = parseDocument(saved.value);
  assert.ok(reopened.ok);
  assert.deepEqual(reopened.value.nodes, [subject, line]);
  assert.notEqual(copySubject(subject.data.subject!).defaultSpeechDelivery, delivery);
  assert.notEqual(copyGenerationSettings(settings).speechDelivery, delivery);
  assert.equal(sameNodeData(subject.data, { ...subject.data, subject: {
    ...subject.data.subject!, defaultSpeechDelivery: { ...delivery, emotion: "sad" },
  } }), false);
  assert.equal(sameNodeData(line.data, { ...line.data, settings: { ...settings,
    speechDelivery: { ...delivery, speed: 1.2 },
  } }), false);
  for (const invalid of [{ ...delivery, volume: 0 }, { ...delivery, speed: 2.1 },
    { ...delivery, pitch: 1.5 }, { ...delivery, emotion: "invented" }])
    assert.equal(validSpeechDelivery(invalid), false);
});
