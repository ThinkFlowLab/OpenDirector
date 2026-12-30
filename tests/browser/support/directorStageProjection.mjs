const DEFAULT_CAMERA = {
  eye: { x: 8, y: 6, z: 10 },
  target: { x: 0, y: 1, z: 0 },
  fov: 45,
};
const sub3 = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const cross3 = (a, b) => ({
  x: a.y * b.z - a.z * b.y,
  y: a.z * b.x - a.x * b.z,
  z: a.x * b.y - a.y * b.x,
});
const dot3 = (a, b) => a.x * b.x + a.y * b.y + a.z * b.z;
const normalize3 = (a) => {
  const length = Math.hypot(a.x, a.y, a.z);
  return { x: a.x / length, y: a.y / length, z: a.z / length };
};
const VIEW_BASIS = (() => {
  const forward = normalize3(sub3(DEFAULT_CAMERA.target, DEFAULT_CAMERA.eye));
  const right = normalize3(cross3(forward, { x: 0, y: 1, z: 0 }));
  return { forward, right, up: normalize3(cross3(right, forward)) };
})();
export function projectToViewport(point, box) {
  const view = sub3(point, DEFAULT_CAMERA.eye);
  const depth = dot3(view, VIEW_BASIS.forward);
  const halfHeight = depth * Math.tan((DEFAULT_CAMERA.fov * Math.PI) / 360);
  const halfWidth = halfHeight * (box.width / box.height);
  return {
    x: box.x + ((dot3(view, VIEW_BASIS.right) / halfWidth + 1) / 2) * box.width,
    y: box.y + ((1 - dot3(view, VIEW_BASIS.up) / halfHeight) / 2) * box.height,
  };
}

export function groundPointAt(box, xFraction, yFraction) {
  const { forward, right, up } = VIEW_BASIS;
  const nx = xFraction * 2 - 1;
  const ny = 1 - yFraction * 2;
  const halfHeight = Math.tan((DEFAULT_CAMERA.fov * Math.PI) / 360);
  const halfWidth = halfHeight * (box.width / box.height);
  const direction = normalize3({
    x: forward.x + right.x * halfWidth * nx + up.x * halfHeight * ny,
    y: forward.y + right.y * halfWidth * nx + up.y * halfHeight * ny,
    z: forward.z + right.z * halfWidth * nx + up.z * halfHeight * ny,
  });
  const distance = -DEFAULT_CAMERA.eye.y / direction.y;
  return {
    x: DEFAULT_CAMERA.eye.x + direction.x * distance,
    z: DEFAULT_CAMERA.eye.z + direction.z * distance,
  };
}
