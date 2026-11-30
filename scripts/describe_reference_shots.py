"""Describe explicitly selected reference shots from an analysis.json sidecar.

Example:
    python scripts/describe_reference_shots.py \
        --analysis /tmp/shots/analysis.json \
        --repository /path/to/repository \
        --model-config-id 00000000-0000-0000-0000-000000000000 \
        --shot-id shot-0001 --shot-id shot-0002 \
        --output /tmp/shots/descriptions.json
"""

import argparse
import asyncio
import json
from pathlib import Path
import sys
from uuid import UUID

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "packages/core/src"))

from opendirector.application.shot_descriptions import (  # noqa: E402
    DEFAULT_MAX_TOKENS,
    LANGUAGES,
    SCHEMA_VERSION,
    describe_shot_frame,
    frame_reference,
    validate_frame_description_config,
)
from opendirector.infrastructure.model_configs import ModelConfigs  # noqa: E402
from opendirector.integrations.reference_inputs import image_type  # noqa: E402


def _resolve_frame_path(base, relative):
    base = Path(base).resolve()
    candidate = Path(relative)
    if candidate.is_absolute():
        raise ValueError("代表帧路径必须是 analysis 目录内的相对路径。")
    try:
        resolved = (base / candidate).resolve(strict=True)
    except OSError:
        raise ValueError(f"代表帧不存在：{relative}") from None
    if resolved != base and base not in resolved.parents:
        raise ValueError(f"代表帧路径越出 analysis 目录：{relative}")
    if not resolved.is_file():
        raise ValueError(f"代表帧不是普通文件：{relative}")
    return resolved


def _validate_output(analysis_path, output_path):
    if analysis_path.resolve() == output_path.resolve():
        raise ValueError("输出文件不能与 analysis 文件相同。")
    if output_path.exists() or output_path.is_symlink():
        raise ValueError(f"输出文件已存在，请显式选择新路径：{output_path}")


def _load_analysis(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"无法读取 analysis 文件：{path}") from None
    source = value.get("source") if isinstance(value, dict) else None
    source_sha = source.get("sha256") if isinstance(source, dict) else None
    if not isinstance(source_sha, str) or not source_sha:
        raise ValueError("analysis 文件缺少 source.sha256。")
    if not isinstance(value.get("shots"), list):
        raise ValueError("analysis 文件缺少 shots 列表。")
    return value, source_sha


def _selected_ids(shot_ids):
    ids = list(shot_ids)
    if not ids:
        raise ValueError("请明确选择至少一个镜头。")
    if len(set(ids)) != len(ids):
        raise ValueError("所选镜头 id 不能重复。")
    return ids


def _selected_shots(analysis, shot_ids):
    by_id = {
        shot.get("id"): shot
        for shot in analysis["shots"]
        if isinstance(shot, dict)
    }
    shots = []
    for shot_id in _selected_ids(shot_ids):
        shot = by_id.get(shot_id)
        if shot is None:
            raise ValueError(f"analysis 中不存在镜头：{shot_id}")
        shots.append(shot)
    return shots


def _write_output(output_path, source_sha, rows):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(
            {
                "schemaVersion": SCHEMA_VERSION,
                "sourceSha256": source_sha,
                "descriptions": rows,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


async def _describe_all(config, entries, output_path, source_sha, max_tokens, language):
    rows = []
    for shot, data in entries:
        row = await describe_shot_frame(
            config, shot, data, max_tokens=max_tokens, language=language
        )
        rows.append(row)
        _write_output(output_path, source_sha, rows)
        print(f"{row['shotId']}: described in {row['requestSeconds']:.3f}s")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, required=True)
    parser.add_argument("--repository", type=Path, required=True)
    parser.add_argument("--model-config-id", required=True)
    parser.add_argument("--shot-id", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--language", choices=tuple(LANGUAGES), default="en-US")
    arguments = parser.parse_args()

    if arguments.max_tokens < 1:
        parser.error("--max-tokens 必须是正整数")
    try:
        config_id = str(UUID(arguments.model_config_id))
    except (AttributeError, TypeError, ValueError):
        parser.error("--model-config-id 必须是 UUID")

    analysis_path = arguments.analysis.resolve()
    output_path = arguments.output
    _validate_output(analysis_path, output_path)
    analysis, source_sha = _load_analysis(analysis_path)
    shots = _selected_shots(analysis, arguments.shot_id)

    models_path = arguments.repository.resolve() / ".opendirector" / "models.json"
    if not models_path.is_file():
        raise ValueError(
            f"未找到已有模型配置：{models_path}；请先在现有设置中配置对话模型。"
        )
    config = ModelConfigs(arguments.repository).resolve(config_id, "agent")
    validate_frame_description_config(config)

    analysis_dir = analysis_path.parent
    entries = []
    for shot in shots:
        frame = frame_reference(shot)
        frame_path = _resolve_frame_path(analysis_dir, frame["path"])
        data = frame_path.read_bytes()
        if image_type(data) != "image/jpeg":
            raise ValueError(f"代表帧不是 JPEG：{frame['path']}")
        entries.append((shot, data))

    asyncio.run(
        _describe_all(
            config,
            entries,
            output_path,
            source_sha,
            arguments.max_tokens,
            arguments.language,
        )
    )
    print(f"descriptions: {output_path}")


if __name__ == "__main__":
    main()
