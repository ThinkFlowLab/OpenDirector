import assert from "node:assert/strict";
import test from "node:test";
import * as THREE from "three";
import {
  patchStageGroundFragmentShader,
  STAGE_GROUND_FADE_END,
  STAGE_GROUND_FADE_START,
  updateStageGroundFade,
} from "../../../apps/web/src/features/media-tools/stageGroundFade.ts";

test("ground fade is injected before tone mapping", () => {
  const patched = patchStageGroundFragmentShader(
    "void main() {\n#include <tonemapping_fragment>\n}",
  );
  const mixAt = patched.indexOf("stageGroundFadeBackground");
  const toneMappingAt = patched.indexOf("#include <tonemapping_fragment>");
  assert.ok(mixAt >= 0);
  assert.ok(toneMappingAt > mixAt);
  assert.equal(patched.match(/#include <tonemapping_fragment>/g)?.length, 1);
});

test("ground fade keeps live background and enable uniforms", () => {
  const material = new THREE.MeshStandardMaterial();
  updateStageGroundFade(material, "#123456", true);
  const shader = {
    uniforms: {} as Record<string, THREE.IUniform>,
    fragmentShader: "void main() {\n#include <tonemapping_fragment>\n}",
  };
  material.onBeforeCompile(
    shader as THREE.WebGLProgramParametersWithUniforms,
    {} as THREE.WebGLRenderer,
  );

  assert.equal(
    (
      shader.uniforms.stageGroundFadeBackground!.value as THREE.Color
    ).getHexString(),
    "123456",
  );
  assert.equal(shader.uniforms.stageGroundFadeEnabled!.value, 1);
  assert.deepEqual(
    (shader.uniforms.stageGroundFadeRange!.value as THREE.Vector2).toArray(),
    [STAGE_GROUND_FADE_START, STAGE_GROUND_FADE_END],
  );

  updateStageGroundFade(material, "#abcdef", false);
  assert.equal(
    (
      shader.uniforms.stageGroundFadeBackground!.value as THREE.Color
    ).getHexString(),
    "abcdef",
  );
  assert.equal(shader.uniforms.stageGroundFadeEnabled!.value, 0);
});

test("an export material clone receives its own ground fade program", () => {
  const previewMaterial = new THREE.MeshStandardMaterial();
  updateStageGroundFade(previewMaterial, "#111111", true);
  const exportMaterial = previewMaterial.clone();
  updateStageGroundFade(exportMaterial, "#654321", true);
  const shader = {
    uniforms: {} as Record<string, THREE.IUniform>,
    fragmentShader: "void main() {\n#include <tonemapping_fragment>\n}",
  };
  exportMaterial.onBeforeCompile(
    shader as THREE.WebGLProgramParametersWithUniforms,
    {} as THREE.WebGLRenderer,
  );

  assert.match(shader.fragmentShader, /stageGroundDistance/);
  assert.equal(
    (
      shader.uniforms.stageGroundFadeBackground!.value as THREE.Color
    ).getHexString(),
    "654321",
  );
});

test("ground fade fails loudly when the pinned Three.js shader changes", () => {
  assert.throws(
    () => patchStageGroundFragmentShader("void main() {}"),
    /tone-mapping chunk/,
  );
});
