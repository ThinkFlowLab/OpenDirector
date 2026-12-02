"""3D blockout frames: a gray scene proxy from estimated depth and cameras, and posed body meshes.

Cameras follow the OpenCV convention (x right, y down, z forward) with
world-to-camera extrinsics [R | t]. The scene keeps the depth model's unit;
bodies arrive in meters in each frame's camera and are brought into that unit
by a ratio measured against the depth of the person's own pixels.
"""
import io
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

from opendirector.domain.capabilities import BodyCapture, CameraTrack, Tracks
from opendirector.domain.projects import ProjectError
from opendirector.media.rasterizer import face_normals, rasterize

SCENE_STEP = 4
SCENE_SEAM = 0.12
SCENE_KEYFRAMES = 8
SCENE_SMOOTHING = 3
SCENE_PRIORITY = 1.03
MIN_CONFIDENCE = 1.05
MASK_GROWTH = 5
HELD_MARGIN = 0.2
HELD_DEPTH = 1.08
SCENE_ALBEDO = np.array([0.86, 0.86, 0.87])
BACKGROUND = np.array([0.93, 0.93, 0.94])
PEOPLE = ((0.86, 0.17, 0.12), (0.16, 0.42, 0.86), (0.93, 0.68, 0.10), (0.18, 0.62, 0.32),
          (0.58, 0.30, 0.80), (0.92, 0.45, 0.14), (0.12, 0.66, 0.70), (0.86, 0.34, 0.62))
LIGHT = np.array([-0.3, -0.45, -1.0]) / np.linalg.norm([-0.3, -0.45, -1.0])
AMBIENT, DIFFUSE = 0.5, 0.5
EDGE_DEPTH = 0.035
EDGE_CREASE = 0.5


@dataclass(frozen=True)
class Camera:
    """One frame's square-pixel pinhole camera: intrinsics 3x3 and world-to-camera rotation and translation."""
    intrinsics: np.ndarray
    rotation: np.ndarray
    translation: np.ndarray


def square_intrinsics(intrinsics, source_size, target_size) -> np.ndarray:
    """Intrinsics for target_size with the focal length of the longer side on both axes and a centered principal point."""
    (source_width, source_height), (width, height) = source_size, target_size
    focal = (intrinsics[0, 0] * width / source_width if width >= height else intrinsics[1, 1] * height / source_height)
    return np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]], dtype=np.float64)


def _quaternion(rotation):
    m = rotation
    trace = np.trace(m)
    if trace > 0:
        s = 2 * np.sqrt(trace + 1)
        q = np.array([s / 4, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s])
    else:
        i = int(np.argmax(np.diag(m)))
        j, k = (i + 1) % 3, (i + 2) % 3
        s = 2 * np.sqrt(1 + m[i, i] - m[j, j] - m[k, k])
        q = np.empty(4)
        q[0] = (m[k, j] - m[j, k]) / s
        q[1 + i] = s / 4
        q[1 + j] = (m[j, i] + m[i, j]) / s
        q[1 + k] = (m[k, i] + m[i, k]) / s
    return q / np.linalg.norm(q)


def _rotation(q):
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _slerp(a, b, weight):
    dot = float(np.dot(a, b))
    if dot < 0:
        b, dot = -b, -dot
    if dot > 0.9995:
        return (1 - weight) * a + weight * b
    angle = np.arccos(dot)
    return (np.sin((1 - weight) * angle) * a + np.sin(weight * angle) * b) / np.sin(angle)


def frame_poses(frame_indices, extrinsics, count) -> list[tuple[np.ndarray, np.ndarray]]:
    """World-to-camera (R, t) for every frame 0..count-1: estimated frames as given, others interpolated
    spherically in rotation and linearly in camera center, and held beyond the first and last estimate."""
    extrinsics = np.asarray(extrinsics, dtype=np.float64)
    rotations = extrinsics[:, :, :3]
    centers = -np.einsum('nji,nj->ni', rotations, extrinsics[:, :, 3])
    quaternions = [_quaternion(item) for item in rotations]
    indices = list(frame_indices)
    poses = []
    for frame in range(count):
        upper = int(np.searchsorted(indices, frame))
        if upper < len(indices) and indices[upper] == frame:
            rotation, center = rotations[upper], centers[upper]
        elif upper == 0 or upper == len(indices):
            nearest = 0 if upper == 0 else len(indices) - 1
            rotation, center = rotations[nearest], centers[nearest]
        else:
            lower = upper - 1
            weight = (frame - indices[lower]) / (indices[upper] - indices[lower])
            rotation = _rotation(_slerp(quaternions[lower], quaternions[upper], weight))
            center = (1 - weight) * centers[lower] + weight * centers[upper]
        poses.append((rotation, -rotation @ center))
    return poses


