"""Platform-independent spatial instruction checks and allocation accounting.

Only typed data reaches the application-owned Three.js renderer. No JavaScript
or GLSL supplied by a model is evaluated, including nested texture content.
"""
from collections import defaultdict
from math import dist, cos, pi
import re

from opendirector_contracts import ContractError

SCHEMA = 'urn:opendirector:contracts:v1:motion#/$defs/'
POLICY = {
    'version': 'motion-spatial-v1', 'threeVersion': '0.187.0',
    'shaderVersion': 'motion-particles-v1',
    'colorPipeline': 'linear-rgba8-straight-srgb-v1',
    'maxViewports': 8, 'maxActiveViewports': 4, 'maxObjects': 128,
    'maxTriangles': 200000, 'maxGeometryTriangles': 32768,
    'maxParticles': 16384, 'maxSystemParticles': 8192,
    'maxSurfaceCalls': 256, 'maxTexturePixels': 33554432,
    'maxGpuBytes': 268435456, 'maxGpuTextureBytes': 134217728,
    'maxOffscreenPixels': 8294400,
    'maxLights': 4,
}
from .operations import SPATIAL_RANGES as PROPERTIES, VECTOR_PROPERTIES, SPATIAL_EASES


def require(valid, code, message, index=None):
    if not valid:
        raise ContractError(code, message, '' if index is None else f'/source/calls/{index}')


def triangles(geometry):
    """Conservative counts matching the fixed geometry constructors."""
    n = geometry['segments']
    return {'plane': 2, 'box': 12, 'sphere': 2*n*n,
            'cylinder': 4*n, 'cone': 4*n, 'torus': 2*n*n,
            'knot': 2*n*n, 'orbit': 0}[geometry['type']]


