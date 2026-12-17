import * as THREE from "three";
import { STAGE_GROUND_LEVEL } from "./stageGrounding.ts";

export const STAGE_GRID_MINOR_SPACING = 1;
export const STAGE_GRID_MAJOR_SPACING = 5;
export const STAGE_GRID_FADE_START = 24;
export const STAGE_GRID_FADE_END = 72;
export const STAGE_GRID_FOCUS_MIN_RADIUS = 8;
export const STAGE_GRID_FOCUS_MAX_RADIUS = 48;
export const STAGE_GRID_FOCUS_FEATHER = 20;

const STAGE_GRID_EXTENT = 180;
const STAGE_GRID_FOCUS_FALLBACK_DISTANCE = 18;
const STAGE_GRID_FOCUS_MAX_DISTANCE = 40;

interface StageInfiniteGridState {
  readonly cameraPosition: { value: THREE.Vector3 };
  readonly focusCenter: { value: THREE.Vector2 };
  readonly focusRange: { value: THREE.Vector2 };
  readonly viewProjection: THREE.Matrix4;
  readonly frustum: THREE.Frustum;
  readonly objectBounds: THREE.Box3[];
  objectBoundsCount: number;
  objectBoundsReady: boolean;
  readonly focusBounds: THREE.Box3;
  readonly viewDirection: THREE.Vector3;
  readonly viewFocus: THREE.Vector3;
  readonly focusSize: THREE.Vector3;
}

export type StageInfiniteGrid = THREE.Mesh<
  THREE.PlaneGeometry,
  THREE.ShaderMaterial
>;

const gridStates = new WeakMap<StageInfiniteGrid, StageInfiniteGridState>();

const vertexShader = /* glsl */ `
  varying vec3 stageGridWorldPosition;

  void main() {
    vec4 worldPosition = modelMatrix * vec4(position, 1.0);
    stageGridWorldPosition = worldPosition.xyz;
    gl_Position = projectionMatrix * viewMatrix * worldPosition;
  }
`;

const fragmentShader = /* glsl */ `
  uniform vec3 stageGridCameraPosition;
  uniform vec3 stageGridMinorColor;
  uniform vec3 stageGridMajorColor;
  uniform vec3 stageGridAxisColor;
  uniform vec2 stageGridFocusCenter;
  uniform vec2 stageGridFocusRange;
  varying vec3 stageGridWorldPosition;

  float stageGridLine(vec2 worldCoordinate, float spacing, float width) {
    vec2 coordinate = worldCoordinate / spacing;
    vec2 derivative = max(fwidth(coordinate), vec2(0.0001));
    vec2 distanceToLine =
      abs(fract(coordinate - 0.5) - 0.5) / derivative;
    float nearestLine = min(distanceToLine.x, distanceToLine.y);
    return 1.0 - smoothstep(width, width + 1.0, nearestLine);
  }

  float stageGridAxis(float coordinate) {
    float derivative = max(fwidth(coordinate), 0.0001);
    return 1.0 - smoothstep(derivative, derivative * 2.5, abs(coordinate));
  }

  void main() {
    vec2 worldCoordinate = stageGridWorldPosition.xz;
    float minorLine = stageGridLine(
      worldCoordinate,
      ${STAGE_GRID_MINOR_SPACING.toFixed(1)},
      0.35
    );
    float majorLine = stageGridLine(
      worldCoordinate,
      ${STAGE_GRID_MAJOR_SPACING.toFixed(1)},
      0.65
    );

    // Suppress sub-pixel minor cells before they shimmer or form moire.
    vec2 minorDerivative = fwidth(
      worldCoordinate / ${STAGE_GRID_MINOR_SPACING.toFixed(1)}
    );
    float minorVisibility = 1.0 - smoothstep(
      0.35,
      0.8,
      max(minorDerivative.x, minorDerivative.y)
    );
    minorLine *= minorVisibility;

    float xAxis = stageGridAxis(stageGridWorldPosition.z);
    float zAxis = stageGridAxis(stageGridWorldPosition.x);
    float axisLine = max(xAxis, zAxis);
    float distanceFromCamera = distance(
      worldCoordinate,
      stageGridCameraPosition.xz
    );
    float distanceFade = 1.0 - smoothstep(
      ${STAGE_GRID_FADE_START.toFixed(1)},
      ${STAGE_GRID_FADE_END.toFixed(1)},
      distanceFromCamera
    );
    float distanceFromFocus = distance(
      worldCoordinate,
      stageGridFocusCenter
    );
    float focusFade = 1.0 - smoothstep(
      stageGridFocusRange.x,
      stageGridFocusRange.y,
      distanceFromFocus
    );
    float clarityFade = max(focusFade, distanceFade * 0.28);

    float minorAlpha = minorLine * 0.24;
    float majorAlpha = majorLine * 0.48;
    float axisAlpha = axisLine * 0.68;
    float alpha = max(max(minorAlpha, majorAlpha), axisAlpha) * clarityFade;
    if (alpha < 0.002) discard;

    vec3 color = mix(stageGridMinorColor, stageGridMajorColor, majorLine);
    color = mix(color, stageGridAxisColor, axisLine);
    gl_FragColor = vec4(color, alpha);
  }
`;

/**
 * Creates a viewport-only world-space grid. The plane is moved with each
 * rendering camera while the shader samples world coordinates, so cells and
 * axes remain fixed in the scene and the finite carrier plane is never seen.
 */
