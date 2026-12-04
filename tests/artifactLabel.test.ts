import assert from "node:assert/strict";
import test from "node:test";
import {
  adoptableVersion,
  artifactDetail,
  artifactRoleKey,
} from "../src/canvas/artifactLabel.ts";

test("a side artifact of one job is named, and only the primary is adopted", () => {
  assert.equal(adoptableVersion({}), true);
  assert.equal(adoptableVersion({ role: "primary" }), true);
  assert.equal(adoptableVersion({ role: "audio_track" }), false);
  assert.equal(adoptableVersion({ role: "dubbed_video" }), false);

  assert.equal(artifactRoleKey({}), null);
  assert.equal(artifactRoleKey({ role: "primary" }), null);
  assert.equal(
    artifactRoleKey({ role: "audio_track" }),
    "canvasNodes.version.artifact.audio_track",
  );
  assert.equal(
    artifactRoleKey({ role: "subtitle" }),
    "canvasNodes.version.artifact.subtitle",
  );
  assert.equal(artifactRoleKey({ role: "unrecorded" }), null);

  assert.equal(artifactDetail({ role: "audio_track", track: "speaker:0" }), "speaker:0");
  assert.equal(artifactDetail({ role: "subtitle", variant: "target_srt" }), "target_srt");
  assert.equal(artifactDetail({ role: "subtitle" }), "");
});
