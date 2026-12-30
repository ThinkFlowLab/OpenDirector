import { Box3, LoadingManager, Mesh, Texture, Vector3 } from "three";
import { GLTFExporter } from "three/addons/exporters/GLTFExporter.js";
import { FBXLoader } from "three/addons/loaders/FBXLoader.js";
import { OBJLoader } from "three/addons/loaders/OBJLoader.js";
import { disposeObject } from "./stageThreeScene.ts";

export async function staticModelGlb(bytes: ArrayBuffer, fbx: boolean): Promise<ArrayBuffer> {
  const manager = new LoadingManager();
  const urls = new Set<string>();
  const textures = new Set<Texture>();
  manager.setURLModifier(url => {
    if (url.startsWith("blob:")) urls.add(url);
    else if (!url.startsWith("data:image/")) throw new Error();
    return url;
  });
  const root = fbx
    ? new FBXLoader(manager).parse(bytes, "")
    : new OBJLoader().parse(new TextDecoder().decode(bytes));
  if (fbx) root.scale.multiplyScalar((root.userData.unitScaleFactor ?? 1) / 100);
  root.updateMatrixWorld(true);
  try {
    const bounds = new Box3();
    root.traverse(node => {
      if (!(node instanceof Mesh) || !(node.geometry.getAttribute("position")?.count >= 3)) return;
      bounds.expandByObject(node);
      for (const material of [node.material].flat())
        for (const value of Object.values(material))
          if (value instanceof Texture) textures.add(value);
    });
    if (bounds.isEmpty() || !Number.isFinite(bounds.getSize(new Vector3()).length()))
      throw new Error();
    await Promise.all([...textures].map(texture => {
      if (!(texture.image instanceof HTMLImageElement)) throw new Error();
      return texture.image.decode();
    }));
    const data = await new GLTFExporter().parseAsync(root, {binary: true});
    if (!(data instanceof ArrayBuffer)) throw new Error();
    return data;
  } finally {
    urls.forEach(url => URL.revokeObjectURL(url));
    textures.forEach(texture => texture.dispose());
    disposeObject(root);
  }
}
