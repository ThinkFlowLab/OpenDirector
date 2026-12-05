"""Bounded frame-only descriptions for explicitly selected reference shots.

One representative JPEG is described per request through the configured chat
adapter. The result records the exact frame bytes and measured timing as model
inference; it is never treated as a source fact or a user edit.
"""

from fractions import Fraction
import hashlib
import json
import re
import time

from opendirector.domain.capabilities import ChatRequest, agent_input_modalities
from opendirector.domain.input_rules import input_rules
from opendirector.integrations.model_adapters import adapter_for
from opendirector.integrations.reference_inputs import data_uri, image_type, request_size

SCHEMA_VERSION = 1
DEFAULT_MAX_TOKENS = 384
MAX_FIELD_CHARS = 1200
LANGUAGES = {
    "en-US": "Write the three field values in English.",
    "zh-CN": "字段值请使用简体中文；画面无法确认的内容写“无法判断”。",
}
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.S)
_SYSTEM = (
    "You describe one representative still frame from a video shot. Return only "
    "a JSON object with exactly three non-empty string fields: \"subject\", "
    "\"scene\", and \"framing\". Report only what is visible in this single frame. "
    "You may mention visible pose or objects being held. Do not claim or infer "
    "temporal change, motion, actions across time, camera movement, audio, "
    "identities, named people, story meaning, or events that one frame cannot "
    "show. Write \"unclear\" instead of guessing. Your text is model inference "
    "about the frame, not a source fact or a user edit. Do not add prose outside "
    "the JSON object."
)


def validate_frame_description_config(config, *, transport=None):
    """Reject a configuration that cannot serve one frame description."""
    if not isinstance(config, dict):
        raise ValueError("镜头描述需要已配置的对话模型。")
    if config.get("kind") != "agent":
        raise ValueError("镜头描述需要已配置的对话模型（kind=agent）。")
    modalities = agent_input_modalities(config["kind"], config.get("inputModalities"))
    if "image" not in modalities:
        raise ValueError("镜头描述需要支持图片输入的对话模型，请启用图片输入模态。")
    if not config.get("id") or not config.get("modelId") or not config.get("url"):
        raise ValueError("模型配置缺少 id、modelId 或 url。")
    adapter = adapter_for(config, transport)
    if adapter is None or "text.chat" not in adapter.capabilities:
        raise ValueError("所选模型不提供文本对话能力，不能用于镜头描述。")


def frame_reference(shot):
    """Validate one shot and return its exact representative-frame provenance."""
    if not isinstance(shot, dict):
        raise ValueError("镜头记录无效。")
    shot_id = shot.get("id")
    if not isinstance(shot_id, str) or not shot_id.strip():
        raise ValueError("镜头缺少有效 id。")
    representative = shot.get("representative")
    if not isinstance(representative, dict):
        raise ValueError(f"镜头 {shot_id} 缺少代表帧。")
    path = representative.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"镜头 {shot_id} 的代表帧缺少路径。")
    start_pts = _integer(shot.get("startPts"), "startPts", shot_id)
    end_pts = _integer(shot.get("endPts"), "endPts", shot_id)
    pts = _integer(representative.get("pts"), "representative.pts", shot_id)
    if not start_pts <= pts < end_pts:
        raise ValueError(
            f"镜头 {shot_id} 的代表帧 PTS {pts} 不在区间 "
            f"[{start_pts}, {end_pts}) 内。"
        )
    shot_time_base = _time_base(shot.get("timeBase"), "timeBase", shot_id)
    representative_time_base = _time_base(
        representative.get("timeBase"), "representative.timeBase", shot_id
    )
    if shot_time_base != representative_time_base:
        raise ValueError(f"镜头 {shot_id} 的镜头与代表帧 timeBase 不一致。")
    seconds = round(float(Fraction(pts) * shot_time_base), 6)
    return {
        "path": path,
        "pts": pts,
        "timeBase": _time_base_text(shot_time_base),
        "seconds": seconds,
        "startSeconds": round(float(Fraction(start_pts) * shot_time_base), 6),
        "endSeconds": round(float(Fraction(end_pts) * shot_time_base), 6),
    }


