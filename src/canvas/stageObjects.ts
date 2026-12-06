import * as THREE from "three";
import type { StageObject } from "./stageDocument.ts";

export function buildStageObject(value: StageObject): THREE.Group {
  const group = new THREE.Group();
  group.userData.objectId = value.id;
  const body = new THREE.MeshStandardMaterial({
    color: value.color,
    roughness: 0.72,
    metalness: 0.12,
  });
  const joint = new THREE.MeshStandardMaterial({
    color: "#303631",
    roughness: 0.8,
  });
  const part = (
    parent: THREE.Object3D,
    geometry: THREE.BufferGeometry,
    material: THREE.Material,
    position: number[],
    scale?: number[],
  ) => {
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.set(position[0]!, position[1]!, position[2]!);
    if (scale) mesh.scale.set(scale[0]!, scale[1]!, scale[2]!);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  };
  const ellipsoid = (
    parent: THREE.Object3D,
    at: number[],
    scale: number[],
    material: THREE.Material = body,
  ) => part(parent, new THREE.SphereGeometry(1, 20, 14), material, at, scale);
  const bone = (
    parent: THREE.Object3D,
    name: string,
    x: number,
    y: number,
    z = 0,
  ) => {
    const result = new THREE.Bone();
    result.name = name;
    result.position.set(x, y, z);
    parent.add(result);
    return result;
  };
  if (value.kind === "box")
    part(group, new THREE.BoxGeometry(1, 1, 1), body, [0, 0.5, 0]);
  else if (value.kind === "sphere")
    part(group, new THREE.SphereGeometry(0.6, 32, 24), body, [0, 0.6, 0]);
  else {
    const hips = bone(group, "hips", 0, 0.9);
    ellipsoid(hips, [0, 0.02, 0], [0.2, 0.13, 0.13], joint);
    ellipsoid(hips, [0, 0.14, 0], [0.16, 0.17, 0.11]);
    const chest = new THREE.LatheGeometry(
      [
        new THREE.Vector2(0.12, 0.2),
        new THREE.Vector2(0.18, 0.28),
        new THREE.Vector2(0.245, 0.43),
        new THREE.Vector2(0.23, 0.51),
        new THREE.Vector2(0.12, 0.55),
      ],
      24,
    );
    part(hips, chest, body, [0, 0, 0], [1, 1, 0.6]);
    ellipsoid(hips, [0, 0.28, 0.09], [0.125, 0.09, 0.04]);
    part(
      hips,
      new THREE.CylinderGeometry(0.055, 0.065, 0.12, 16),
      joint,
      [0, 0.59, 0],
    );
    ellipsoid(hips, [0, 0.75, 0], [0.115, 0.16, 0.115]);
    ellipsoid(hips, [0, 0.735, 0.089], [0.078, 0.101, 0.044]);
    ellipsoid(hips, [0, 0.74, 0.126], [0.026, 0.037, 0.025]);
    for (const [side, sign] of [
      ["left", -1],
      ["right", 1],
    ] as const) {
      const hip = bone(hips, `${side}Hip`, sign * 0.115, 0);
      ellipsoid(hip, [0, -0.025, 0], [0.105, 0.1, 0.1], joint);
      ellipsoid(hip, [0, -0.2, 0], [0.107, 0.225, 0.1]);
      const knee = bone(hip, `${side}Knee`, 0, -0.42);
      ellipsoid(knee, [0, 0, 0], [0.073, 0.075, 0.075], joint);
      ellipsoid(knee, [0, -0.19, -0.01], [0.078, 0.19, 0.072]);
      ellipsoid(knee, [0, -0.365, 0], [0.05, 0.055, 0.055], joint);
      ellipsoid(knee, [0, -0.425, 0.055], [0.075, 0.055, 0.14]);
      const shoulder = bone(hips, `${side}Shoulder`, sign * 0.275, 0.47);
      ellipsoid(shoulder, [0, -0.01, 0], [0.105, 0.1, 0.1], joint);
      ellipsoid(shoulder, [sign * 0.012, -0.045, 0], [0.105, 0.105, 0.107]);
      ellipsoid(shoulder, [sign * 0.01, -0.18, 0], [0.071, 0.145, 0.069]);
      const elbow = bone(shoulder, `${side}Elbow`, sign * 0.015, -0.32);
      ellipsoid(elbow, [0, 0, 0], [0.055, 0.058, 0.055], joint);
      ellipsoid(elbow, [0, -0.135, 0], [0.06, 0.128, 0.055]);
      ellipsoid(elbow, [0, -0.28, 0], [0.043, 0.045, 0.043], joint);
      ellipsoid(elbow, [0, -0.345, 0.005], [0.047, 0.078, 0.028]);
      ellipsoid(elbow, [-sign * 0.05, -0.326, 0.01], [0.018, 0.04, 0.022]);
    }
  }
  group.position.set(value.position.x, value.position.y, value.position.z);
  group.rotation.set(value.rotation.x, value.rotation.y, value.rotation.z);
  group.scale.set(value.scale.x, value.scale.y, value.scale.z);
  return group;
}