def validate_spatial(calls, bundle, catalog):
    # Imported lazily: the main parser also calls this module.
    from .program import FRAME, number, color
    layers = {layer['id']: layer for layer in bundle['scene']['layers']}
    groups = {layer['parentId'] for layer in layers.values() if layer['parentId']}
    views, objects, segments = {}, {}, defaultdict(list)
    used = set()
    counts = {'triangles': 0, 'particles': 0, 'surfaces': 0, 'texturePixels': 0}
    lights = defaultdict(int)
    for index, (op, args) in enumerate(calls):
        if op not in {'viewport', 'object', 'spatial'}:
            continue
        layer_id = args[0]
        require(isinstance(layer_id, str) and layer_id in layers,
                'MOTION_LAYER_ID', '空间指令需要已登记的图层。', index)
        if op == 'viewport':
            catalog.validate(SCHEMA+'SpatialCamera', args[1])
            require(layer_id not in views and layer_id not in groups,
                    'MOTION_SPATIAL_VIEWPORT', '视口必须唯一且属于叶图层。', index)
            camera = args[1]
            require(camera['near'] < camera['far'] and dist(camera['position'], camera['target']) > .000001,
                    'MOTION_SPATIAL_CAMERA', '相机裁切范围或视线无效。', index)
            direction = [b-a for a, b in zip(camera['position'], camera['target'])]
            u = camera['up']
            cross = [direction[1]*u[2]-direction[2]*u[1], direction[2]*u[0]-direction[0]*u[2], direction[0]*u[1]-direction[1]*u[0]]
            require(sum(v*v for v in cross) > 1e-12,
                    'MOTION_SPATIAL_CAMERA', '相机 up 不能为零或与视线平行。', index)
            views[layer_id] = camera
        elif op == 'object':
            target, spec = args[1:]
            catalog.validate(SCHEMA+'SpatialObject', spec)
            require(isinstance(target, str) and target != 'camera' and
                    re.fullmatch(r'[a-z][a-z0-9-]{0,63}', target) and (layer_id, target) not in objects,
                    'MOTION_SPATIAL_OBJECT', '内部对象 ID 无效、重复或使用保留名称。', index)
            objects[layer_id, target] = spec
            if spec['kind'] == 'light':
                lights[layer_id] += 1
                require(spec['pose']['rotation'] == [0, 0, 0] and spec['pose']['scale'] == 1,
                        'MOTION_SPATIAL_OBJECT', '灯光使用位置及固定朝向，不接受旋转或缩放。', index)
            if spec['kind'] in {'mesh', 'plane'}:
                require(spec['kind'] != 'plane' or spec['geometry']['type'] == 'plane',
                        'MOTION_SPATIAL_OBJECT', '平面对象需要平面几何体。', index)
                require(spec['geometry']['type'] != 'orbit' or
                        (spec['material']['type'] == 'basic' and spec['material']['texture'] is None),
                        'MOTION_SPATIAL_OBJECT', '轨道线仅支持无纹理基础材质。', index)
                count = triangles(spec['geometry'])
                require(count <= POLICY['maxGeometryTriangles'], 'MOTION_SPATIAL_BUDGET', '单几何体细分超出预算。', index)
                counts['triangles'] += count
                texture = spec['material']['texture']
                if isinstance(texture, str):
                    require(texture in bundle['resources'] and bundle['resources'][texture]['kind'] == 'image',
                            'MOTION_SPATIAL_RESOURCE', '纹理需要已登记的固定图片。', index)
                    used.add(texture)
                elif texture is not None:
                    counts['texturePixels'] += texture['width']*texture['height']
                    counts['surfaces'] += len(texture['calls'])
                    for draw in texture['calls']:
                        validate_surface(draw, texture, bundle['resources'], used, index)
            elif spec['kind'] in {'points', 'shader'}:
                counts['particles'] += spec['count']
    require(len(views) <= POLICY['maxViewports'] and len(objects) <= POLICY['maxObjects'] and
            counts['triangles'] <= POLICY['maxTriangles'] and counts['particles'] <= POLICY['maxParticles'] and
            counts['surfaces'] <= POLICY['maxSurfaceCalls'] and counts['texturePixels'] <= POLICY['maxTexturePixels'] and
            all(count <= POLICY['maxLights'] for count in lights.values()),
            'MOTION_SPATIAL_BUDGET', '视口、内部对象、几何体、粒子或派生纹理超出公共预算。')
    if views:
        require(bundle.get('spatialPolicy') == POLICY, 'MOTION_SPATIAL_POLICY', '空间分镜必须固定当前受控绘制策略。')
    for (layer_id, target), spec in objects.items():
        require(layer_id in views, 'MOTION_SPATIAL_VIEWPORT', '内部对象缺少所属视口。')
        seen = {target}; parent = spec['parentId']
        while parent is not None:
            require((layer_id, parent) in objects and parent not in seen,
                    'MOTION_SPATIAL_PARENT', '内部对象编组悬空或成环。')
            seen.add(parent); parent_spec = objects[layer_id, parent]
            require(parent_spec['kind'] == 'group', 'MOTION_SPATIAL_PARENT', '父对象必须为内部组。')
            parent = parent_spec['parentId']
    for layer_id in views:
        require(any(lid == layer_id and spec['kind'] not in {'group', 'light'} for (lid, _), spec in objects.items()),
                'MOTION_SPATIAL_OBJECT', '视口至少需要一个可绘制对象。')
    for index, (op, args) in enumerate(calls):
        if op == 'spatial':
            layer_id, target, prop, initial, final, start, end, ease = args
            require(isinstance(target, str) and layer_id in views and
                    (target == 'camera' or (layer_id, target) in objects),
                    'MOTION_SPATIAL_TARGET', '空间动画目标不存在。', index)
            camera = views[layer_id]
            spec = objects.get((layer_id, target))
            allowed = ({'position', 'target', 'fov' if camera['projection'] == 'perspective' else 'height'} if target == 'camera'
                       else {'position'} if spec and spec['kind'] == 'light' else {'position', 'rotation', 'scale'})
            if spec and spec['kind'] not in {'group', 'light'}: allowed |= {'opacity'}
            if spec and spec['kind'] in {'points', 'shader'}: allowed |= {'progress', 'brightness', 'size'}
            require(isinstance(prop, str) and prop in allowed, 'MOTION_SPATIAL_ANIMATION', '目标不支持该空间动画属性。', index)
            lo, hi = PROPERTIES[prop]
            valid_value = (lambda v: isinstance(v, list) and len(v) == 3 and all(number(x, lo, hi) for x in v)) if prop in VECTOR_PROPERTIES else (lambda v: number(v, lo, hi))
            require(valid_value(initial) and valid_value(final) and
                    isinstance(start, int) and not isinstance(start, bool) and isinstance(end, int) and not isinstance(end, bool) and
                    0 <= start < end <= layers[layer_id]['sourceDuration']//FRAME and
                    isinstance(ease, str) and ease in SPATIAL_EASES,
                    'MOTION_SPATIAL_ANIMATION', '空间动画值或源帧区间无效。', index)
            key = (layer_id, target, prop)
            require(all(end <= a or start >= b for a, b in segments[key]),
                    'MOTION_SPATIAL_ANIMATION', '同一目标属性的空间动画不能重叠。', index)
            segments[key].append((start, end))
        elif op not in {'viewport', 'object', 'background', 'tween', 'clip', 'blur'} and args[0] in views:
            require(False, 'MOTION_SPATIAL_VIEWPORT', '视口不能混入二维绘制或逐形状阴影；请使用独立图层。', index)
        elif op == 'tween' and args[0] in views:
            require(args[1] != 'progress', 'MOTION_SPATIAL_ANIMATION', '视口内进度使用空间动画。', index)
    require(sum(len(v) for v in segments.values())+sum(op == 'tween' for op, _ in calls) <= 256,
            'MOTION_SPATIAL_BUDGET', '二维和空间动画合计超过 256 段。')
    # Map each viewport's source interval through the existing public group clock.
    def interval(layer):
        if layer['parentId'] is None: lo, hi, offset = 0, bundle['scene']['duration'], 0
        else: lo, hi, offset = interval(layers[layer['parentId']])
        lo, hi = max(lo, layer['start']-offset), min(hi, layer['start']+layer['sourceOut']-layer['sourceIn']-offset)
        return lo, hi, offset+layer['sourceIn']-layer['start']
    events = []
    for layer_id in views:
        lo, hi, _ = interval(layers[layer_id])
        if lo < hi: events.extend([(lo, 1), (hi, -1)])
    active = 0
    for _, change in sorted(events):
        active += change
        require(active <= POLICY['maxActiveViewports'], 'MOTION_SPATIAL_BUDGET', '同时活跃视口超过 4 个。')
    validate_camera_frames(calls, views, layers)
    return set(views), used