def _block_mean(values, valid, step):
    height, width = values.shape[0] // step * step, values.shape[1] // step * step
    values, valid = values[:height, :width], valid[:height, :width]
    shape = (height // step, step, width // step, step)
    weight = valid.reshape(shape).sum(axis=(1, 3))
    total = np.where(valid, values, 0).reshape(shape).sum(axis=(1, 3))
    return np.where(weight > step * step // 2, total / np.maximum(weight, 1), np.nan)


def _box(values, radius):
    padded = np.pad(values, radius, mode='edge')
    total = np.pad(padded.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    size = 2 * radius + 1
    return total[size:, size:] - total[:-size, size:] - total[size:, :-size] + total[:-size, :-size]


def smooth_depth(depth, valid, radius=SCENE_SMOOTHING):
    """Depth averaged in inverse depth over a box of valid pixels, twice; invalid pixels stay invalid."""
    inverse = np.where(valid, 1 / np.where(valid, depth, 1), 0)
    weight = valid.astype(np.float64)
    for _ in range(2):
        count = _box(weight, radius)
        inverse = np.where(count > 0, _box(inverse * weight, radius) / np.maximum(count, 1e-9), 0)
    return np.where(valid, 1 / np.where(inverse > 0, inverse, 1), np.nan)


def depth_mesh(depth, excluded, camera: Camera, step=SCENE_STEP, seam=SCENE_SEAM):
    """World vertices and triangles of a depth map, smoothed and sampled every step pixels; excluded
    pixels and cells whose corners differ in depth by more than the seam ratio stay open."""
    valid = np.isfinite(depth) & (depth > 0) & ~excluded
    grid = _block_mean(smooth_depth(depth.astype(np.float64), valid), valid, step)
    rows, cols = grid.shape
    v, u = np.mgrid[:rows, :cols]
    focal, cx, cy = camera.intrinsics[0, 0], camera.intrinsics[0, 2], camera.intrinsics[1, 2]
    u, v = (u + 0.5) * step, (v + 0.5) * step
    points = np.stack([(u - cx) / focal * grid, (v - cy) / focal * grid, grid], axis=-1).reshape(-1, 3)
    world = (points - camera.translation) @ camera.rotation
    index = np.arange(rows * cols).reshape(rows, cols)
    a, b, c, d = index[:-1, :-1].ravel(), index[:-1, 1:].ravel(), index[1:, :-1].ravel(), index[1:, 1:].ravel()
    faces = np.concatenate([np.stack([a, b, c], 1), np.stack([b, d, c], 1)])
    z = grid.ravel()[faces]
    keep = np.isfinite(z).all(axis=1)
    faces, z = faces[keep], z[keep]
    faces = faces[z.max(axis=1) <= z.min(axis=1) * (1 + seam)]
    used, faces = np.unique(faces, return_inverse=True)
    return world[used], faces.reshape(-1, 3)


def grow(mask: np.ndarray, pixels: int) -> np.ndarray:
    """A boolean mask widened by about pixels in every direction."""
    if pixels <= 0 or not mask.any():
        return mask
    image = Image.fromarray(mask.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(2 * pixels + 1))
    return np.asarray(image) > 127


def resize_mask(mask: np.ndarray, width: int, height: int) -> np.ndarray:
    if mask.shape == (height, width):
        return mask
    image = Image.fromarray(mask.astype(np.uint8) * 255).resize((width, height), Image.Resampling.BILINEAR)
    return np.asarray(image) > 63


@dataclass(frozen=True)
class Scene:
    """World-space gray proxy: vertices, triangles, unit normals and the keyframe each vertex comes from."""
    vertices: np.ndarray
    faces: np.ndarray
    normals: np.ndarray
    keyframes: np.ndarray


def scene_proxy(depths, people_masks, cameras: list[Camera], keyframes, confidences=None) -> Scene:
    """Merge the depth meshes of the keyframes, with people (their masks and body silhouettes) and least-confident
    pixels cut out, into one world-space proxy."""
    vertices, faces, normals, sources, offset = [], [], [], [], 0
    for index in keyframes:
        depth = np.asarray(depths[index], dtype=np.float32)
        excluded = grow(resize_mask(people_masks[index], depth.shape[1], depth.shape[0]), MASK_GROWTH)
        if confidences is not None:
            excluded |= np.asarray(confidences[index], dtype=np.float32) < MIN_CONFIDENCE
        world, triangles = depth_mesh(depth, excluded, cameras[index])
        if not len(triangles):
            continue
        camera = cameras[index]
        local = world @ camera.rotation.T + camera.translation
        normals.append(face_normals(local, triangles) @ camera.rotation)
        vertices.append(world)
        sources.append(np.full(len(world), index))
        faces.append(triangles + offset)
        offset += len(world)
    if not faces:
        return Scene(np.zeros((0, 3)), np.zeros((0, 3), dtype=np.int64), np.zeros((0, 3)), np.zeros(0, dtype=np.int64))
    return Scene(np.concatenate(vertices), np.concatenate(faces), np.concatenate(normals), np.concatenate(sources))


def held_objects(depth, mask, margin=HELD_MARGIN, depth_slack=HELD_DEPTH) -> np.ndarray:
    """Pixels around a person (their box grown by margin of its size) no farther than the person's median depth
    times depth_slack: what they hold or what glares in front of them, which moves with them."""
    depth = np.asarray(depth, dtype=np.float32)
    height, width = depth.shape
    mask = resize_mask(mask, width, height)
    if not mask.any():
        return np.zeros((height, width), dtype=bool)
    rows, cols = np.nonzero(mask)
    grow_y, grow_x = (rows.max() - rows.min() + 1) * margin, (cols.max() - cols.min() + 1) * margin
    region = np.zeros((height, width), dtype=bool)
    region[max(0, int(rows.min() - grow_y)):int(rows.max() + grow_y) + 1, max(0, int(cols.min() - grow_x)):int(cols.max() + grow_x) + 1] = True
    return region & (depth <= np.median(depth[mask]) * depth_slack)


def keyframes_of(count: int, limit=SCENE_KEYFRAMES) -> list[int]:
    """Evenly spaced indices into count estimated frames, first and last included."""
    if count <= limit:
        return list(range(count))
    return sorted({round(item) for item in np.linspace(0, count - 1, limit)})


def depth_ratio(depth, mask, body_depth) -> tuple[float, int] | None:
    """Median of depth-model depth over body depth on the person's pixels the body also covers."""
    depth = np.asarray(depth, dtype=np.float64)
    height, width = depth.shape
    shared = resize_mask(mask, width, height) & np.isfinite(body_depth) & np.isfinite(depth) & (depth > 0)
    shared &= ~grow(~resize_mask(mask, width, height), 1)
    if shared.sum() < 24:
        return None
    return float(np.median(depth[shared] / body_depth[shared])), int(shared.sum())


def smooth_series(frames, values, count, window=2) -> np.ndarray:
    """Values measured at some frames as a per-frame series: a running median over window
    measurements on each side, interpolated between measurements and held beyond them."""
    if not len(frames):
        return np.full(count, np.nan)
    frames, values = np.asarray(frames), np.asarray(values, dtype=np.float64)
    order = np.argsort(frames)
    frames, values = frames[order], values[order]
    smoothed = np.array([np.median(values[max(0, i - window):i + window + 1]) for i in range(len(values))])
    return np.interp(np.arange(count), frames, smoothed)


def render_frame(scene: Scene, bodies, faces, camera: Camera, width: int, height: int, keyframe=None) -> np.ndarray:
    """An RGB uint8 frame of the gray scene and the bodies, given as (camera-space vertices, color) pairs.

    Where keyframe meshes overlap, the given keyframe's surface is drawn; the others fill its gaps."""
    rotation, translation, intrinsics = camera.rotation, camera.translation, camera.intrinsics
    local = scene.vertices @ rotation.T + translation
    if keyframe is not None:
        local = local * np.where(scene.keyframes == keyframe, 1.0, SCENE_PRIORITY)[:, None]
    layers = [(local, scene.faces, scene.normals @ rotation.T, SCENE_ALBEDO)]
    for vertices, color in bodies:
        layers.append((vertices, faces, face_normals(vertices, faces), np.asarray(color)))
    vertices = np.concatenate([layer[0] for layer in layers])
    offsets = np.cumsum([0] + [len(layer[0]) for layer in layers])
    triangles = np.concatenate([layer[1] + offsets[index] for index, layer in enumerate(layers)])
    normals = np.concatenate([layer[2] for layer in layers])
    albedo = np.concatenate([np.broadcast_to(layer[3], (len(layer[1]), 3)) for layer in layers])
    raster = rasterize(vertices, triangles, intrinsics, width, height)
    hit = raster.triangle >= 0
    owner = np.where(hit, raster.triangle, 0)
    light = rotation @ LIGHT
    shade = AMBIENT + DIFFUSE * np.clip(normals[owner] @ light, 0, 1)
    color = np.where(hit[..., None], albedo[owner] * shade[..., None], BACKGROUND)
    color *= _edges(raster.depth, normals[owner], hit)[..., None]
    return (np.clip(color, 0, 1) * 255 + 0.5).astype(np.uint8)


def _edges(depth, normals, hit):
    """Darkening factor for depth steps and creases, measured against the right and lower neighbors."""
    factor = np.ones(depth.shape)
    log = np.log(np.where(hit, depth, 1.0))
    for axis in (0, 1):
        ahead = [slice(None), slice(None)]
        behind = [slice(None), slice(None)]
        ahead[axis], behind[axis] = slice(1, None), slice(None, -1)
        ahead, behind = tuple(ahead), tuple(behind)
        both = hit[ahead] & hit[behind]
        step = both & (np.abs(log[ahead] - log[behind]) > EDGE_DEPTH)
        crease = both & (np.einsum('...i,...i->...', normals[ahead], normals[behind]) < EDGE_CREASE)
        rim = hit[ahead] != hit[behind]
        line = np.where(step | rim, 0.55, np.where(crease, 0.8, 1.0))
        far_side = np.where(log[ahead] >= log[behind], 1, 0)
        target = np.ones(depth.shape)
        target[ahead] = np.where(far_side == 1, line, 1.0)
        target[behind] = np.minimum(target[behind], np.where(far_side == 0, line, 1.0))
        factor = np.minimum(factor, target)
    return factor


WORKERS = 4
LAYOUT_FORMAT = 'opendirector.video-blockout.layout'
MIN_SHARED_PIXELS = 24


def decode_mask(counts, width: int, height: int) -> np.ndarray:
    """A COCO uncompressed RLE (column-major, starting with background) as a boolean [height, width] mask."""
    counts = np.asarray(counts, dtype=np.int64)
    if counts.sum() != width * height:
        raise ProjectError('分割结果与视频尺寸不一致。', 502)
    flat = np.repeat(np.arange(len(counts)) % 2 == 1, counts)
    return flat.reshape(width, height).T


def component_box(counts, width: int, height: int) -> tuple[float, float, float, float] | None:
    """The [x0, y0, x1, y1] box of the largest 4-connected part of an RLE mask, read from its runs."""
    ends = np.cumsum(counts)
    starts = ends - np.asarray(counts)
    segments = []
    for start, end in zip(starts[1::2], ends[1::2]):
        while start < end:
            column, row = divmod(int(start), height)
            stop = min(int(end), (column + 1) * height)
            segments.append((column, row, row + stop - start))
            start = stop
    if not segments:
        return None
    parent = list(range(len(segments)))

    def root(item):
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item
    previous, current, column = [], [], -1
    for index, (col, top, bottom) in enumerate(segments):
        if col != column:
            previous, current, column = (current if col == column + 1 else []), [], col
        for other in previous:
            if segments[other][1] < bottom and top < segments[other][2]:
                parent[root(index)] = root(other)
        current.append(index)
    sizes, boxes = {}, {}
    for index, (col, top, bottom) in enumerate(segments):
        key = root(index)
        sizes[key] = sizes.get(key, 0) + bottom - top
        x0, y0, x1, y1 = boxes.get(key, (col, top, col, bottom - 1))
        boxes[key] = (min(x0, col), min(y0, top), max(x1, col), max(y1, bottom - 1))
    return tuple(float(value) for value in boxes[max(sizes, key=sizes.get)])


def people_tracks(tracks: Tracks) -> Tracks:
    """Tracks with an identity for every instance (its slot when the tracker gives none) and boxes
    around each mask's largest part, so stray mask pixels do not stretch the person's crop."""
    identities = tracks.identities or tuple(tuple(range(len(frame))) for frame in tracks.frames)
    frames, kept_identities, boxes = [], [], []
    for counts, names in zip(tracks.frames, identities):
        kept = [(item, name, component_box(item, tracks.width, tracks.height)) for item, name in zip(counts, names)]
        kept = [entry for entry in kept if entry[2] is not None]
        frames.append(tuple(entry[0] for entry in kept))
        kept_identities.append(tuple(entry[1] for entry in kept))
        boxes.append(tuple(entry[2] for entry in kept))
    return replace(tracks, frames=tuple(frames), identities=tuple(kept_identities), boxes=tuple(boxes))


def frame_cameras(capture: CameraTrack, width: int, height: int, count: int):
    """Square-pixel cameras at the depth maps' size for the estimated frames, and at width x height for every frame."""
    intrinsics = np.asarray(capture.intrinsics, dtype=np.float64)
    extrinsics = np.asarray(capture.extrinsics, dtype=np.float64)
    maps = [Camera(square_intrinsics(matrix, (capture.width, capture.height), (capture.width, capture.height)),
                   pose[:, :3], pose[:, 3]) for matrix, pose in zip(intrinsics, extrinsics)]
    focal = [square_intrinsics(matrix, (capture.width, capture.height), (width, height))[0, 0] for matrix in intrinsics]
    frames = []
    for frame, (rotation, translation) in enumerate(frame_poses(capture.frame_indices, extrinsics, count)):
        length = float(np.interp(frame, capture.frame_indices, focal))
        frames.append(Camera(np.array([[length, 0, width / 2], [0, length, height / 2], [0, 0, 1]]), rotation, translation))
    return maps, frames


def _meshes(capture: BodyCapture | None):
    vertices, faces = {}, None
    for archive in (capture.meshes if capture else ()):
        with np.load(io.BytesIO(archive), allow_pickle=False) as values:
            faces, points = values['faces'].astype(np.int64), values['vertices']
            for row, (frame, identity) in enumerate(zip(values['frame_index'], values['id'])):
                vertices[(int(frame), int(identity))] = points[row]
    return vertices, faces


def _rounded(values, digits=4):
    return np.round(np.asarray(values, dtype=np.float64), digits).tolist()


def render_blockout(tracks: Tracks, capture: CameraTrack, bodies: BodyCapture | None, folder: Path, *, fps: float) -> dict:
    """Write one PNG per tracked frame of the 3D blockout into folder and return its layout record."""
    width, height, count = tracks.width, tracks.height, len(tracks.frames)
    with np.load(io.BytesIO(capture.maps), allow_pickle=False) as values:
        depth, confidence = values['depth'], values['conf']
    estimated = len(capture.frame_indices)
    if depth.shape != (estimated, capture.height, capture.width) or confidence.shape != depth.shape:
        raise ProjectError('相机估计结果与深度图不一致，请重试。', 502, code='tool_blockout_misaligned')
    if capture.frame_indices[-1] >= count:
        raise ProjectError('跟踪结果与相机估计的帧数不一致，无法逐帧对齐，请重试。', 502, code='tool_blockout_misaligned')
    map_cameras, cameras = frame_cameras(capture, width, height, count)
    masks = [{identity: decode_mask(counts, width, height) for identity, counts in zip(names, frame)}
             for names, frame in zip(tracks.identities, tracks.frames)]
    people = [np.any(list(frame.values()), axis=0) if frame else np.zeros((height, width), dtype=bool) for frame in masks]
    keyframes = keyframes_of(estimated)

    vertices, faces = _meshes(bodies)
    records = {(int(body['frame_index']), int(body['id'])): body for body in (bodies.bodies if bodies else ())}
    placed = {key: vertices[key].astype(np.float64) + np.asarray(body['camera_translation'], dtype=np.float64)
              for key, body in records.items() if key in vertices}
    samples, covered = {}, []
    for slot, frame in enumerate(capture.frame_indices):
        cut = resize_mask(people[frame], capture.width, capture.height)
        for identity in masks[frame]:
            cut |= held_objects(depth[slot], masks[frame][identity])
            if (frame, identity) not in placed:
                continue
            raster = rasterize(placed[(frame, identity)], faces, map_cameras[slot].intrinsics, capture.width, capture.height)
            cut |= raster.triangle >= 0
            found = depth_ratio(depth[slot], masks[frame][identity], raster.depth)
            if found:
                samples.setdefault(identity, []).append((frame, found[0]))
        covered.append(cut)
    scene = scene_proxy(depth, covered, map_cameras, keyframes, confidence)
    ratios = [ratio for values in samples.values() for _, ratio in values]
    overall = float(np.median(ratios)) if ratios else None
    identities = sorted({identity for _, identity in placed}, key=lambda name: (min(f for f, i in placed if i == name), name))
    series = {}
    for identity in identities:
        measured = samples.get(identity, [])
        series[identity] = (smooth_series([f for f, _ in measured], [r for _, r in measured], count) if measured
                            else np.full(count, overall if overall else 1.0))
    colors = {identity: PEOPLE[index % len(PEOPLE)] for index, identity in enumerate(identities)}
    folder.mkdir()

    def draw(frame):
        shown = [(placed[(frame, identity)] * series[identity][frame], colors[identity])
                 for identity in masks[frame] if (frame, identity) in placed]
        nearest = min(keyframes, key=lambda slot: abs(capture.frame_indices[slot] - frame))
        image = render_frame(scene, shown, faces if faces is not None else np.zeros((0, 3), dtype=np.int64),
                             cameras[frame], width, height, keyframe=nearest)
        Image.fromarray(image).save(folder / f'{frame:05d}.png', compress_level=1)

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        list(pool.map(draw, range(count)))

    meters = 1 / overall if overall else None
    unit = meters or 1.0
    camera_frames = [{'frame': frame, 'estimated': frame in capture.frame_indices,
                      'intrinsics': _rounded(camera.intrinsics, 3),
                      'extrinsics': _rounded(np.concatenate([camera.rotation, camera.translation[:, None] * unit], 1), 5)}
                     for frame, camera in enumerate(cameras)]
    tracks_out = []
    for identity in identities:
        entries = []
        for frame in range(count):
            body = records.get((frame, identity))
            if body is None or (frame, identity) not in placed:
                continue
            correction = float(series[identity][frame] * meters) if meters else 1.0
            root = np.asarray(body['camera_translation'], dtype=np.float64) * correction
            camera = cameras[frame]
            world = camera.rotation.T @ (root - camera.translation * unit)
            entries.append({'frame': frame, 'box': _rounded(body['box'], 1),
                            'cameraTranslation': _rounded(body['camera_translation']), 'depthCorrection': round(correction, 4),
                            'worldRoot': _rounded(world), 'globalRotation': _rounded(body['global_rotation']),
                            'bodyPose': _rounded(body['body_pose']), 'handPose': _rounded(body['hand_pose']),
                            'shape': _rounded(body['shape']), 'skeletonScale': _rounded(body['scale']),
                            'keypoints3d': _rounded(body['keypoints_3d'])})
        tracks_out.append({'id': identity, 'color': '#%02x%02x%02x' % tuple(round(value * 255) for value in colors[identity]),
                           'frames': entries})
    spread = (np.percentile(np.asarray(ratios) * meters, [10, 50, 90]).round(4).tolist() if meters else None)
    return {
        'format': LAYOUT_FORMAT, 'version': 1, 'frames': count, 'fps': fps, 'width': width, 'height': height,
        'camera': {'model': capture.model, 'axes': 'opencv', 'extrinsics': 'world_to_camera', 'world': 'first_frame_camera',
                   'unit': 'meter' if meters else 'depth_model_unit', 'metersPerDepthUnit': round(meters, 6) if meters else None,
                   'estimatedFrames': list(capture.frame_indices), 'frames': camera_frames},
        'scene': {'keyframes': [capture.frame_indices[slot] for slot in keyframes], 'triangles': int(len(scene.faces)),
                  'gridPixels': SCENE_STEP, 'minimumConfidence': MIN_CONFIDENCE},
        'alignment': {'samples': len(ratios), 'correctionPercentiles': {'p10': spread[0], 'p50': spread[1], 'p90': spread[2]}
                      if spread else None},
        'people': {'model': bodies.model if bodies else None, 'keypointNames': list(bodies.keypoint_names) if bodies else [],
                   'tracks': tracks_out},
    }


def layout_json(layout: dict) -> bytes:
    return json.dumps(layout, ensure_ascii=False, separators=(',', ':')).encode()
