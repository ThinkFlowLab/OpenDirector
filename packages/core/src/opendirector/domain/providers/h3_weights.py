import hashlib
import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError, field_validator

from opendirector.domain.projects import ProjectError
from opendirector.domain.rule_facts import (
    H3_LORA_NAME_MAX, H3_LORA_PATH_MAX, H3_LORA_SCALE_MAX, H3_PARTITION_TASKS, H3_WEIGHT_SHIFT_MAX, H3_WEIGHT_STEPS_MAX,
)

H3Task = Literal['t2va', 'fl2va', 'ref2va']
Shift = Annotated[float, Field(gt=0, le=H3_WEIGHT_SHIFT_MAX, strict=True, allow_inf_nan=False)]
PARTITION_TASKS = {key or None: set(tasks) for key, tasks in H3_PARTITION_TASKS.items()}
MODE_TASKS = {'first_frame': {'t2va', 'fl2va'}, 'reference': {'ref2va'}, 'continuation': {'t2va', 'ref2va'}}
FAMILIES = {
    'lightx2v_turbo': re.compile(r'minimax_h3_(?:fl2v|ref2v)_turbo_.*\.safetensors'),
    'pika_flex_turbo': re.compile(r'pika_h3_flex_turbo_.*\.safetensors'),
    'flashgen': re.compile(r'.*flashgen.*\.safetensors', re.IGNORECASE),
    'pai_acc': re.compile(r'minimax-h3-(?:fl2va|ref2va)-acc-\d+step\.safetensors', re.IGNORECASE),
}


class H3Lora(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=H3_LORA_NAME_MAX, description='Adapter name sent to the service.')
    path: str = Field(min_length=1, max_length=H3_LORA_PATH_MAX, description='Adapter file path on the vLLM-Omni server.')
    scale: Annotated[float, Field(ge=0, le=H3_LORA_SCALE_MAX, strict=True, allow_inf_nan=False)] = Field(
        default=1.0, description="Multiplier applied on top of the adapter's own alpha/rank scaling.")

    @field_validator('name', 'path')
    @classmethod
    def text(cls, value):
        value = value.strip()
        if not value or any(ord(char) < 32 for char in value):
            raise ValueError('Invalid adapter text')
        return value


class VideoWeights(BaseModel):
    model_config = ConfigDict(extra='forbid')
    partition: Literal['fl2va', 'ref2va', 'combined'] | None = Field(default=None, exclude_if=lambda value: value is None,
        description="The server's --task-type; null keeps the adapter's video modes.")
    tasks: tuple[H3Task, ...] | None = Field(default=None, min_length=1, max_length=3, exclude_if=lambda value: value is None,
        description="H3 tasks the active weights serve; null serves every task of the partition.")
    delivery: Literal['request', 'server_merged'] = Field(default='request', exclude_if=lambda value: value == 'request',
        description='request sends lora with each job; server_merged means the server merged it at startup.')
    lora: tuple[H3Lora, ...] = Field(default=(), max_length=1, exclude_if=lambda value: not value,
        description='Server-local adapter activated by each request.')
    numInferenceSteps: Annotated[StrictInt, Field(ge=1, le=H3_WEIGHT_STEPS_MAX)] | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Denoising updates sent as num_inference_steps; null omits the field.')
    flowShift: Shift | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Video sigma shift sent as flow_shift; null omits the field.')
    audioFlowShift: Shift | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Audio sigma shift sent as extra_params.audio_flow_shift; null omits it.')
    sampler: Literal['euler', 'res_multistep', 'heun', 'dpmpp_2m'] | None = Field(default=None, exclude_if=lambda value: value is None,
        description='Sampler sent as extra_params.sampler; null omits it.')

    @field_validator('tasks')
    @classmethod
    def distinct(cls, value):
        return None if value is None else tuple(dict.fromkeys(value))


def weights_error(message='H3 权重配置无效，请检查分区、任务、LoRA 路径、强度与采样参数。', code='h3_weights_invalid'):
    return ProjectError(message, 422, code=code)


def check_video_weights(kind, protocol, profile, weights):
    if weights is None:
        return None
    if kind != 'video' or protocol != 'vllm_omni' or profile not in {'vllm-omni-h3', 'fasth3-omni'}:
        raise weights_error('H3 权重配置仅适用于 vLLM-Omni 上的 MiniMax-H3 或 FastH3 视频模型。', 'h3_weights_connection')
    try:
        value = VideoWeights.model_validate(weights)
    except (ValidationError, TypeError, ValueError):
        raise weights_error() from None
    return value.model_dump(mode='json') or None


def check_weight_rules(profile, weights, *, task=None):
    if profile == 'fasth3-omni' and set(weights) - {'lora', 'id'}:
        raise weights_error('FastH3 的权重声明只支持普通 LoRA，不能在此指定采样参数。', 'h3_weights_fasth3_sampling')
    served = served_tasks(weights)
    if not served:
        raise weights_error('H3 权重声明的任务不属于所选分区，请调整分区或任务。', 'h3_weights_task_partition')
    if task is not None and task not in served:
        raise task_error(task)
    if profile == 'fasth3-omni' and any(adapter_family(item['path']) for item in weights.get('lora', ())):
        raise weights_error('FastH3 只能加载普通 LoRA；Turbo、Pika、FlashGen 和 PAI 加速 LoRA 需要原版 MiniMax-H3 连接。',
                            'h3_weights_fasth3_family')


def adapter_family(path):
    name = path.replace('\\', '/').rstrip('/').rsplit('/', 1)[-1]
    return next((family for family, pattern in FAMILIES.items() if pattern.fullmatch(name)), None)


def served_tasks(weights):
    weights = weights or {}
    served = PARTITION_TASKS[weights.get('partition')]
    tasks = set(weights['tasks']) if weights.get('tasks') else served
    return tasks if tasks <= served else set()


def tasks_for_mode(mode, plan):
    if not plan:
        return MODE_TASKS.get(mode, set())
    enabled = set(plan['modes'])
    tasks = {'t2va'} if mode == 'continuation' or 'text' in enabled else set()
    if mode == 'first_frame':
        if 'first' in enabled:
            tasks.add('fl2va')
    elif enabled.intersection({'image', 'video'}) or (mode == 'continuation' and 'audio' in enabled):
        tasks.add('ref2va')
    return tasks


def task_error(task):
    return ProjectError(f'当前连接声明的 H3 分区或权重不能生成 {task} 任务，请换用对应的连接或调整参考素材。', 422,
                        code='h3_weights_task_unsupported')


REQUEST_FIELDS = ('delivery', 'lora', 'numInferenceSteps', 'flowShift', 'audioFlowShift', 'sampler')


def _weights_snapshot(weights):
    snapshot = VideoWeights.model_validate(weights or {}).model_dump(mode='json')
    sent = {key: snapshot[key] for key in REQUEST_FIELDS if key in snapshot}
    if sent:
        snapshot['id'] = 'sha256:' + hashlib.sha256(json.dumps(sent, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return snapshot


def video_weights_id(weights):
    return _weights_snapshot(weights).get('id')


def frozen_video_weights(config):
    return _weights_snapshot(config.get('videoWeights')) or None


def frozen_weights_id(parameters):
    return ((parameters or {}).get('h3Weights') or {}).get('id')


def with_accepted_weights(config, parameters):
    frozen = (parameters or {}).get('h3Weights')
    if not frozen and not config.get('videoWeights'):
        return config
    declared = {key: value for key, value in (frozen or {}).items() if key != 'id'}
    return {**config, 'videoWeights': declared or None}
