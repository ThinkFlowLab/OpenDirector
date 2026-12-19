"""Reproducible timing for draft saves over a long conversation history.

Run against synthetic data so the numbers are comparable between revisions:

    python scripts/bench_conversation_storage.py --messages 2000 --draft-saves 30

Each save opens a fresh store, reads the active conversation, changes the draft
and writes it back. ``--json`` prints one machine-readable object. The synthetic
project is created in a temporary directory and removed afterwards.
"""

import argparse
import json
import math
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE / "packages/core/src"), str(SOURCE / "apps/api/src")]

from opendirector.agent.conversations import ConversationIndex  # noqa: E402

DEFAULTS = {
    "draft": "",
    "draftContent": None,
    "assets": [],
    "runtime": "default",
    "runtimeModel": None,
    "harnessModels": {},
    "thinking": "auto",
    "builtinModelThinking": {},
    "modelSelections": {},
    "skills": [],
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--messages", type=int, default=2000)
    parser.add_argument("--draft-saves", type=int, default=30)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    text = "x" * 200
    root = Path(tempfile.mkdtemp(prefix="opendirector-conversation-bench-"))
    try:
        project_id = uuid4()
        store = ConversationIndex(root, project_id, DEFAULTS)
        cid = store.active
        messages = [
            {
                "id": str(uuid4()),
                "role": "user" if index % 2 == 0 else "assistant",
                "text": f"{index}:{text}",
                "status": "complete",
            }
            for index in range(args.messages)
        ]
        store.save({"conversationId": cid, "messages": messages})
        timings = []
        for step in range(args.draft_saves):
            started = time.perf_counter()
            current = ConversationIndex(root, project_id, DEFAULTS)
            value = current.get(cid)
            value["draft"] = f"draft-{step}"
            current.save(value)
            timings.append((time.perf_counter() - started) * 1000)
        ordered = sorted(timings)
        result = {
            "messages": args.messages,
            "draft_saves": args.draft_saves,
            "median_ms": round(statistics.median(timings), 3),
            "p95_ms": round(ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)], 3),
            "max_ms": round(max(timings), 3),
        }
        if args.json:
            print(json.dumps(result))
        else:
            for key, value in result.items():
                print(f"{key}: {value}")
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
