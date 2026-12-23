import assert from "node:assert/strict";
import { test } from "node:test";
import { inheritedSubjectVoice } from "../../../apps/web/src/features/canvas/subjectSpeechVoice.ts";
import { copySubject, sameNodeData, subjectError } from "../../../apps/web/src/features/canvas/dataBoundary.ts";

test("two dialogue lines inherit a subject default independently", () => {
  const subject = {
    description: "",
    category: "character",
    auxiliaries: [],
    defaultSpeechVoice: { modelConfigId: "speech", voiceName: "Vivian", voiceSelection: null },
  };
  assert.equal(subjectError(subject), null);
  const restored = copySubject(JSON.parse(JSON.stringify(subject)));
  const config = { id: "speech", inputRules: {} } as Parameters<typeof inheritedSubjectVoice>[1];
  const first = inheritedSubjectVoice(restored.defaultSpeechVoice, config);
  const second = inheritedSubjectVoice(restored.defaultSpeechVoice, config);
  assert.ok(first && second);
  first.voiceName = "Ryan";
  assert.equal(second.voiceName, "Vivian");
  assert.equal(restored.defaultSpeechVoice?.voiceName, "Vivian");
  assert.equal(inheritedSubjectVoice(restored.defaultSpeechVoice, { ...config, id: "other" }), undefined);
  assert.equal(inheritedSubjectVoice(undefined, config), undefined);
});

test("canvas autosave detects setting and clearing a character voice", () => {
  const subject = { description: "", category: "character", auxiliaries: [] };
  const unbound = { kind: "subject", title: "Character", prompt: "", subject } as const;
  const bound = {
    ...unbound,
    subject: { ...subject, defaultSpeechVoice: { modelConfigId: "speech", voiceName: "Vivian", voiceSelection: null } },
  };
  assert.equal(sameNodeData(unbound, bound), false);
  assert.equal(sameNodeData(bound, unbound), false);
  assert.equal(sameNodeData(bound, { ...bound, subject: copySubject(bound.subject) }), true);
});