export function createStageInfiniteGrid(): StageInfiniteGrid {
  const state: StageInfiniteGridState = {
    cameraPosition: { value: new THREE.Vector3() },
    focusCenter: { value: new THREE.Vector2() },
    focusRange: {
      value: new THREE.Vector2(
        STAGE_GRID_FOCUS_MIN_RADIUS,
        STAGE_GRID_FOCUS_MIN_RADIUS + STAGE_GRID_FOCUS_FEATHER,
      ),
    },
    viewProjection: new THREE.Matrix4(),
    frustum: new THREE.Frustum(),
    objectBounds: [],
    objectBoundsCount: 0,
    objectBoundsReady: false,
    focusBounds: new THREE.Box3(),
    viewDirection: new THREE.Vector3(),
    viewFocus: new THREE.Vector3(),
    focusSize: new THREE.Vector3(),
  };
  const material = new THREE.ShaderMaterial({
    uniforms: {
      stageGridCameraPosition: state.cameraPosition,
      stageGridMinorColor: { value: new THREE.Color(0x3a3a3a) },
      stageGridMajorColor: { value: new THREE.Color(0x5a5a5a) },
      stageGridAxisColor: { value: new THREE.Color(0x7a7a7a) },
      stageGridFocusCenter: state.focusCenter,
      stageGridFocusRange: state.focusRange,
    },
    vertexShader,
    fragmentShader,
    transparent: true,
    depthTest: true,
    depthWrite: false,
    side: THREE.DoubleSide,
  });
  material.toneMapped = false;
  const grid: StageInfiniteGrid = new THREE.Mesh(
    new THREE.PlaneGeometry(STAGE_GRID_EXTENT, STAGE_GRID_EXTENT),
    material,
  );
  grid.rotation.x = -Math.PI / 2;
  // Draw before other transparent scene content so transparent subjects can
  // still blend over the helper grid after the opaque depth pass.
  grid.renderOrder = -10;
  gridStates.set(grid, state);
  return grid;
}

/** Collects animated object bounds once for all camera passes in this frame. */
export function updateStageInfiniteGridObjects(
  grid: StageInfiniteGrid,
  objects: THREE.Object3D,
) {
  const state = gridStates.get(grid);
  if (!state) throw new Error("Unknown Director Stage infinite grid");
  let count = 0;
  for (const child of objects.children) {
    if (!child.visible) continue;
    const bounds = state.objectBounds[count] ?? new THREE.Box3();
    bounds.setFromObject(child);
    if (bounds.isEmpty()) continue;
    state.objectBounds[count] = bounds;
    count += 1;
  }
  state.objectBoundsCount = count;
  state.objectBoundsReady = true;
}

/** Updates live uniforms and recenters the carrier plane without React work. */
export function updateStageInfiniteGrid(
  grid: StageInfiniteGrid,
  camera: THREE.Camera,
) {
  const state = gridStates.get(grid);
  if (!state) throw new Error("Unknown Director Stage infinite grid");
  camera.getWorldPosition(state.cameraPosition.value);
  state.focusCenter.value.set(
    state.cameraPosition.value.x,
    state.cameraPosition.value.z,
  );
  state.focusRange.value.set(
    STAGE_GRID_FOCUS_MIN_RADIUS,
    STAGE_GRID_FOCUS_MIN_RADIUS + STAGE_GRID_FOCUS_FEATHER,
  );

  if (state.objectBoundsReady) {
    camera.updateWorldMatrix(true, false);
    state.viewProjection.multiplyMatrices(
      camera.projectionMatrix,
      camera.matrixWorldInverse,
    );
    state.frustum.setFromProjectionMatrix(state.viewProjection);
    camera.getWorldDirection(state.viewDirection);
    const groundDistance =
      Math.abs(state.viewDirection.y) > 0.0001
        ? -state.cameraPosition.value.y / state.viewDirection.y
        : STAGE_GRID_FOCUS_FALLBACK_DISTANCE;
    const focusDistance = THREE.MathUtils.clamp(
      Number.isFinite(groundDistance) && groundDistance > 0
        ? groundDistance
        : STAGE_GRID_FOCUS_FALLBACK_DISTANCE,
      0,
      STAGE_GRID_FOCUS_MAX_DISTANCE,
    );
    state.viewFocus
      .copy(state.cameraPosition.value)
      .addScaledVector(state.viewDirection, focusDistance);
    state.viewFocus.y = STAGE_GROUND_LEVEL;
    state.focusBounds.makeEmpty();
    state.focusBounds.expandByPoint(state.viewFocus);
    for (let index = 0; index < state.objectBoundsCount; index += 1) {
      const bounds = state.objectBounds[index]!;
      if (state.frustum.intersectsBox(bounds)) state.focusBounds.union(bounds);
    }
    state.focusBounds.getCenter(state.viewFocus);
    state.focusBounds.getSize(state.focusSize);
    state.focusCenter.value.set(state.viewFocus.x, state.viewFocus.z);
    const focusRadius = THREE.MathUtils.clamp(
      Math.hypot(state.focusSize.x, state.focusSize.z) * 0.5 + 3,
      STAGE_GRID_FOCUS_MIN_RADIUS,
      STAGE_GRID_FOCUS_MAX_RADIUS,
    );
    state.focusRange.value.set(
      focusRadius,
      focusRadius + STAGE_GRID_FOCUS_FEATHER,
    );
  }

  const carrierX =
    (state.cameraPosition.value.x + state.focusCenter.value.x) * 0.5;
  const carrierZ =
    (state.cameraPosition.value.z + state.focusCenter.value.y) * 0.5;
  grid.position.set(
    Math.round(carrierX / STAGE_GRID_MAJOR_SPACING) * STAGE_GRID_MAJOR_SPACING,
    0,
    Math.round(carrierZ / STAGE_GRID_MAJOR_SPACING) * STAGE_GRID_MAJOR_SPACING,
  );
}
