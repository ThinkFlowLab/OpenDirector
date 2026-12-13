"""Literal-only drawing program validation, shared by desktop and Harmony hosts.

The bounded source profile accepts registered calls and JSON literals, including
typed paths and gradients. Parsing requires no JavaScript evaluation or platform
subprocess. Every host consumes the same checked instruction vocabulary.
"""
from copy import deepcopy
from hashlib import sha256
import json
import math
import re
import rfc8785

from opendirector_contracts import ContractCatalog, ContractError
from opendirector_contracts.catalog import loads

TICKS = 35280000
FRAME = TICKS // 30
MAX_BYTES = 1024 * 1024
VERSION = 'motion-2d-v1'
MIME = 'application/vnd.opendirector.motion+json'
SCHEMA = 'urn:opendirector:contracts:v1:motion#/$defs/'
from .operations import METHODS, RANGES, EASES, MAX_CALLS, check_arguments


def require(valid, code, message):
    if not valid:
        raise ContractError(code, message)


def number(value, low, high):
    return (isinstance(value, (float, int)) and not isinstance(value, bool)
            and math.isfinite(value) and low <= value <= high)


def color(value):
    return isinstance(value, str) and re.fullmatch(r'#[a-fA-F0-9]{6}(?:[a-fA-F0-9]{2})?', value) is not None


def literal(value, depth=0):
    if isinstance(value,str):return len(value)<=65536
    if number(value,-1000000,1000000):return True
    if depth>=6:return False
    if isinstance(value,list):return len(value)<=256 and all(literal(v,depth+1) for v in value)
    if isinstance(value,dict):return len(value)<=8 and all(isinstance(k,str) and literal(v,depth+1) for k,v in value.items())
    return False


def path_valid(value,width,height):
    sizes={'M':3,'L':3,'Q':5,'C':7,'Z':1}
    if not isinstance(value,list) or not 1<=len(value)<=256:return False
    if not isinstance(value[0],list) or value[0][:1]!=['M']:return False
    return all(isinstance(row,list) and row and isinstance(row[0],str) and len(row)==sizes.get(row[0])
               and all(number(row[i],0,width) and number(row[i+1],0,height) for i in range(1,len(row),2)) for row in value)


def paint_valid(value,width,height):
    if color(value):return True
    if not isinstance(value,dict) or set(value)!={'type','from','to','stops'}:return False
    size={'linear':2,'radial':3}.get(value['type']) if isinstance(value['type'],str) else None
    if size is None:return False
    for key in ('from','to'):
        p=value[key]
        if not isinstance(p,list) or len(p)!=size or not number(p[0],0,width) or not number(p[1],0,height):return False
        if size==3 and not number(p[2],0 if key=='from' else .01,8192):return False
    if value['from']==value['to']:return False
    stops=value['stops']
    if not isinstance(stops,list) or not 2<=len(stops)<=16:return False
    if not all(isinstance(s,dict) and set(s)=={'at','color'} and number(s['at'],0,1) and color(s['color']) for s in stops):return False
    return all(a['at']<=b['at'] for a,b in zip(stops,stops[1:]))


def _repair_json(value,depth=0):
    """Bounded JSON constants for inspecting a candidate before it is repaired."""
    if value is None or isinstance(value,bool):return True
    if isinstance(value,str):return len(value)<=65536
    if isinstance(value,int):return abs(value)<=9007199254740991
    if isinstance(value,float):return math.isfinite(value)
    if depth>=16:return False
    if isinstance(value,list):return len(value)<=16384 and all(_repair_json(v,depth+1) for v in value)
    if isinstance(value,dict):return len(value)<=128 and all(_repair_json(v,depth+1) for v in value.values())
    return False


