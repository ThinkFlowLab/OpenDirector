import json

import pytest

from opencode_ci_trace import save_failure_trace


@pytest.mark.cpu
@pytest.mark.merge
def test_failed_opencode_export_keeps_timeline_and_drops_raw_content(tmp_path):
    worker = tmp_path / "worker"
    worker.mkdir()
    canary = "private-test-value"
    (worker / "run.model.jsonl").write_text(
        json.dumps({"event": "model.completed", "timestamp": 10, "elapsedMs": 3,
                    "payload": canary, "requestId": canary}) + "\n{", encoding="utf-8",
    )
    (worker / "run.opencode.jsonl").write_text(
        json.dumps({"native": {"type": "tool_use", "timestamp": 10010, "part": {
            "tool": "bash", "state": {"status": "completed", "time": {"start": 10004, "end": 10009},
                                     "input": canary, "output": canary},
        }}}), encoding="utf-8",
    )
    (worker / "opencode.log").write_text(
        f'timestamp=1970-01-01T00:00:10.015Z level=INFO run=sample message=loop private={canary}\n'
        f'timestamp=1970-01-01T00:00:10.016Z level=INFO run=sample message="{canary}"\n',
        encoding="utf-8",
    )
    destination = tmp_path / "reports"
    save_failure_trace(worker, destination, "test_example[image-model]", "watchdog")
    report, = destination.glob("*.json")
    contents = report.read_text(encoding="utf-8")
    assert canary not in contents
    assert json.loads(contents)["events"] == [
        {"source": "model", "turn": 1, "event": "model.completed", "elapsedMs": 3, "tMs": 0},
        {"source": "opencode", "turn": 1, "event": "tool_use", "tool": "bash",
         "status": "completed", "elapsedMs": 5, "tMs": 10},
        {"source": "opencode", "event": "loop", "tMs": 15},
    ]
