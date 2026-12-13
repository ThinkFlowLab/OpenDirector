"""Frozen motion generation policy and durable round invariants, shared by both hosts.

This module performs no model calls and does not enable the generation adapter.
Candidate files belong to a Job's staging area; references here are never Assets.
"""
from copy import deepcopy
from hashlib import sha256

import rfc8785

from opendirector_contracts import ContractCatalog, ContractError
from .parameters import DEFAULTS, dimensions
from .program import FRAME, TICKS, VERSION
from .spatial import POLICY as SPATIAL_POLICY
from .operations import MAX_CALLS

SCHEMA = 'urn:opendirector:contracts:v1:motion#/$defs/'
POLICY_VERSION = 'motion-generation-v1'
PROMPT_VERSION = 'motion-author-declarations-v21'
CHECKER_VERSION = 'motion-check-spatial-v1'
CAPABILITY_VERSION = 'motion-expressive-v3'

# One policy is frozen with each task. Provider/context limits may further lower
# an actual request; no adapter may silently raise these application budgets.
LIMITS = {
    'baseRepairs': 2, 'maxRepairs': 4, 'maxRequests': 6,
    'taskTimeoutSeconds': 6000, 'requestTimeoutSeconds': 1800,
    'checkTimeoutSeconds': 30, 'probeTimeoutSeconds': 60,
    'maxInputTokens': 128000, 'maxOutputTokens': 131072, 'maxTotalTokens': 800000,
    'maxResponseBytes': 1048576, 'maxCandidateBytes': 1048576,
    'maxRetainedBytes': 16777216, 'retentionHours': 168,
    'maxDiagnostics': 32, 'maxProbeFrames': 24, 'maxSessions': 1,
    'maxLayers': 128, 'maxCalls': MAX_CALLS, 'maxAnimationSegments': 256,
    'maxVisualRefinements':1,
    'maxPathSegments': 256, 'maxEffectRadius': 64,
    'maxOffscreenPixels': 8294400, 'maxResourceBytes': 67108864,
}

# Only implemented and verified drawing capabilities are advertised to models.
DRAWING_BASELINE = {
    'path': ['line', 'quadratic', 'cubic', 'close', 'fill', 'stroke', 'progress'],
    'gradient': ['linear', 'radial', 'alpha-stops'],
    'effect': ['shape-shadow', 'layer-blur', 'geometric-clip','source-sampling','seeded-noise-reveal'],
    'animation': ['multi-segment', 'non-overlap', 'hold-gaps', 'source-local-frames','finite-repeat','stagger','follow-path'],
    'spatial': ['viewport', 'planes', 'mesh', 'camera', 'lights', 'points', 'controlled-shader'],
    'text': ['fixed-font-400-700','spacing','multiline','wrap','alignment','counter','codepoint-reveal'],
    'attributes': ['width','height','radius','scaleX','scaleY','color','reveal','blur','dashOffset'],
}


def require(condition, code, message):
    if not condition:
        raise ContractError(code, message)


def fingerprint(value):
    return 'sha256:' + sha256(rfc8785.dumps(value)).hexdigest()


