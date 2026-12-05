import * as THREE from "three";

export const STAGE_GROUND_FADE_START = 18;
export const STAGE_GROUND_FADE_END = 72;

const STAGE_GROUND_FADE_SHADER_KEY = "stage-ground-background-fade-v1";
const TONEMAPPING_CHUNK = "#include <tonemapping_fragment>";

interface StageGroundFadeState {
  readonly background: THREE.Color;
  readonly enabled: { value: number };
  readonly range: { value: THREE.Vector2 };
}

const fadeStates = new WeakMap<THREE.MeshStandardMaterial, StageGroundFadeState>();

/**
 * Blends only the distant ground into the solid scene background. The color
 * mix happens before tone mapping so the ground and background follow the
 * same output transform and the horizon does not leave a visible seam.
 */
export function patchStageGroundFragmentShader(source: string): string {
  if (!source.includes(TONEMAPPING_CHUNK))
    throw new Error(
      "Three.js ground shader no longer exposes the tone-mapping chunk",
    );
  return source.replace(
    TONEMAPPING_CHUNK,
    `
      float stageGroundDistance = length( vViewPosition );
      float stageGroundFade = smoothstep(
        stageGroundFadeRange.x,
        stageGroundFadeRange.y,
        stageGroundDistance
      ) * stageGroundFadeEnabled;
      gl_FragColor.rgb = mix(
        gl_FragColor.rgb,
        stageGroundFadeBackground,
        stageGroundFade
      );
      ${TONEMAPPING_CHUNK}
    `,
  );
}

function installStageGroundFade(material: THREE.MeshStandardMaterial) {
  const existing = fadeStates.get(material);
  if (existing) return existing;

  const state: StageGroundFadeState = {
    background: new THREE.Color(),
    enabled: { value: 1 },
    range: {
      value: new THREE.Vector2(
        STAGE_GROUND_FADE_START,
        STAGE_GROUND_FADE_END,
      ),
    },
  };
  const previousCompile = material.onBeforeCompile;
  const previousProgramKey = material.customProgramCacheKey.bind(material);
  material.onBeforeCompile = (shader, renderer) => {
    previousCompile(shader, renderer);
    shader.uniforms.stageGroundFadeBackground = { value: state.background };
    shader.uniforms.stageGroundFadeEnabled = state.enabled;
    shader.uniforms.stageGroundFadeRange = state.range;
    shader.fragmentShader = `
      uniform vec3 stageGroundFadeBackground;
      uniform float stageGroundFadeEnabled;
      uniform vec2 stageGroundFadeRange;
      ${patchStageGroundFragmentShader(shader.fragmentShader)}
    `;
  };
  material.customProgramCacheKey = () =>
    `${previousProgramKey()}:${STAGE_GROUND_FADE_SHADER_KEY}`;
  material.needsUpdate = true;
  fadeStates.set(material, state);
  return state;
}

/** Updates the shared preview/export ground material without recompiling it. */
export function updateStageGroundFade(
  material: THREE.MeshStandardMaterial,
  backgroundColor: string,
  enabled: boolean,
) {
  const state = installStageGroundFade(material);
  state.background.set(backgroundColor);
  state.enabled.value = enabled ? 1 : 0;
}
