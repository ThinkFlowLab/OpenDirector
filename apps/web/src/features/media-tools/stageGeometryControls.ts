import {
  TransformControls,
  TransformControlsGizmo,
} from "three/addons/controls/TransformControls.js";

/** Removes the translate gizmo's center view-plane handle. Unlike the plane
 * quads (showXY/showYZ/showXZ hide their visuals and pickers together), the
 * controls offer no toggle for the center: the "XYZ" picker mesh must be
 * dropped from the group itself so only the axis arrows stay grabbable, and
 * its visible octahedron marker goes with it so nothing dead-looking remains.
 * Only the translate handle groups are iterated; the rotate groups have no
 * exact-"XYZ" child anyway, and the scale groups never show on this
 * fixed-mode instance. */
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