def configuration(parameters, *, working_document, font_fingerprint, base=None, resources=(), model=None):
    """Build immutable generation constraints after the normal save/publication step."""
    parameters = {**DEFAULTS, **parameters}
    catalog = ContractCatalog.shared_builtin()
    catalog.validate(SCHEMA + 'Parameters', parameters)
    width, height = dimensions(parameters)
    from .request_policy import request_policy
    value = {
        'policyVersion': POLICY_VERSION, 'promptVersion': PROMPT_VERSION,
        'checkerVersion': CHECKER_VERSION, 'rendererVersion': VERSION,
        'capabilityVersion': CAPABILITY_VERSION, 'spatialPolicy': deepcopy(SPATIAL_POLICY),
        'output': {'width': width, 'height': height,
                   'duration': parameters['duration'] * TICKS, 'ticksPerSecond': TICKS,
                   'frameRate': {'numerator': 30, 'denominator': 1}},
        'workingDocument': deepcopy(working_document), 'base': deepcopy(base),
        'fontFingerprint': font_fingerprint,
        'resources': sorted(deepcopy(list(resources)), key=lambda ref: ref['assetId']),
        'limits': deepcopy(LIMITS),
        'requestPolicy': request_policy(model),
    }
    from .author_document import FORMAT,COMPILER
    value.update(authorFormat=FORMAT,authorCompiler=COMPILER)
    from .styles import freeze
    style=freeze(parameters['visualStyle'])
    if style is not None:value['visualStyle']=style
    # One shared motion allocation for generation, repair and refinement.
    # A verified provider ceiling may lower output; unknown services retain
    # the conservative adapter ceiling without invented model capabilities.
    from ..models.context_window import reviewed_output_limit, CHAT_OUTPUT_TOKENS
    value['limits']['maxOutputTokens']=min(LIMITS['maxOutputTokens'],reviewed_output_limit(model) if model else CHAT_OUTPUT_TOKENS)
    catalog.validate(SCHEMA + 'GenerationConfiguration', value)
    ids = [ref['assetId'] for ref in value['resources']]
    require(len(ids) == len(set(ids)), 'MOTION_RESOURCE_DUPLICATE', '生成资源身份重复。')
    require(all(ref['kind']=='image' for ref in value['resources'])
            and (base is None or base['asset']['kind']=='motion'),
            'MOTION_GENERATION_RESOURCE_KIND', '二维生成资源仅接受图片，创作基础必须为动效分镜。')
    return value


def validate_configuration(value, parameters):
    ContractCatalog.shared_builtin().validate(SCHEMA + 'GenerationConfiguration', value)
    # Stored policy IDs describe immutable facts, not today's factory defaults.
    # Runtime availability is checked before executing, not when reading history.
    parameters = {**DEFAULTS, **parameters}
    ContractCatalog.shared_builtin().validate(SCHEMA+'Parameters', parameters)
    require(value.get('visualStyle',{}).get('id','none')==parameters['visualStyle'],
            'MOTION_GENERATION_STYLE', '冻结的视觉风格与生成参数不一致。')
    width, height = dimensions(parameters)
    require(value['output'] == {'width': width, 'height': height,
            'duration': parameters['duration']*TICKS, 'ticksPerSecond': TICKS,
            'frameRate': {'numerator': 30, 'denominator': 1}},
            'MOTION_GENERATION_POLICY', '冻结的输出与生成参数不一致。')
    refs = value['resources'];ids = [ref['assetId'] for ref in refs]
    require(len(ids) == len(set(ids)) and all(ref['kind']=='image' for ref in refs)
            and (value['base'] is None or value['base']['asset']['kind']=='motion'),
            'MOTION_GENERATION_POLICY', '冻结资源或创作基础无效。')


