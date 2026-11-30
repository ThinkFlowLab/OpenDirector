"""Analyze a reference video into shots and representative JPEGs.

Example:
    python scripts/analyze_reference_shots.py input.mp4 --output /tmp/shots
"""

import argparse
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "packages/core/src"))

from opendirector.media.shot_detection import (  # noqa: E402
    DEFAULT_MAX_DURATION_SECONDS,
    DEFAULT_REPRESENTATIVE_INTENSITY_THRESHOLD,
    inspect_video_shots,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Reference video to analyze")
    parser.add_argument(
        "--output", type=Path, required=True, help="Directory for analysis.json and frames/"
    )
    parser.add_argument("--adaptive-threshold", type=float, default=3.0)
    parser.add_argument("--min-scene-seconds", type=float, default=0.1)
    parser.add_argument("--min-content-val", type=float, default=15.0)
    parser.add_argument("--max-width", type=int, default=640)
    parser.add_argument(
        "--representative-intensity-threshold",
        type=float,
        default=DEFAULT_REPRESENTATIVE_INTENSITY_THRESHOLD,
        help="Heuristic mean RGB threshold (0-255) for sampled-frame visibility",
    )
    parser.add_argument(
        "--max-duration-seconds",
        type=float,
        default=DEFAULT_MAX_DURATION_SECONDS,
    )
    arguments = parser.parse_args()

    result = inspect_video_shots(
        arguments.input,
        arguments.output,
        adaptive_threshold=arguments.adaptive_threshold,
        min_scene_seconds=arguments.min_scene_seconds,
        min_content_val=arguments.min_content_val,
        max_width=arguments.max_width,
        representative_intensity_threshold=(
            arguments.representative_intensity_threshold
        ),
        max_duration_seconds=arguments.max_duration_seconds,
    )

    analysis_path = arguments.output / "analysis.json"
    analysis_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        f"{result['source']['filename']}: {len(result['shots'])} shot(s), "
        f"{result['source']['decodedFrameCount']} frames, "
        f"{result['timings']['detectionSeconds']:.3f}s detection"
    )
    print(f"analysis: {analysis_path}")


if __name__ == "__main__":
    main()