async def describe_shot_frame(
    config, shot, image_bytes, *, transport=None,
    max_tokens=DEFAULT_MAX_TOKENS, language="en-US"
):
    """Describe one representative JPEG and return a frame-only provenance row."""
    validate_frame_description_config(config, transport=transport)
    frame = frame_reference(shot)
    if not isinstance(image_bytes, (bytes, bytearray)) or not image_bytes:
        raise ValueError("代表帧图片为空。")
    if image_type(image_bytes) != "image/jpeg":
        raise ValueError("镜头描述只接受 JPEG 代表帧。")
    if (
        not isinstance(max_tokens, int)
        or isinstance(max_tokens, bool)
        or max_tokens < 1
    ):
        raise ValueError("max_tokens 必须是正整数。")
    if language not in LANGUAGES:
        raise ValueError("language 必须是 en-US 或 zh-CN。")

    rules = input_rules(config)
    if len(image_bytes) > rules["imageBytes"]:
        raise ValueError("代表帧图片超过当前对话模型的参考图片大小限制。")
    messages = _messages(shot["id"], frame, image_bytes, language)
    request_size(messages, rules["requestBytes"])

    adapter = adapter_for(config, transport)
    started = time.perf_counter()
    content = await adapter.chat(
        config, ChatRequest(messages=tuple(messages), max_tokens=max_tokens)
    )
    request_seconds = round(time.perf_counter() - started, 6)
    description = _parse_description(content)

    return {
        "shotId": shot["id"],
        "mode": "frame_only",
        "interpretation": "model_inference",
        "language": language,
        "inputFrame": {
            "path": frame["path"],
            "sha256": hashlib.sha256(image_bytes).hexdigest(),
            "pts": frame["pts"],
            "timeBase": frame["timeBase"],
            "seconds": frame["seconds"],
        },
        "model": {"configId": config["id"], "modelId": config["modelId"]},
        "description": description,
        "requestSeconds": request_seconds,
    }


def _messages(shot_id, frame, image_bytes, language):
    text = (
        f"Shot {shot_id}: measured interval {frame['startSeconds']:.6f}s to "
        f"{frame['endSeconds']:.6f}s. Representative frame timestamp "
        f"{frame['seconds']:.6f}s (pts {frame['pts']}, "
        f"timeBase {frame['timeBase']}). Describe only this single still frame "
        "and return the JSON object with subject, scene, and framing."
    )
    return [
        {"role": "system", "content": _SYSTEM + " " + LANGUAGES[language]},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {
                    "type": "image_url",
                    "image_url": {"url": data_uri(image_bytes, "image/jpeg")},
                },
            ],
        },
    ]


class InvalidShotDescription(ValueError):
    """The returned text does not contain a usable shot description."""


def _parse_description(content):
    if not isinstance(content, str) or not content.strip():
        raise InvalidShotDescription("模型没有返回镜头描述。")
    text = content.strip()
    match = _FENCE.match(text)
    if match:
        text = match.group(1).strip()
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        raise InvalidShotDescription("模型返回的镜头描述不是有效 JSON。") from None
    if not isinstance(value, dict) or set(value) != {"subject", "scene", "framing"}:
        raise InvalidShotDescription(
            "模型返回的镜头描述必须且只能包含 subject、scene、framing。"
        )
    description = {}
    for key in ("subject", "scene", "framing"):
        item = value[key]
        if not isinstance(item, str):
            raise InvalidShotDescription(f"模型返回的 {key} 必须是非空字符串。")
        item = item.strip()
        if not item or len(item) > MAX_FIELD_CHARS:
            raise InvalidShotDescription(
                f"模型返回的 {key} 必须为 1–{MAX_FIELD_CHARS} 个字符。"
            )
        description[key] = item
    return description


def _integer(value, field, shot_id):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"镜头 {shot_id} 的 {field} 必须是整数 PTS。")
    return value


def _time_base(value, field, shot_id):
    if value is None:
        raise ValueError(f"镜头 {shot_id} 缺少 {field}。")
    try:
        result = Fraction(str(value).strip())
    except (TypeError, ValueError, ZeroDivisionError):
        raise ValueError(f"镜头 {shot_id} 的 {field} 不是有理时间基。") from None
    if result <= 0:
        raise ValueError(f"镜头 {shot_id} 的 {field} 必须为正数。")
    return result


def _time_base_text(value):
    return f"{value.numerator}/{value.denominator}"
