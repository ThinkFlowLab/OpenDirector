"""Candidate checks and representative frames share the production scene semantics."""
from .program import compile_program,FRAME
from .generation_contract import require
from .review_analysis import review_frames

REPAIRABLE={'SCHEMA_VALIDATION_FAILED','MOTION_SOURCE_SYNTAX','MOTION_SOURCE_CAPABILITY','MOTION_SOURCE_ARGUMENT',
    'MOTION_SOURCE_BUDGET','MOTION_BACKGROUND','MOTION_LAYER_ID','MOTION_LAYER_PARENT','MOTION_LAYER_CYCLE',
    'MOTION_TIME_RANGE','MOTION_ANCHOR','MOTION_LAYER_UNUSED','MOTION_RESOURCE_UNUSED','MOTION_RESOURCE_NOT_ALLOWED',
    'MOTION_GENERATION_DIMENSIONS','MOTION_PACKAGE_INVALID','MOTION_PACKAGE_TOO_LARGE','MOTION_EFFECT_BUDGET',
    'MODEL_OUTPUT_EMPTY','MODEL_OUTPUT_INCOMPLETE'}
RECOVERABLE={'MOTION_HOST_FAILED','MOTION_FRAME_TIMEOUT','MOTION_PROBE_TIMEOUT','MOTION_RENDERER_UNAVAILABLE',
    'MOTION_FILTER_UNAVAILABLE','MOTION_CONTEXT','MOTION_FONT_MISSING','MOTION_FONT_CHANGED','MOTION_NONDETERMINISTIC',
    'MOTION_FRAME_FAILED','MOTION_FRAME_IDENTITY','MOTION_FRAME_FORMAT','MOTION_FRAME_RANGE','MOTION_CHECK_TIMEOUT'}
REPAIRABLE |= {'MOTION_SPATIAL_VIEWPORT','MOTION_SPATIAL_OBJECT','MOTION_SPATIAL_PARENT',
    'MOTION_SPATIAL_CAMERA','MOTION_SPATIAL_ANIMATION','MOTION_SPATIAL_SURFACE',
    'MOTION_SPATIAL_RESOURCE','MOTION_SPATIAL_BUDGET','MOTION_SPATIAL_POLICY',
    'INVALID_JSON_NUMBER','INVALID_UNICODE'}
RECOVERABLE |= {'MOTION_WEBGL_UNAVAILABLE','MOTION_WEBGL_LOST','MOTION_SHADER_FAILED','MOTION_SPATIAL_VERSION'}
REPAIRABLE |= {'MOTION_PATCH_BASE','MOTION_PATCH_LAYER','MOTION_PATCH_CALL','MOTION_PATCH_FIELD','MOTION_TEXT_LAYOUT_BUDGET'}


def checked_program(bundle,config,catalog=None):
    program=compile_program(bundle,catalog)
    require({k:program['scene'][k] for k in config['output']}==config['output'],
            'MOTION_GENERATION_DIMENSIONS','生成分镜的尺寸、时长或帧率与固定参数不符。')
    allowed={a['assetId']:a for a in config['resources']}
    require(all(allowed.get(a['assetId'])==a for a in program['resources'].values()),
            'MOTION_RESOURCE_NOT_ALLOWED','生成分镜只能使用本次获准的固定图片资源。')
    require(program['rendererVersion']==config['rendererVersion'],'MOTION_RENDERER_CHANGED','生成绘制能力版本不符。')
    if 'spatialPolicy' in program:
        require(program['spatialPolicy']==config.get('spatialPolicy'),
                'MOTION_SPATIAL_VERSION','空间候选与本次冻结的绘制策略不符。')
    return program


def probe_frames(program,maximum=24):
    require(isinstance(maximum,int) and not isinstance(maximum,bool) and 2<=maximum<=24,
            'MOTION_GENERATION_BUDGET','试绘帧预算须为 2–24。')
    scene=program['scene'];last=scene['duration']//FRAME-1
    anchors=set(review_frames(last+1,min(7,maximum)))
    frames=set(anchors)
    def visit(layer,parent_start,parent_in):
        start=parent_start+(layer['start']-parent_in)//FRAME
        end=start+(layer['sourceOut']-layer['sourceIn'])//FRAME
        for frame in (start,start-1,end-1,end):
            if 0<=frame<=last:frames.add(frame)
        for call in program['calls']:
            if call['op'] in {'tween','spatial'} and call['args'][0]==layer['id']:
                for boundary in call['args'][4:6] if call['op']=='tween' else call['args'][5:7]:
                    frame=start+boundary-layer['sourceIn']//FRAME
                    for at in (frame-1,frame):
                        if 0<=at<=last:frames.add(at)
        for child in scene['layers']:
            if child['parentId']==layer['id']:visit(child,start,layer['sourceIn'])
    for layer in scene['layers']:
        if layer['parentId'] is None:visit(layer,0,0)
    frames=sorted(frames)
    if len(frames)<=maximum:return frames
    # Keep the exact visual sample times inside the technical probe budget.
    extras=[v for v in frames if v not in anchors];slots=maximum-len(anchors)
    chosen=extras if len(extras)<=slots else [extras[int(i*(len(extras)-1)/(slots-1)+.5)] for i in range(slots)] if slots>1 else [extras[len(extras)//2]] if slots else []
    return sorted(anchors|set(chosen))
