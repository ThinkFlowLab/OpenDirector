import {
  TransformControls,
  TransformControlsGizmo,
} from "three/addons/controls/TransformControls.js";

export function removeStageCenterHandle(controls: TransformControls) {
  const gizmo = controls
    .getHelper()
    .children.find(
      (child): child is TransformControlsGizmo =>
        child instanceof TransformControlsGizmo,
    );
  if (!gizmo) return;
  const { gizmo: handles, picker } = gizmo;
  for (const group of [handles.translate, picker.translate])
    for (const child of [...group.children])
      if (child.name === "XYZ") group.remove(child);
}