def read_source(source,*,validate_arity=True,validate_structures=True):
    match = re.fullmatch(r'\s*export\s+default\s+function\s+motion\s*\(\s*api\s*\)\s*\{(.*)\}\s*', source, re.S)
    require(match, 'MOTION_SOURCE_SYNTAX', '需要 export default function motion(api) 入口。')
    body = match[1].strip()
    calls = []
    def unique_fields(entries):
        result = {}
        for key, value in entries:
            require(key not in result, 'MOTION_SOURCE_ARGUMENT', '绘制参数包含重复 JSON 字段。')
            result[key] = value
        return result
    decoder = json.JSONDecoder(object_pairs_hook=unique_fields)
    while body:
        call = re.match(r'api\.([a-z]+)\s*\(', body)
        require(call and call[1] in METHODS, 'MOTION_SOURCE_CAPABILITY', '只支持登记的 api 字面量调用。')
        method = call[1]
        body = body[call.end():].lstrip()
        args = []
        while not body.startswith(')'):
            try:
                value, end = decoder.raw_decode(body)
            except ContractError:
                raise
            except (ValueError, RecursionError) as error:
                raise ContractError('MOTION_SOURCE_SYNTAX', '绘制参数必须为 JSON 常量。') from error
            if method in {'viewport', 'object','style','sequence','sample','noise'} and len(args) == METHODS[method]-1:
                if validate_structures:
                    try:
                        ContractCatalog.shared_builtin().validate(SCHEMA+{'viewport':'SpatialCamera','object':'SpatialObject','style':'LayerStyle','sequence':'Sequence','sample':'SampleEffect','noise':'NoiseEffect'}[method], value)
                    except ContractError as error:
                        raise ContractError(error.code, error.message,
                            f'/source/calls/{len(calls)}/args/{len(args)}'+error.path) from None
                else:
                    # Repair must be able to read the invalid JSON it replaces.
                    # This only parses bounded constants; compilation stays strict.
                    require(_repair_json(value),'MOTION_SOURCE_ARGUMENT','结构修复参数必须为有界 JSON 常量。')
            else:
                require(literal(value), 'MOTION_SOURCE_ARGUMENT', '绘制参数仅接受有界 JSON 字面量。')
            args.append(value)
            body = body[end:].lstrip()
            if body.startswith(')'):
                break
            require(body.startswith(','), 'MOTION_SOURCE_SYNTAX', '绘制参数分隔无效。')
            body = body[1:].lstrip()
        require(body.startswith(')'), 'MOTION_SOURCE_SYNTAX', '绘制调用未结束。')
        body = body[1:].lstrip()
        require(body.startswith(';'), 'MOTION_SOURCE_SYNTAX', '绘制调用需要结束分号。')
        body = body[1:].lstrip()
        if validate_arity and len(args)!=METHODS[method]:
            hint='；image 参数顺序为 layerId, resourceName, x, y, width, height，资源别名不能省略' if method=='image' else ''
            raise ContractError('MOTION_SOURCE_ARGUMENT',
                f'api.{method} 需要 {METHODS[method]} 个参数，实际 {len(args)} 个'+hint+'。',f'/source/calls/{len(calls)}')
        calls.append((method, args))
        require(len(calls) <= MAX_CALLS, 'MOTION_SOURCE_BUDGET', f'绘制调用超过 {MAX_CALLS} 项。')
    require(calls and calls[0][0] == 'background'
            and (color(calls[0][1][0]) or calls[0][1][0] == 'transparent'),
            'MOTION_BACKGROUND', '首条调用需要合法背景颜色或 transparent。')
    return calls


def compile_bundle(bundle, catalog=None):
    try:
        return _compile_bundle(bundle, catalog)
    except (TypeError, ValueError, IndexError, RecursionError) as error:
        if isinstance(error, ContractError):
            raise
        raise ContractError('MOTION_SOURCE_ARGUMENT', '绘制参数类型或嵌套无效。') from error