def validate_camera_frames(calls, views, layers):
    """Check every source frame, not just sparse probes, for camera singularities."""
    from .program import FRAME
    def ease(name, t):
        if name == 'power2.out': return 1-(1-t)**3
        if name == 'power2.inOut': return 4*t**3 if t < .5 else 1-(-2*t+2)**3/2
        if name == 'sine.inOut': return (1-cos(pi*t))/2
        return t
    for layer_id, camera in views.items():
        rows = [a for op,a in calls if op == 'spatial' and a[0] == layer_id and a[1] == 'camera' and a[2] in {'position','target'}]
        if not rows: continue
        rows.sort(key=lambda a: a[5])
        for frame in range(layers[layer_id]['sourceDuration']//FRAME):
            values = {'position': camera['position'], 'target': camera['target']};seen = set()
            for _, _, prop, initial, final, start, end, name in rows:
                if frame < start and prop in seen: continue
                t = ease(name, max(0, min(1, (frame-start)/(end-start))))
                values[prop] = [a+(b-a)*t for a,b in zip(initial, final)];seen.add(prop)
            d = [b-a for a,b in zip(values['position'], values['target'])];u = camera['up']
            cross = [d[1]*u[2]-d[2]*u[1], d[2]*u[0]-d[0]*u[2], d[0]*u[1]-d[1]*u[0]]
            require(sum(x*x for x in d) > 1e-12 and sum(x*x for x in cross) > 1e-12,
                    'MOTION_SPATIAL_CAMERA', f'视口 {layer_id} 的相机在源帧 {frame} 退化。')


def validate_surface(draw, surface, resources, used, index):
    from .program import number, color
    op, a = draw['op'], draw['args']; w, h = surface['width'], surface['height']
    point = lambda x, y: number(x, 0, w) and number(y, 0, h)
    box = lambda x, y, dx, dy: point(x, y) and number(dx, .01, w-x) and number(dy, .01, h-y)
    valid = False
    if op == 'rect' and len(a) == 6:
        x, y, dx, dy, radius, fill = a
        valid = box(x, y, dx, dy) and number(radius, 0, min(dx, dy)/2) and color(fill)
    elif op == 'oval' and len(a) == 5:
        x, y, rx, ry, fill = a
        valid = point(x, y) and number(rx, .01, min(x, w-x)) and number(ry, .01, min(y, h-y)) and color(fill)
    elif op == 'text' and len(a) == 5:
        x, y, size, text, fill = a
        valid = point(x, y) and number(size, 1, 512) and isinstance(text, str) and len(text) <= 1024 and color(fill)
    elif op == 'line' and len(a) == 3:
        points, thickness, fill = a
        valid = isinstance(points, list) and 4 <= len(points) <= 64 and len(points)%2 == 0 and all(point(points[i], points[i+1]) for i in range(0, len(points), 2)) and number(thickness, .01, 128) and color(fill)
    elif op == 'image' and len(a) == 5:
        alias, x, y, dx, dy = a
        valid = isinstance(alias, str) and alias in resources and resources[alias]['kind'] == 'image' and box(x, y, dx, dy)
        if valid: used.add(alias)
    require(valid, 'MOTION_SPATIAL_SURFACE', '派生纹理的二维调用参数无效。', index)
