"""Deterministic formal bundles, usable by production motion commands."""
from copy import deepcopy
import json
from opendirector_backend.modules.motion.program import FRAME, VERSION
from opendirector_backend.modules.motion.spatial import POLICY


def pose(position=(0, 0, 0), rotation=(0, 0, 0), scale=1):
    return {'position': list(position), 'rotation': list(rotation), 'scale': scale}


def camera():
    return {'projection': 'perspective', 'position': [0, 0, 12],
            'target': [0, 0, 0], 'up': [0, 1, 0], 'near': .1, 'far': 100, 'fov': 45}


def mesh(kind='plane', position=(0, 0, 0), color='#00a494', texture=None, opacity=1):
    return {'kind': 'plane' if kind == 'plane' else 'mesh', 'parentId': None,
            'pose': pose(position), 'geometry': {'type': kind, 'size': [3.5, 2, 1], 'segments': 32},
            'material': {'type': 'basic', 'color': color, 'opacity': opacity,
                         'roughness': .5, 'metalness': 0, 'emissive': '#000000', 'texture': texture}}


def source(calls):
    return 'export default function motion(api) { '+''.join(
        'api.'+op+'('+','.join(json.dumps(v, ensure_ascii=False, separators=(',', ':')) for v in args)+');'
        for op, args in calls)+'}'


def sample(kind='parallax', image=None, width=1280, height=720, frames=240):
    layer = {'id': 'world', 'label': '透视场景', 'parentId': None, 'width': width, 'height': height,
             'start': 0, 'sourceIn': 0, 'sourceOut': frames*FRAME, 'sourceDuration': frames*FRAME,
             'pose': {'x': 0, 'y': 0, 'scale': 1, 'rotation': 0}, 'anchors': {}}
    title = deepcopy(layer);title.update(id='title', label='独立二维标题')
    calls = [('background', ['transparent']), ('viewport', ['world', camera()]),
             ('text', ['title', 30, 50, 26, 'OpenDirector · 6X '+kind, '#ffffff'])]
    resources = {}
    if kind == 'parallax':
        for i, (z, color) in enumerate([(-2, '#5730bacc'), (0, '#c7000bdd'), (2, '#00a494dd')]):
            surface = {'width': 480, 'height': 270, 'calls': [
                {'op': 'rect', 'args': [0, 0, 480, 270, 24, color]},
                {'op': 'text', 'args': [25, 65, 32, '界面卡片 '+str(i+1), '#ffffff']}]}
            if image:
                resources['screen'] = image
                surface['calls'].append({'op': 'image', 'args': ['screen', 20, 80, 430, 160]})
            calls.append(('object', ['world', f'card-{i}', mesh(position=((i-1)*2, (i-1)*.8, z), color='#ffffff', texture=surface)]))
        calls.append(('spatial', ['world', 'camera', 'position', [-1, 0, 12], [1, .3, 9], 0, frames, 'sine.inOut']))
    elif kind == 'orbit':
        calls += [('object', ['world', 'root', {'kind': 'group', 'parentId': None, 'pose': pose()}])]
        for i, geometry in enumerate(['knot', 'sphere', 'box']):
            spec = mesh(geometry, ((i-1)*3, 0, 0), ['#00a494', '#e7d6fa', '#c7000b'][i], opacity=.7 if i == 2 else 1)
            spec['parentId'] = 'root';spec['material']['type'] = 'standard'
            calls.append(('object', ['world', f'body-{i}', spec]))
        calls += [('object', ['world', 'lamp', {'kind': 'light', 'parentId': None, 'pose': pose((4, 5, 8)), 'type': 'directional', 'color': '#ffffff', 'intensity': 3}]),
                  ('object', ['world', 'fill', {'kind': 'light', 'parentId': None, 'pose': pose(), 'type': 'ambient', 'color': '#ffffff', 'intensity': 1}]),
                  ('spatial', ['world', 'root', 'rotation', [0, 0, 0], [30, 360, 0], 0, frames, 'linear'])]
    elif kind in {'points', 'shader'}:
        spec = {'kind': kind, 'parentId': None, 'pose': pose(), 'count': 7168, 'seed': 20261205,
                'distribution': {'type': 'grid', 'size': [14, 7, 2]},
                'destination': {'type': 'sphere', 'size': [6, 6, 6]},
                'behavior': 'assemble', 'amplitude': .25, 'frequency': 1.5, 'speed': 1,
                'size': .045, 'color': '#76dfffff', 'opacity': .8}
        calls += [('object', ['world', 'cloud', spec]),
                  ('spatial', ['world', 'cloud', 'progress', 0, 1, 0, frames, 'sine.inOut'])]
    else:
        raise ValueError(kind)
    return {'formatVersion': 1, 'rendererVersion': VERSION, 'spatialPolicy': deepcopy(POLICY), 'source': source(calls), 'resources': resources,
            'scene': {'width': width, 'height': height, 'ticksPerSecond': 35280000,
                      'frameRate': {'numerator': 30, 'denominator': 1}, 'duration': frames*FRAME,
                      'seed': 20261205, 'layers': [layer, title]}}