def _compile_bundle(bundle, catalog=None):
    catalog = catalog or ContractCatalog.shared_builtin()
    catalog.validate(SCHEMA + 'Bundle', bundle)
    scene = bundle['scene']
    require(scene['duration'] >= FRAME and scene['duration'] % FRAME == 0, 'MOTION_TIME_RANGE', '分镜时长须为完整输出帧。')
    layers = {layer['id']: layer for layer in scene['layers']}
    require(layers and len(layers) == len(scene['layers']), 'MOTION_LAYER_ID', '图层 ID 必须唯一，至少一个图层。')
    resources = {}
    for ref in bundle['resources'].values():
        prior = resources.setdefault(ref['assetId'], ref)
        require(prior == ref, 'ASSET_REF_MISMATCH', '同一素材的资源别名须固定相同类型与指纹。')
    for layer_index,layer in enumerate(scene['layers']):
        parent_time = scene['duration']
        seen = {layer['id']}
        parent = layer['parentId']
        if parent is not None:
            require(parent in layers, 'MOTION_LAYER_PARENT', '编组来源不存在。')
            parent_time = layers[parent]['sourceDuration']
        while parent is not None:
            require(parent in layers and parent not in seen, 'MOTION_LAYER_CYCLE', '编组引用无效或成环。')
            seen.add(parent)
            parent = layers[parent]['parentId']
        start, source_in, source_out, duration = (layer[k] for k in ('start', 'sourceIn', 'sourceOut', 'sourceDuration'))
        if not (all(v % FRAME == 0 for v in (start, source_in, source_out, duration)) and
                0 <= source_in < source_out <= duration and start + source_out - source_in <= parent_time):
            raise ContractError('MOTION_TIME_RANGE',
                f'图层 {layer["id"]} 时间无效：start={start}, sourceIn={source_in}, sourceOut={source_out}, sourceDuration={duration}；'
                f'每帧 {FRAME} ticks，start+sourceOut-sourceIn={start+source_out-source_in} 不得超过所属时长 {parent_time}。',
                f'/scene/layers/{layer_index}')
        for point in layer['anchors'].values():
            require(0 <= point[0] <= layer['width'] and 0 <= point[1] <= layer['height'], 'MOTION_ANCHOR', '锚点超出图层边界。')
    from .sequences import expanded_calls
    calls,source_indices = expanded_calls(read_source(bundle['source']),layers)
    drawn = set()
    used = set()
    tweens = {};effects=set();path_segments=0;animation_segments=0;appearance=[];effect_cells=0
    groups = {layer['parentId'] for layer in layers.values() if layer['parentId'] is not None}
    for expanded_index,(op, args) in enumerate(calls[1:],1):
        index=source_indices[expanded_index]
        if op == 'background' or not isinstance(args[0],str) or args[0] not in layers:
            raise ContractError('MOTION_LAYER_ID', f'{op} 调用的公共图层 {str(args[0])[:64]} 未登记。', f'/source/calls/{index}/args/0')
        layer = layers[args[0]]
        check_arguments(op, args, index, catalog)
        values = args[1:]
        width, height = layer['width'], layer['height']
        def point(x, y):
            return number(x, 0, width) and number(y, 0, height)
        def box(x, y, w, h):
            return point(x, y) and number(w, .01, width - x) and number(h, .01, height - y)
        valid = False
        if op in {'viewport', 'object', 'spatial'}:
            # Typed parameters and cross-object references are checked together
            # below; source ordering cannot hide missing or cyclic parents.
            continue
        if op == 'tween':
            prop, initial, final, start, end, ease = values
            valid = (isinstance(prop,str) and (prop=='color' and color(initial) and color(final) or
                     prop in RANGES and number(initial, *RANGES[prop]) and number(final, *RANGES[prop]))
                     and number(start, 0, layer['sourceDuration'] // FRAME)
                     and number(end, start + 1, layer['sourceDuration'] // FRAME)
                     and isinstance(start, int) and isinstance(end, int)
                     and isinstance(ease,str) and ease in EASES)
            if valid:
                segments=tweens.setdefault((layer['id'],prop),[])
                valid=all(end<=a or start>=b for a,b in segments)
                segments.append((start,end));animation_segments+=1
                require(animation_segments<=256,'MOTION_SOURCE_BUDGET','动画段超过 256 项。')
                appearance.append((index,layer,prop,initial,final))
        elif op=='style':
            style=values[0];valid=layer['id'] not in groups and ('style',layer['id']) not in effects
            valid=valid and ('wrapWidth' not in style or style['wrapWidth']<=width)
            valid=valid and ('dash' not in style or sum(style['dash'])>0)
            effects.add(('style',layer['id']))
        elif op in {'sample','noise'}:
            spec=values[0];cells=spec['columns']*spec['rows'];effect_cells+=cells
            require(cells<=8192 and effect_cells<=16384,'MOTION_SOURCE_BUDGET','采样／噪声网格单层最多8192格，合计最多16384格。')
            valid=layer['id'] not in groups
        elif op == 'rect':
            x, y, w, h, radius, fill = values
            valid = box(x, y, w, h) and number(radius, 0, min(w, h) / 2) and paint_valid(fill,width,height)
        elif op == 'oval':
            x, y, rx, ry, fill = values
            valid = point(x, y) and number(rx, .01, min(x, width-x)) and number(ry, .01, min(y, height-y)) and paint_valid(fill,width,height)
        elif op == 'text':
            x, y, size, text, fill = values
            valid = point(x, y) and number(size, 1, 512) and isinstance(text, str) and len(text) <= 1024 and paint_valid(fill,width,height)
        elif op == 'line':
            points, thickness, fill = values
            valid = (isinstance(points, list) and len(points) >= 4 and len(points) % 2 == 0
                     and len(points)<=64 and all(point(points[i], points[i+1]) for i in range(0, len(points), 2))
                     and number(thickness, .01, 128) and paint_valid(fill,width,height))
        elif op == 'image':
            resource, x, y, w, h = values
            valid = isinstance(resource,str) and resource in bundle['resources'] and box(x, y, w, h) and bundle['resources'][resource]['kind'] == 'image'
            if isinstance(resource,str):used.add(resource)
        elif op == 'rayburst':
            x, y, radius, count, fill = values
            valid = point(x, y) and number(radius, 1, min(x, y, width-x, height-y)) and isinstance(count, int) and 4 <= count <= 64 and paint_valid(fill,width,height)
        elif op in {'path','clip','follow'}:
            path=args[1];valid=path_valid(path,width,height)
            if valid:
                path_segments+=len(path)
                require(path_segments<=4096,'MOTION_SOURCE_BUDGET','路径段总量超过 4096 项。')
            if op=='path':
                _,_,fill,stroke,thickness=args
                valid=valid and (fill=='none' or paint_valid(fill,width,height)) and (stroke=='none' or paint_valid(stroke,width,height))
                valid=valid and not(fill=='none' and stroke=='none') and number(thickness,.01,128)
            if op=='follow':
                valid=valid and sum(row[0]=='M' for row in path)==1 and any(row[0] in {'L','Q','C'} for row in path)
                valid=valid and any(row[i:i+2]!=path[0][1:3] for row in path for i in range(1,len(row),2))
        elif op=='shadow':
            x,y,radius,fill=values
            valid=layer['id'] not in groups and number(x,-256,256) and number(y,-256,256) and number(radius,0,64) and color(fill)
        elif op=='blur':
            valid=layer['id'] not in groups and number(values[0],0,64)
        elif op == 'link':
            # Cross-layer anchors need the renderer's dependency/time solver.
            raise ContractError('MOTION_CAPABILITY_UNAVAILABLE', '跨图层锚点绘制将在渲染器接入时开放。')
        if op in {'clip','shadow','blur','follow','sample','noise'}:
            valid=valid and (op,layer['id']) not in effects;effects.add((op,layer['id']))
        if not valid:
            raise ContractError('MOTION_SOURCE_ARGUMENT',
                f'图层 {layer["id"]} 的 {op} 参数或动画区间无效；本层局部边界为 {width}×{height}，'
                f'pose 已负责整体位置，绘制坐标不可重复使用画布全局坐标；源动画帧范围为 0–{layer["sourceDuration"]//FRAME}。',
                f'/source/calls/{index}')
        if op not in {'tween','clip','shadow','blur','style','follow','sample','noise'}:
            drawn.add(layer['id'])
    for index,layer,prop,initial,final in appearance:
        drawing=[(op,a) for op,a in calls if op not in {'background','tween','style','clip','shadow','blur','follow','sample','noise'} and a[0]==layer['id']]
        valid=True
        if prop in {'width','height','radius'}:
            rects=[a for op,a in drawing if op=='rect'];valid=len(rects)==1
            if valid:
                a=rects[0];maximum={'width':layer['width']-a[1],'height':layer['height']-a[2],'radius':min(a[3],a[4])/2}[prop]
                valid=max(initial,final)<=maximum
        if prop in {'counter','textProgress'}:valid=any(op=='text' for op,_ in drawing)
        if prop=='counter':valid=sum(op=='text' for op,_ in drawing)==1
        if prop=='dashOffset':valid=any(op in {'path','line'} for op,_ in drawing)
        if prop=='color':valid=any(op in {'rect','oval','text','line','path','rayburst'} for op,_ in drawing)
        if prop=='pathProgress':valid=('follow',layer['id']) in effects
        if prop=='sampleProgress':valid=('sample',layer['id']) in effects
        if prop=='noiseProgress':valid=('noise',layer['id']) in effects
        if ('sample',layer['id']) in effects and prop in {'width','height','radius','counter','textProgress','dashOffset','color','progress'}:valid=False
        if prop in {'offsetX','offsetY'} and ('follow',layer['id']) in effects:valid=False
        if prop in {'width','height','radius','counter','textProgress','dashOffset','color','blur'} and layer['id'] in groups:valid=False
        if not valid:
            if prop=='pathProgress' and ('follow',layer['id']) not in effects:
                raise ContractError('MOTION_SOURCE_ARGUMENT',f'图层 {layer["id"]} 的pathProgress只用于follow路径跟随位移；没有follow调用。path或line的描边绘制进度应使用progress；本错误不是路径控制点坐标越界。',f'/source/calls/{index}/args/1')
            raise ContractError('MOTION_SOURCE_ARGUMENT',f'图层 {layer["id"]} 不支持 {prop} 或目标值超出局部几何范围。',f'/source/calls/{index}')
    for at,(op,args) in enumerate(calls):
        if op!='sample':continue
        drawing=[kind for kind,a in calls if kind in {'rect','oval','text','line','image','rayburst','path','viewport'} and a[0]==args[0]]
        require(len(drawing)==1 and drawing[0] in {'text','image'},'MOTION_SOURCE_ARGUMENT','素材采样只作用于包含单个固定文字或图片的叶层。')
    from .spatial import validate_spatial
    try:views, spatial_resources = validate_spatial(calls, bundle, catalog)
    except ContractError as error:
        match=re.match(r'/source/calls/(\d+)(.*)',error.path)
        if match:error.path=f'/source/calls/{source_indices[int(match[1])]}'+match[2]
        raise
    used |= spatial_resources
    require(drawn | groups | views == set(layers), 'MOTION_LAYER_UNUSED', '每个图层需要绘制调用或子图层。')
    require(used == set(bundle['resources']), 'MOTION_RESOURCE_UNUSED', '素材清单须与绘制引用一致。')
    return calls


def inspect_bytes(raw, catalog=None):
    require(len(raw) <= MAX_BYTES, 'MOTION_PACKAGE_TOO_LARGE', '动效分镜包超过 1 MiB。')
    try:
        bundle = loads(raw)
    except RecursionError as error:
        raise ContractError('MOTION_PACKAGE_INVALID', '分镜嵌套超过允许深度。') from error
    compile_bundle(bundle, catalog)
    scene = bundle['scene']
    dependencies = sorted({v['assetId']: v for v in bundle['resources'].values()}.values(), key=lambda v: v['assetId'])
    return {'mimeType': MIME, 'sizeBytes': len(raw), 'width': scene['width'], 'height': scene['height'],
            'duration': {'ticks': scene['duration'], 'ticksPerSecond': TICKS},
            'frameRate': deepcopy(scene['frameRate']), 'rendererVersion': VERSION,
            'layerCount': len(scene['layers']), 'dependencies': dependencies}


def compile_program(bundle, catalog=None):
    """Transport trusted instructions, never executable model source, to any host."""
    calls = compile_bundle(bundle, catalog)
    result = {'rendererVersion': VERSION,
            'sourceFingerprint': 'sha256:' + sha256(rfc8785.dumps(bundle)).hexdigest(),
            'scene': deepcopy(bundle['scene']), 'resources': deepcopy(bundle['resources']),
            'calls': [{'op': op, 'args': deepcopy(args)} for op, args in calls]}
    if any(op == 'viewport' for op, _ in calls):
        from .spatial import POLICY
        result['spatialPolicy'] = deepcopy(POLICY)
    return result


def needs_font(program):
    for call in program['calls']:
        if call['op']=='text':return True
        if call['op']=='object':
            texture=call['args'][2].get('material',{}).get('texture')
            if isinstance(texture,dict) and any(v['op']=='text' for v in texture['calls']):return True
    return False
