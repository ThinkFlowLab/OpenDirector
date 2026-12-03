"""Allowlisted timing evidence for bundled OpenCode test workers."""

from datetime import datetime
from heapq import heappush, heapreplace
import json
from math import isfinite
import os
from pathlib import Path
import re

from opencode_ci_resources import SAMPLE_FILE, read_resource_samples


MODEL_EVENTS = {
    "model.request", "model.response", "model.completed", "model.error", "model.cancelled",
}
NATIVE_EVENTS = {"step_start", "step_finish", "tool_use", "text", "error", "diagnostic"}
TOOLS = {"skill", "read", "bash", "glob", "grep"}
TOOL_STATES = {"pending", "running", "completed", "error"}
LOG_EVENTS = {"downloading ripgrep", "loop", "process", "stream", "initialized", "event connected", "tracking"}
LOG_LINE = re.compile(r'^timestamp=(\S+) level=\w+ .*?\bmessage=(?:"([^"]+)"|(\S+))')
BOUNDARY_EVENTS = {
    "bash.start", "bash.exit", "git.start", "git.exit", "gateway.start", "gateway.return",
    "bash.watchdog", "opencode.watchdog", "git.watchdog", "opencode.cpu",
    "opencode.stack", "opencode.frame",
    "opencode.clock", "opencode.clockAhead",
}
PROCESS_STATES = {"R", "S", "D", "Z", "T", "t", "X", "I", "gone", "unknown"}
PIPE_COUNTS = ("stdoutReaders", "stdoutWriters", "stderrReaders", "stderrWriters")
GIT_OPERATIONS = {
    "add", "write-tree", "diff", "diff-files", "diff-index", "check-ignore",
    "rev-parse", "ls-files", "status", "config", "hash-object", "cat-file", "other",
}
LIMIT = 256


def native_symbol(value):
    if (re.fullmatch(r"[A-Za-z0-9_:.$~<>]{1,160}", value)
            and value.startswith(("JSC::", "WTF::", "Bun::", "bun::", "uv_", "mi_",
                                  "__pthread", "epoll_", "pthread_"))):
        return value
    return "unknown"


def _number(value):
    return type(value) in (int, float) and abs(value) < 1e15 and isfinite(value)


def _json_event(line, source, turn):
    try:
        record = json.loads(line)
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    if source == "model":
        event, at = record.get("event"), record.get("timestamp")
        if not isinstance(event, str) or event not in MODEL_EVENTS or not _number(at):
            return None
        result = {"source": source, "turn": turn, "event": event, "at": at}
        for field in ("elapsedMs", "forwardedBytes"):
            if _number(record.get(field)):
                result[field] = record[field]
        return result

    native = record.get("native")
    if not isinstance(native, dict):
        return None
    event, at = native.get("type"), native.get("timestamp")
    if not isinstance(event, str) or event not in NATIVE_EVENTS or not _number(at):
        return None
    result = {"source": source, "turn": turn, "event": event, "at": at / 1000}
    if event == "tool_use":
        part = native.get("part")
        if not isinstance(part, dict):
            return result
        tool = part.get("tool")
        result["tool"] = tool if isinstance(tool, str) and tool in TOOLS else "other"
        state = part.get("state")
        if not isinstance(state, dict):
            return result
        status = state.get("status")
        if isinstance(status, str) and status in TOOL_STATES:
            result["status"] = status
        duration = state.get("time")
        if not isinstance(duration, dict):
            return result
        if _number(duration.get("start")) and _number(duration.get("end")):
            result["elapsedMs"] = duration["end"] - duration["start"]
    return result


def _log_event(line):
    match = LOG_LINE.match(line)
    if not match:
        return None
    at, quoted, token = match.groups()
    event = quoted or token
    if event not in LOG_EVENTS:
        return None
    try:
        timestamp = datetime.fromisoformat(at)
    except ValueError:
        return None
    if timestamp.tzinfo is not None:
        return {"source": "opencode", "event": event, "at": timestamp.timestamp()}
    return None


