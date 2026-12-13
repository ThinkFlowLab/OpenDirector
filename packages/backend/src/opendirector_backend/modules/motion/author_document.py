"""Model-facing declarations and deterministic projection to the shared runtime.

Author documents are immutable request evidence, never an editable project tree.
Working documents and published bundles remain the authority after compilation.
"""
from copy import deepcopy
from hashlib import sha256
import json

import rfc8785

from opendirector_contracts import ContractCatalog, ContractError
from .program import FRAME, TICKS, VERSION, SCHEMA, MAX_BYTES, read_source, compile_program
from .spatial import POLICY

FORMAT = 'motion.author.v1'
COMPILER = 'motion-author-compiler-v1'
PATCH_FORMAT = 'motion.author.patch.v1'
from .operations import FIELDS, DEFAULTS


def fingerprint(value):
    return 'sha256:' + sha256(rfc8785.dumps(value)).hexdigest()


def encode_calls(calls):
    return 'export default function motion(api) { ' + ''.join(
        'api.' + op + '(' + ','.join(rfc8785.dumps(a).decode('utf-8')
                                   for a in args) + ');' for op, args in calls) + ' }'


def apply_author_patch(document, patch, catalog=None):
    """Atomic explicit JSON replacements bound to an immutable author identity."""
    catalog = catalog or ContractCatalog.shared_builtin()
    catalog.validate(SCHEMA + 'AuthorPatch', patch)
    if fingerprint(document) != patch['baseFingerprint']:
        raise ContractError('MOTION_PATCH_BASE', '作者补丁不属于当前候选。')
    result = deepcopy(document);seen = set()
    for change in patch['changes']:
        path = change['path']
        parts = [v.replace('~1', '/').replace('~0', '~') for v in path[1:].split('/')]
        if path in seen and not path.endswith('/-') or parts[0] not in {'layers','background','resources','seed'}:
            raise ContractError('MOTION_PATCH_FIELD', '作者补丁路径重复或不在允许范围。', path)
        if any(path.startswith(prior+'/') or prior.startswith(path+'/') for prior in seen):
            raise ContractError('MOTION_PATCH_FIELD', '作者补丁不能同时替换父项与子项。', path)
        seen.add(path);parent=result
        try:
            for part in parts[:-1]:
                if isinstance(parent,list):
                    if str(int(part)) != part or int(part)<0:raise ValueError()
                    parent=parent[int(part)]
                else:parent=parent[part]
            key=parts[-1]
            if isinstance(parent,list):
                if key=='-' or key==str(len(parent)):parent.append(deepcopy(change['value']))
                elif str(int(key))==key and 0<=int(key)<len(parent):parent[int(key)]=deepcopy(change['value'])
                else:raise ValueError()
            elif isinstance(parent,dict):parent[key]=deepcopy(change['value'])
            else:raise ValueError()
        except (ValueError,KeyError,TypeError,IndexError):
            raise ContractError('MOTION_PATCH_FIELD', '作者补丁目标不存在或类型不符。',path) from None
    return result


def _pose(value, *, spatial=False):
    return {**({'position': [0, 0, 0], 'rotation': [0, 0, 0], 'scale': 1} if spatial else
               {'x': 0, 'y': 0, 'rotation': 0, 'scale': 1}), **deepcopy(value)}


def normalize_object(spec):
    value = deepcopy(spec)
    value.setdefault('parentId', None)
    value['pose'] = _pose(value.get('pose', {}), spatial=True)
    kind = value.get('kind')
    if kind in {'plane', 'mesh'}:
        geometry = value.setdefault('geometry', {})
        if kind == 'plane':
            geometry.setdefault('type', 'plane')
        size = geometry.get('size')
        if geometry.get('type') == 'plane' and isinstance(size, list) and len(size) == 2:
            geometry['size'] = [*size, 1]
        geometry.setdefault('segments', 32)
        material = value.setdefault('material', {})
        for key, default in {'type': 'basic', 'opacity': 1, 'roughness': .5,
                             'metalness': 0, 'emissive': '#000000', 'texture': None}.items():
            material.setdefault(key, default)
    return value


def normalize_call(call, duration):
    value = deepcopy(call)
    op = value['op']
    for key, default in DEFAULTS.get(op, {}).items():
        value.setdefault(key, default)
    if op in {'tween', 'spatial'}:
        value.setdefault('endFrame', duration)
    if op == 'viewport':
        camera = value['camera']
        for key, default in {'projection': 'perspective', 'up': [0, 1, 0], 'near': .1, 'far': 1000}.items():
            camera.setdefault(key, deepcopy(default))
        camera.setdefault('fov' if camera['projection'] == 'perspective' else 'height',
                          45 if camera['projection'] == 'perspective' else 10)
    if op == 'object':
        value['spec'] = normalize_object(value['spec'])
    return value