def validate_checkpoint(value, config):
    """Pure checks supplement the strict public checkpoint schema."""
    ContractCatalog.shared_builtin().validate(SCHEMA + 'GenerationCheckpoint', value)
    require(value['policyVersion'] == config['policyVersion'], 'MOTION_GENERATION_POLICY', '生成策略版本不一致。')
    rounds = value['rounds']
    require(len(rounds) <= config['limits']['maxRequests'], 'MOTION_GENERATION_BUDGET', '生成请求轮次超出预算。')
    require([r['round'] for r in rounds] == list(range(len(rounds))),
            'MOTION_GENERATION_ROUND', '生成请求轮次不连续。')
    require(len({r['requestId'] for r in rounds}) == len(rounds),
            'MOTION_GENERATION_ROUND', '生成请求身份重复。')
    for index, row in enumerate(rounds):
        require(index == len(rounds) - 1 or row['state'] == 'completed',
                'MOTION_GENERATION_REQUEST_UNKNOWN', '前一轮请求尚未确定，不能发起新请求。')
        require(row['state'] != 'completed' or row['response'] is not None,
                'MOTION_GENERATION_RESPONSE_MISSING', '已完成请求缺少响应证据。')
        if row['response']:
            require(row['response']['sizeBytes'] <= config['limits']['maxResponseBytes'],
                    'MOTION_GENERATION_BUDGET', '模型响应超过预算。')
        require(row['response'] is None or row['state']=='completed',
                'MOTION_GENERATION_ROUND', '完整响应必须与请求完成状态一起记录。')
    candidate = value['candidate']
    if candidate:
        require(candidate['sizeBytes']>0,'MOTION_GENERATION_RESPONSE_MISSING','候选分镜不能是空文件。')
        require(bool(rounds) and rounds[-1]['state']=='completed',
                'MOTION_GENERATION_RESPONSE_MISSING', '候选缺少完整的模型响应。')
        require(candidate['sizeBytes'] <= config['limits']['maxCandidateBytes'],
                'MOTION_GENERATION_BUDGET', '候选分镜超过预算。')
    evidence = value['evidence']
    if evidence:
        require(candidate is not None and evidence['candidateFingerprint'] == candidate['fingerprint']
                and evidence['rendererVersion'] == config['rendererVersion']
                and evidence['checkerVersion'] == config['checkerVersion']
                and evidence['configurationFingerprint'] == fingerprint(config),
                'MOTION_GENERATION_EVIDENCE', '检查证据不属于最终候选或固定生成依据。')
        frame_count = config['output']['duration'] // FRAME
        require(bool(evidence['frames']) and len(evidence['frames']) <= config['limits']['maxProbeFrames']
                and len(set(evidence['frames'])) == len(evidence['frames'])
                and all(0 <= frame < frame_count for frame in evidence['frames']),
                'MOTION_GENERATION_EVIDENCE', '试绘帧号或数量不合法。')
        require(not evidence['passed'] or {0,frame_count-1}<=set(evidence['frames']),
                'MOTION_GENERATION_EVIDENCE','通过证据必须覆盖首帧和最后有效帧。')
        if 'repeatChecks' in evidence:
            checks=evidence['repeatChecks'];frames=evidence['frames']
            require([v['frame'] for v in checks]==[frames[-1],frames[0],frames[len(frames)//2]],
                    'MOTION_GENERATION_EVIDENCE','重复帧检查必须属于本次试绘的首尾和中间代表帧。')
            maximum=max(16,config['output']['width']*config['output']['height']//10000)
            require(all(v['changedPixels']<=maximum and
                    (not v['byteExact'] or v['changedPixels']==v['maxChannelDifference']==0) for v in checks),
                    'MOTION_GENERATION_EVIDENCE','重复帧栅格误差证据无效。')
        if evidence.get('review'):
            require(evidence['review']['sourceFingerprint']==candidate['fingerprint'],
                    'MOTION_GENERATION_EVIDENCE','视觉证据不属于当前候选。')
    if value.get('visualBase'):
        base=value['visualBase'];checked=base['evidence']
        require(checked['passed'] and checked['candidateFingerprint']==base['candidate']['fingerprint']
                and checked['configurationFingerprint']==fingerprint(config),
                'MOTION_GENERATION_EVIDENCE','视觉修改前的技术通过基础无效。')
    require(sum(r.get('purpose')=='refine' for r in rounds)<=config['limits'].get('maxVisualRefinements',0),
            'MOTION_GENERATION_BUDGET','视觉修改次数超过冻结预算。')
    if value['stage'] in {'publishing', 'outputs_ready'}:
        require_generation_budget(value,config)
        require(bool(evidence) and evidence['passed'], 'MOTION_GENERATION_EVIDENCE', '正式发布缺少最终候选的合格检查。')


def validate_checkpoint_update(before, after):
    """Requests and completed response facts are append-only, including across restarts."""
    old = (before.get('checkpoint') or {}).get('motionGeneration')
    if old is None:
        return
    new = (after.get('checkpoint') or {}).get('motionGeneration')
    require(new is not None and old['policyVersion'] == new['policyVersion']
            and old['startedAt'] == new['startedAt'],
            'MOTION_GENERATION_HISTORY', '不能删除或重置动效生成执行记录。')
    require(new['elapsedMilliseconds']>=old['elapsedMilliseconds'],'MOTION_GENERATION_HISTORY','不能回退生成耗时。')
    require(all(new.get('stageMilliseconds',{}).get(k,0)>=v for k,v in old.get('stageMilliseconds',{}).items()),
            'MOTION_GENERATION_HISTORY','不能回退已记录的阶段耗时。')
    require(len(new['rounds']) >= len(old['rounds']), 'MOTION_GENERATION_HISTORY', '不能移除已记录的模型请求。')
    if old.get('visualBase'):
        require(old['visualBase']==new.get('visualBase'),'MOTION_GENERATION_HISTORY','不能替换视觉修改前固定的合格基础。')
    transitions = {'not_submitted': {'not_submitted', 'submitting'},
                   'submitting': {'submitting', 'accepted', 'completed', 'unknown','rejected'},
                   'accepted': {'accepted', 'completed', 'unknown'},
                   'unknown': {'unknown', 'completed'}, 'completed': {'completed'},'rejected':{'rejected'}}
    for a, b in zip(old['rounds'], new['rounds']):
        require((a['requestId'], a['round'],a['executionId'],a['estimatedInputTokens']) == (b['requestId'], b['round'],b['executionId'],b['estimatedInputTokens'])
                and b['state'] in transitions[a['state']]
                and all(a.get(k)==b.get(k) for k in ['baseCandidate','baseAuthor','purpose','budget','requestFingerprint']),
                'MOTION_GENERATION_HISTORY', '模型请求身份或状态回退。')
        if a['response'] is not None:
            require(a['response'] == b['response'], 'MOTION_GENERATION_HISTORY', '已记录响应不能被替换。')
        if a['state'] in {'completed','rejected'}:
            require(a == b, 'MOTION_GENERATION_HISTORY', '已完成请求记录不可修改。')


def require_generation_budget(value,config):
    """Keep actual provider usage truthful even when it exceeds an estimate.

    Over-budget facts may be recorded on a failed task. They cannot authorize a
    new request or publication; absent provider counters reserve their full bound.
    """
    require(value['elapsedMilliseconds']<=config['limits']['taskTimeoutSeconds']*1000,
            'MOTION_GENERATION_BUDGET','累计动效执行耗时超过预算。')
    from .repair_policy import counts
    used=counts(value)
    require(used['generate']<=1 and used['repair']<=config['limits']['maxRepairs']
            and used['refine']<=config['limits'].get('maxVisualRefinements',0)
            and len(value['rounds'])<=config['limits']['maxRequests'],
            'MOTION_GENERATION_BUDGET','模型请求分类次数或总次数超过冻结上限。')
    total=0
    for row in value['rounds']:
        usage=row['usage'];limit=config['limits']
        incoming=usage['inputTokens'] if usage['inputTokens'] is not None else row['estimatedInputTokens']
        outgoing=usage['outputTokens'] if usage['outputTokens'] is not None else limit['maxOutputTokens']
        require(incoming<=limit['maxInputTokens'] and outgoing<=limit['maxOutputTokens'],
                'MOTION_GENERATION_BUDGET','单轮模型用量超过生成预算。')
        total+=incoming+outgoing
    require(total<=config['limits']['maxTotalTokens'],'MOTION_GENERATION_BUDGET','累计模型用量超过生成预算。')


def local_recovery_ready(job):
    """File existence and content identity are rechecked by the executor on resume."""
    state = (job.get('checkpoint') or {}).get('motionGeneration')
    if not state or not state['rounds']:
        return False
    latest = state['rounds'][-1]
    if latest['state']=='not_submitted' and state['stage']=='requesting' and len(state['rounds'])>1:
        return all(r['state']=='completed' and r['response'] is not None for r in state['rounds'][:-1])
    return (latest['state'] == 'completed' and latest['response'] is not None
            and state['stage'] in {'parsing', 'checking', 'probing', 'repairing', 'reviewing', 'publishing', 'outputs_ready'})