def _boundary_event(line, identities):
    fields = line.split()
    if len(fields) not in (3, 4, 5, 6, 7, 9):
        return None
    timestamp, event, key, *details = fields
    if event not in BOUNDARY_EVENTS or not re.fullmatch(r"[0-9]{1,22}", key):
        return None
    try:
        at = float(timestamp)
    except ValueError:
        return None
    if not _number(at):
        return None
    source, phase = event.split(".")
    result = {"source": source, "event": event, "at": at}
    if event == "opencode.clock":
        if len(details) != 1 or details[0] not in {"libc", "syscall"}:
            return None
        result["clockSource"] = details[0]
        result["span"] = identities.setdefault((source, key), len(identities) + 1)
        return result
    if event == "opencode.clockAhead":
        if len(details) != 1 or not re.fullmatch(r"[0-9]{1,12}", details[0]):
            return None
        result["aheadMs"] = int(details[0])
        result["span"] = identities.setdefault((source, key), len(identities) + 1)
        return result
    if event == "opencode.stack":
        if len(details) != 1 or details[0] not in {"ok", "empty", "error", "timeout", "missing"}:
            return None
        result["status"] = details[0]
        result["span"] = identities.setdefault((source, key), len(identities) + 1)
        return result
    if event == "opencode.frame":
        if len(details) != 2 or not details[0].isdigit() or int(details[0]) >= 20:
            return None
        result.update(depth=int(details[0]), symbol=native_symbol(details[1]))
        result["span"] = identities.setdefault((source, key), len(identities) + 1)
        return result
    if event == "opencode.cpu":
        if len(details) != 4 or any(not re.fullmatch(r"[0-9]{1,9}", value) for value in details):
            return None
        result.update(zip(("sampleMs", "mainTicks", "totalTicks", "ticksPerSecond"), map(int, details)))
        if result["sampleMs"] == 0 or result["ticksPerSecond"] == 0:
            return None
        result["span"] = identities.setdefault((source, key), len(identities) + 1)
        return result
    if source == "git":
        if not details or details[0] not in GIT_OPERATIONS:
            return None
        result["operation"] = details.pop(0)
    if phase == "exit":
        if len(details) != 1 or not re.fullmatch(r"[0-9]{1,3}", details[0]):
            return None
        result["exitCode"] = int(details.pop())
    if event == "gateway.return":
        if len(details) != 1 or details[0] not in {"success", "error"}:
            return None
        result["status"] = details.pop()
    if phase == "watchdog":
        count_fields = PIPE_COUNTS if source == "bash" else ()
        expected = 2 + len(count_fields) if source in {"bash", "git"} else 1
        if len(details) != expected or details[0] not in PROCESS_STATES:
            return None
        result["state"] = details.pop(0)
        if source in {"bash", "git"}:
            parent = details.pop(0)
            if parent not in {"opencode", "other", "unknown"}:
                return None
            result["parentRole"] = parent
        for field in count_fields:
            count = details.pop(0)
            if count == "-":
                continue
            if not re.fullmatch(r"[0-9]{1,7}", count):
                return None
            result[field] = int(count)
    if details:
        return None
    result["span"] = identities.setdefault((source, key), len(identities) + 1)
    return result


def save_opencode_trace(worker: Path, destination: Path, case: str, outcome: str):
    runner_samples = []
    events = []
    turns = {}
    identities = {}
    total = 0
    for folder, directories, files in os.walk(worker):
        directories.sort()
        for name in sorted(files):
            path = Path(folder) / name
            if name == SAMPLE_FILE:
                if not runner_samples:
                    runner_samples = read_resource_samples(path)
                continue
            is_trace = name.endswith((".model.jsonl", ".opencode.jsonl"))
            if not is_trace and name not in {"opencode.log", "process-boundaries.log"}:
                continue
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 4_000_000:
                continue
            if is_trace:
                key, source, _ = name.rsplit(".", 2)
                turn = turns.setdefault((folder, key), len(turns) + 1)
            with path.open(encoding="utf-8", errors="replace") as stream:
                for line in stream:
                    if is_trace:
                        event = _json_event(line, source, turn)
                    elif name == "process-boundaries.log":
                        event = _boundary_event(line, identities)
                    else:
                        event = _log_event(line)
                    if event:
                        total += 1
                        entry = (event["at"], total, event)
                        if len(events) < LIMIT:
                            heappush(events, entry)
                        elif entry > events[0]:
                            heapreplace(events, entry)
    ordered = [row for _, _, row in sorted(events)]
    start = min((row["at"] for row in (*ordered, *runner_samples)), default=0)
    for rows in (ordered, runner_samples):
        for row in rows:
            row["tMs"] = round((row.pop("at") - start) * 1000)
    report = {"case": case, "outcome": outcome, "droppedEvents": total - len(ordered), "events": ordered}
    if runner_samples:
        report["runnerSamples"] = runner_samples
    destination.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^a-zA-Z0-9_-]", "_", case)
    (destination / f"{name}.json").write_text(
        json.dumps(report, indent=2) + "\n",
        encoding="utf-8",
    )
