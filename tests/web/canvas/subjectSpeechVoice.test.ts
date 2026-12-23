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
  const config = { id: "speech", kind: "audio", protocol: "openai", inputRules: {} } as Parameters<typeof inheritedSubjectVoice>[1];
  const first = inheritedSubjectVoice(restored.defaultSpeechVoice, config);
  const second = inheritedSubjectVoice(restored.defaultSpeechVoice, config);
  assert.ok(first && second);
  first.voiceName = "Ryan";
  assert.equal(second.voiceName, "Vivian");
  assert.equal(restored.defaultSpeechVoice?.voiceName, "Vivian");
  assert.equal(inheritedSubjectVoice(restored.defaultSpeechVoice, { ...config, id: "other" }), undefined);
  assert.equal(inheritedSubjectVoice(undefined, config), undefined);
});

test("a library default must match the current connection and include a selection", () => {
  const config = {
    id: "speech", kind: "audio", protocol: "openai",
    inputRules: { voiceLibrary: { connectionId: "original" } },
  } as Parameters<typeof inheritedSubjectVoice>[1];
  const binding = {
    modelConfigId: "speech", voiceName: "Vivian",
    voiceSelection: {
      connectionId: "original", voiceId: "Vivian", name: "Vivian",
      source: "builtin" as const, hasReferenceAudio: false, embeddingDim: null, refText: null,
    },
  };
  assert.deepEqual(inheritedSubjectVoice(binding, config)?.voiceSelection, binding.voiceSelection);
  const { voiceLibrary } = config.inputRules;
  assert.ok(voiceLibrary);
  const changed = {
    ...config, inputRules: {
      ...config.inputRules, voiceLibrary: { ...voiceLibrary, connectionId: "changed" },
    },
  };
  assert.equal(inheritedSubjectVoice(binding, changed), undefined);
  assert.equal(inheritedSubjectVoice({ ...binding, voiceSelection: null }, config), undefined);
  assert.equal(inheritedSubjectVoice(binding, { ...config, protocol: "vllm_omni_music" }), undefined);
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
