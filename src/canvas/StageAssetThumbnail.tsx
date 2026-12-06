import { useEffect, useRef } from "react";
import * as THREE from "three";
import { buildStageObject } from "./stageObjects.ts";
import type { StageObject } from "./stageDocument.ts";
export function StageAssetThumbnail({ kind }: { kind: StageObject["kind"] }) {
  const mount = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      return;
    }
    renderer.setSize(240, 200);
    renderer.setPixelRatio(1);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    const scene = new THREE.Scene();
    scene.background = new THREE.Color("#111111");
    scene.add(new THREE.HemisphereLight(0xffffff, 0x777777, 2.5));
    const key = new THREE.DirectionalLight(0xffffff, 3);
    key.position.set(3, 5, 4);
    scene.add(key);
    const object = buildStageObject({
      id: "preview",
      kind,
      name: "",
      color: "#a5aea2",
      position: { x: 0, y: 0, z: 0 },
      rotation: { x: 0, y: 0, z: 0 },
      scale: { x: 1, y: 1, z: 1 },
      keyframes: [],
      motionClips: [],
    });
    scene.add(object);
    const floor = new THREE.Mesh(
      new THREE.CircleGeometry(1.3, 48),
      new THREE.MeshStandardMaterial({ color: "#393939", roughness: 1 }),
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.02;
    scene.add(floor);
    const camera = new THREE.PerspectiveCamera(35, 1.2, 0.1, 30);
    camera.position.set(2, 1.7, 4);
    camera.lookAt(0, 0.85, 0);
    renderer.render(scene, camera);
    const image = new Image();
    image.src = renderer.domElement.toDataURL();
    image.alt = "";
    mount.current?.append(image);
    scene.traverse((child) => {
      if (child instanceof THREE.Mesh) {
        child.geometry.dispose();
        (Array.isArray(child.material)
          ? child.material
          : [child.material]
        ).forEach((m) => m.dispose());
      }
    });
    renderer.dispose();
    return () => image.remove();
  }, [kind]);
  return <div className="cw-stage-asset-image" ref={mount} />;
}
