import asyncio
import base64
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from opendirector.application.shot_descriptions import describe_shot_frame

JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAP//////////////////////////////////////////"
    "////////////////////////////////////////////wAALCAABAAEBAREA/8QAFAABAAAA"
    "AAAAAAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
)


def config(**changes):
    value = {
        "id": "config-1",
        "kind": "agent",
        "url": "https://model.test/v1",
        "modelId": "vision-chat",
        "apiKey": "secret-key",
        "inputModalities": ["text", "image"],
        "protocol": "openai",
        "authMode": "bearer",
        "proxyMode": "direct",
    }
    value.update(changes)
    return value


def shot(**changes):
    value = {
        "id": "shot-0001",
        "startPts": 1000,
        "endPts": 3000,
        "timeBase": "1/1000",
        "representative": {
            "path": "frames/shot-0001.jpg",
            "pts": 1500,
            "timeBase": "1/1000",
            "seconds": 1.5,
        },
    }
    value.update(changes)
    return value


def _answer(**changes):
    value = {
        "subject": "A woman holding a lantern",
        "scene": "A snowy street at night",
        "framing": "Medium shot, centered",
    }
    value.update(changes)
    return json.dumps(value, ensure_ascii=False)


def test_describe_shot_frame_uses_real_chat_transport_and_frame_only_provenance():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": _answer()}}]}
        )

    original = shot()
    before = copy.deepcopy(original)
    row = asyncio.run(
        describe_shot_frame(
            config(), original, JPEG, transport=httpx.MockTransport(handler)
        )
    )

    assert len(calls) == 1
    assert str(calls[0].url) == "https://model.test/v1/chat/completions"
    payload = json.loads(calls[0].content)
    assert payload["model"] == "vision-chat"
    assert payload["max_tokens"] == 384
    assert payload["stream"] is False
    assert len(payload["messages"]) == 2
    assert payload["messages"][0]["role"] == "system"
    user = payload["messages"][1]
    assert user["role"] == "user"
    blocks = user["content"]
    assert [block["type"] for block in blocks] == ["text", "image_url"]
    assert "1.000000s" in blocks[0]["text"]
    assert "3.000000s" in blocks[0]["text"]
    assert "1.500000s" in blocks[0]["text"]
    image_url = blocks[1]["image_url"]["url"]
    assert image_url.startswith("data:image/jpeg;base64,")
    assert base64.b64decode(image_url.split(",", 1)[1]) == JPEG

    assert set(row) == {
        "shotId",
        "mode",
        "interpretation",
        "language",
        "inputFrame",
        "model",
        "description",
        "requestSeconds",
    }
    assert row["shotId"] == "shot-0001"
    assert row["mode"] == "frame_only"
    assert row["interpretation"] == "model_inference"
    assert row["language"] == "en-US"
    assert row["inputFrame"] == {
        "path": "frames/shot-0001.jpg",
        "sha256": hashlib.sha256(JPEG).hexdigest(),
        "pts": 1500,
        "timeBase": "1/1000",
        "seconds": 1.5,
    }
    assert row["model"] == {"configId": "config-1", "modelId": "vision-chat"}
    assert row["description"] == {
        "subject": "A woman holding a lantern",
        "scene": "A snowy street at night",
        "framing": "Medium shot, centered",
    }
    assert row["requestSeconds"] >= 0
    assert original == before

    stored = json.dumps(row, ensure_ascii=False)
    assert "secret-key" not in stored
    assert "model.test" not in stored
    assert base64.b64encode(JPEG).decode() not in stored


def test_describe_shot_frame_rejects_text_only_and_segmentation_before_http():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    for rejected in (
        config(inputModalities=["text"]),
        config(protocol="vllm_omni_segmentation"),
    ):
        with pytest.raises(ValueError):
            asyncio.run(
                describe_shot_frame(
                    rejected, shot(), JPEG, transport=httpx.MockTransport(handler)
                )
            )
    assert calls == []


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        json.dumps({"subject": 1, "scene": "s", "framing": "f"}),
        json.dumps({"subject": "s", "scene": "s", "framing": "f", "extra": "x"}),
        "",
    ],
)
def test_bad_model_json_raises_after_exactly_one_call(content):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    with pytest.raises(ValueError):
        asyncio.run(
            describe_shot_frame(
                config(), shot(), JPEG, transport=httpx.MockTransport(handler)
            )
        )
    assert len(calls) == 1


def test_fenced_json_is_accepted():
    calls = []
    content = "```json\n" + _answer() + "\n```"

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    row = asyncio.run(
        describe_shot_frame(
            config(), shot(), JPEG, transport=httpx.MockTransport(handler)
        )
    )

    assert len(calls) == 1
    assert row["description"]["subject"] == "A woman holding a lantern"


def test_chinese_is_requested_by_the_application_without_transport_rewriting():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": _answer(
            subject="手持灯笼的人物", scene="夜间雪地街道", framing="居中中景"
        )}}]})

    row = asyncio.run(describe_shot_frame(config(), shot(), JPEG, language="zh-CN",
        transport=httpx.MockTransport(handler)))
    assert "简体中文" in calls[0]["messages"][0]["content"]
    assert row["language"] == "zh-CN"
    assert row["description"]["subject"] == "手持灯笼的人物"


def test_default_token_budget_is_not_a_permanent_product_limit():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": _answer()}}]})

    asyncio.run(describe_shot_frame(config(), shot(), JPEG, max_tokens=512,
        transport=httpx.MockTransport(handler)))
    assert calls[0]["max_tokens"] == 512


def test_cli_explicit_four_shots_are_not_rejected_by_experiment_budget():
    ids = ["shot-0001", "shot-0002", "shot-0003", "shot-0004"]
    assert _cli_module()._selected_ids(ids) == ids


def test_cli_frame_path_stays_beneath_the_analysis_directory(tmp_path):
    module = _cli_module()
    base = tmp_path / "analysis"
    (base / "frames").mkdir(parents=True)
    inside = base / "frames" / "shot-0001.jpg"
    inside.write_bytes(JPEG)
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(JPEG)

    assert module._resolve_frame_path(base, "frames/shot-0001.jpg") == inside.resolve()
    with pytest.raises(ValueError):
        module._resolve_frame_path(base, str(outside))
    with pytest.raises(ValueError):
        module._resolve_frame_path(base, "../outside.jpg")

    (base / "frames" / "link.jpg").symlink_to(outside)
    with pytest.raises(ValueError):
        module._resolve_frame_path(base, "frames/link.jpg")


def _cli_module():
    path = (
        Path(__file__).resolve().parents[1]
        / "scripts"
        / "describe_reference_shots.py"
    )
    spec = importlib.util.spec_from_file_location("describe_reference_shots", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