def compile_author(document, output, resources=(), *, catalog=None, spatial_policy=None, seed=0):
    """Return a strict runtime bundle and fingerprint-bound provenance.

    Frozen output, assets and spatial policy are supplied by the application.
    No browser evaluation, arbitrary paths, guessed identities or time rounding.
    """
    catalog = catalog or ContractCatalog.shared_builtin()
    # JSON object insertion order is not part of the author fingerprint. Compile
    # its canonical representation, also used by retained response/patch bases,
    # so rebuilding a derived candidate produces byte-identical source.
    errors = catalog.errors(SCHEMA + 'AuthorDocument', document, limit=1)
    if errors:
        raise errors[0]
    document=json.loads(rfc8785.dumps(document))
    if len(rfc8785.dumps(document)) > MAX_BYTES:
        raise ContractError('MOTION_PACKAGE_TOO_LARGE', '作者描述超过单候选字节预算。')
    catalog.validate(SCHEMA + 'Bundle/properties/scene/properties/width', output['width'])
    if output['ticksPerSecond'] != TICKS or output['duration'] % FRAME:
        raise ContractError('MOTION_TIME_RANGE', '冻结的输出必须使用当前整数帧时钟。')
    total = output['duration'] // FRAME
    allowed = {row['assetId']: row for row in resources}
    refs = {}
    for alias, identity in document.get('resources', {}).items():
        if identity not in allowed:
            raise ContractError('MOTION_RESOURCE_NOT_ALLOWED', '图片别名须指向本次获准的固定素材。', '/resources/' + alias)
        refs[alias] = deepcopy(allowed[identity])
    declared = {row['id']: row for row in document['layers']}
    if len(declared) != len(document['layers']):
        raise ContractError('MOTION_LAYER_ID', '图层 ID 必须唯一。', '/layers')
    resolved = {}
    paths = {row['id']: '/layers/' + str(i) for i, row in enumerate(document['layers'])}

    def resolve(identity, trail=()):
        if identity in resolved:
            return resolved[identity]
        if identity in trail:
            raise ContractError('MOTION_LAYER_CYCLE', '图层父关系成环。', paths[identity] + '/parentId')
        row = declared[identity]
        parent_id = row.get('parentId')
        if parent_id is not None and parent_id not in declared:
            raise ContractError('MOTION_LAYER_PARENT', '父编组不存在。', paths[identity] + '/parentId')
        parent = resolve(parent_id, (*trail, identity)) if parent_id else None
        start = row.get('startFrame', 0)
        parent_duration = parent['sourceDuration'] // FRAME if parent else total
        duration = row.get('durationFrames', parent_duration - start)
        source_in = row.get('sourceInFrame', 0)
        source_duration = row.get('sourceDurationFrames', source_in + duration)
        if not (0 <= start and duration > 0 and source_duration > 0 and
                source_in + duration <= source_duration and start + duration <= parent_duration):
            raise ContractError('MOTION_TIME_RANGE', '展示区间、源区间或父层源时长不一致。', paths[identity])
        value = dict(id=identity, label=row.get('label', identity), parentId=parent_id,
                     width=row.get('width', parent['width'] if parent else output['width']),
                     height=row.get('height', parent['height'] if parent else output['height']),
                     start=start * FRAME, sourceIn=source_in * FRAME,
                     sourceOut=(source_in + duration) * FRAME, sourceDuration=source_duration * FRAME,
                     pose=_pose(row.get('pose', {})), anchors=deepcopy(row.get('anchors', {})))
        resolved[identity] = value
        return value

    layers = [resolve(row['id']) for row in document['layers']]
    calls = [('background', [document['background']])]
    mapping = [{'callIndex': 0, 'path': '/background'}]
    normalizations = []
    for i, row in enumerate(document['layers']):
        for j, call in enumerate(row.get('content', [])):
            value = normalize_call(call, resolved[row['id']]['sourceDuration'] // FRAME)
            op = value['op']
            path = f'/layers/{i}/content/{j}'
            mapping.append(dict(callIndex=len(calls), path=path, layerId=row['id']))
            calls.append((op, [row['id'], *[value[key] for key in FIELDS[op]]]))
            if value != call:
                normalizations.append(dict(path=path, fields=sorted(key for key in value if value.get(key) != call.get(key))))
    scene = {**deepcopy(output), 'seed': document.get('seed', seed), 'layers': layers}
    bundle = dict(formatVersion=1, rendererVersion=VERSION, scene=scene, resources=refs, source=encode_calls(calls))
    if any(op == 'viewport' for op, _args in calls):
        bundle['spatialPolicy'] = deepcopy(spatial_policy if spatial_policy is not None else POLICY)
    # Caller may retain this result before strict checking to allow local repair.
    catalog.validate(SCHEMA + 'Bundle', bundle)
    return dict(bundle=bundle, compilerVersion=COMPILER, authorFingerprint=fingerprint(document),
                candidateFingerprint=fingerprint(bundle), sourceMap=mapping, normalizations=normalizations)


def project_author(bundle, *, catalog=None):
    """Project CURRENT checked content, never an earlier model response."""
    catalog = catalog or ContractCatalog.shared_builtin()
    compile_program(bundle, catalog)
    scene = bundle['scene']
    result = dict(format=FORMAT, background=None, seed=scene['seed'],
                  resources={name: ref['assetId'] for name, ref in bundle['resources'].items()}, layers=[])
    layers = {}
    for row in scene['layers']:
        value = {key: deepcopy(row[key]) for key in ['id', 'label', 'parentId', 'width', 'height', 'pose', 'anchors']}
        value.update(startFrame=row['start'] // FRAME, durationFrames=(row['sourceOut'] - row['sourceIn']) // FRAME,
                     sourceInFrame=row['sourceIn'] // FRAME, sourceDurationFrames=row['sourceDuration'] // FRAME, content=[])
        result['layers'].append(value)
        layers[row['id']] = value
    for op, args in read_source(bundle['source']):
        if op == 'background':
            result['background'] = args[0]
            continue
        if op not in FIELDS:
            raise ContractError('MOTION_SOURCE_CAPABILITY', '当前指令没有作者投影映射。')
        layers[args[0]]['content'].append(dict(op=op, **dict(zip(FIELDS[op], deepcopy(args[1:]), strict=True))))
    catalog.validate(SCHEMA + 'AuthorDocument', result)
    return result
