"""Run bundled OpenCode against a local mock without OpenDirector."""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import threading
import time


EVENT_TYPES = {"step_start", "step_finish", "text", "tool_use", "error"}
TOOL_NAMES = {"bash", "shell", "skill"}
TOOL_STATUSES = {"completed", "error", "running", "pending"}


class MockModel(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        received_ms = time.time_ns() // 1_000_000
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        tools = {t["function"]["name"] for t in payload.get("tools", ())}
        messages = payload["messages"]
        results = sum(item["role"] == "tool" for item in messages)
        self.server.events.append({
            "event": "request", "tMs": received_ms - self.server.wall_started_ms,
            "results": results, "bashEnabled": self.server.shell_tool in tools,
        })
        if results < self.server.tool_steps and self.server.shell_tool in tools:
            command = f"printf 'probe-{results + 1}\\n'"
            if self.server.fixture_shape:
                command = """sleep 1.7; printf '%s\\n' '{"status":"applied","changed":[]}'"""
            name = self.server.shell_tool
            arguments = {"command": command}
            if name == "bash":
                arguments["description"] = "Run a local no-op diagnostic"
            if self.server.skill_first and results == 0:
                name, arguments = "skill", {self.server.skill_identifier: "ci-probe"}
            delta = {"role": "assistant", "tool_calls": [{
                "index": 0, "id": f"call-{results + 1}", "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }]}
            reason = "tool_calls"
        else:
            delta, reason = {"role": "assistant", "content": "Mock model finished."}, "stop"
        chunk = {
            "id": f"completion-{results + 1}", "object": "chat.completion.chunk",
            "created": 1, "model": "probe-model",
        }
        deltas = [(delta, None), ({}, reason)]
        if self.server.fixture_shape:
            deltas.insert(0, ({"reasoning_content": "Check the request."}, None))
        data = "".join(
            "data: " + json.dumps({**chunk, "choices": [{"index": 0, "delta": part, "finish_reason": finish}]}) + "\n\n"
            for part, finish in deltas
        ) + "data: [DONE]\n\n"
        body = data.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(f"{len(body):x}\r\n".encode() + body + b"\r\n0\r\n\r\n")
        self.wfile.flush()
        self.close_connection = True
        self.server.events.append({
            "event": "response-complete", "tMs": time.time_ns() // 1_000_000 - self.server.wall_started_ms,
            "results": results, "finish": reason,
        })


def trial(
    binary, base, label, tool_steps, timeout, git_worktree, trace_bash, fixture_shape, skill_first, cli_v2,
):
    root = base / label
    work = root / "work"
    work.mkdir(parents=True)
    if git_worktree:
        subprocess.run(["git", "init", "-q", str(work)], check=True)
    skill_root = work / ".agents" / "skills"
    if skill_first:
        skill = skill_root / "ci-probe"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("---\nname: ci-probe\ndescription: Local fixture only\n---\nA local fixture skill.\n")
    with ThreadingHTTPServer(("127.0.0.1", 0), MockModel) as server:
        server.events, server.tool_steps = [], tool_steps
        server.fixture_shape = fixture_shape
        server.skill_first = skill_first
        server.shell_tool = "shell" if cli_v2 else "bash"
        server.skill_identifier = "id" if cli_v2 else "name"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        config = {
            "autoupdate": False, "default_agent": "probe",
            "agent": {"probe": {"mode": "primary", "prompt": "Follow the simulated task."},
                      "title": {"disable": True}},
            "permission": {"*": "deny", server.shell_tool: "allow"},
            "provider": {"mock": {
                "npm": "@ai-sdk/openai-compatible", "name": "Local mock",
                "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "local-fixture-only"},
                "models": {"probe-model": {"name": "probe-model"}},
            }},
        }
        if skill_first:
            config["skills"] = {"paths": [str(skill_root)]}
            config["permission"]["skill"] = {"*": "deny", "ci-probe": "allow"}
        env = {
            **os.environ,
            **{f"XDG_{name}_HOME": str(root / name.lower()) for name in ("CONFIG", "DATA", "STATE", "CACHE")},
            "OPENCODE_CONFIG_CONTENT": json.dumps(config),
            "OPENCODE_DISABLE_MODELS_FETCH": "1", "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1",
            "OPENCODE_DISABLE_CLAUDE_CODE_SKILLS": "1", "PWD": str(work),
        }
        env.pop("BASH_ENV", None)
        if trace_bash:
            hook = root / "bash-env"
            hook.write_text(
                'unset BASH_ENV\n'
                'printf "%s start\\n" "$EPOCHREALTIME" >> "$PROBE_SHELL_EVENTS"\n'
                """trap 'printf "%s exit:%s\\n" "$EPOCHREALTIME" "$?" >> "$PROBE_SHELL_EVENTS"' EXIT\n"""
            )
            env.update(BASH_ENV=str(hook), PROBE_SHELL_EVENTS=str(root / "shell-events"))
        command = [binary, "run", "--format", "json", "--agent", "probe", "--model", "mock/probe-model"]
        prompt = "Run the diagnostic."
        if cli_v2:
            command.extend(("--standalone", prompt))
        else:
            command.extend(("--dir", str(work), "--pure"))
        monotonic_started = time.monotonic()
        server.wall_started_ms = time.time_ns() // 1_000_000
        try:
            with subprocess.Popen(command, env=env, cwd=work, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, start_new_session=True) as process:
                try:
                    stdout, _ = process.communicate(input=None if cli_v2 else prompt + "\n", timeout=timeout)
                    timed_out = False
                except subprocess.TimeoutExpired:
                    timed_out = True
                    os.killpg(process.pid, signal.SIGKILL)
                    stdout, _ = process.communicate(timeout=5)
                process_done_ms = round((time.monotonic() - monotonic_started) * 1000)
        finally:
            server.shutdown()
            thread.join()
        events = []
        for line in stdout.splitlines():
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            kind = raw.get("type")
            if kind not in EVENT_TYPES:
                continue
            part = raw.get("part", {})
            tool, status = part.get("tool"), part.get("state", {}).get("status")
            timestamp = raw.get("timestamp")
            events.append({
                "event": kind, "tMs": timestamp - server.wall_started_ms if type(timestamp) is int else None,
                "tool": tool if tool in TOOL_NAMES else None, "status": status if status in TOOL_STATUSES else None,
                "snapshotPresent": bool(part.get("snapshot")),
            })
        shell = root / "shell-events"
        shell_events = []
        for line in shell.read_text().splitlines() if shell.exists() else []:
            timestamp, _, event = line.partition(" ")
            if event == "start" or (event.startswith("exit:") and event[5:].isdigit()):
                try:
                    t_ms = int(float(timestamp) * 1000) - server.wall_started_ms
                except (ValueError, OverflowError):
                    t_ms = None
                shell_events.append({"event": event, "tMs": t_ms})
        return {
            "case": label, "timeout": timed_out, "exitCode": process.returncode,
            "elapsedSeconds": round(process_done_ms / 1000, 2), "processDoneMs": process_done_ms,
            "events": events, "model": server.events,
            "shell": shell_events,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True)
    parser.add_argument("--cli-v2", action="store_true", help="Use the OpenCode 2.x command and tool interfaces.")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--fixture-shape", action="store_true")
    parser.add_argument("--skill-first", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    binary = str(Path(args.binary).resolve())
    assert Path(binary).is_file()
    shell_tool = "shell" if args.cli_v2 else "bash"
    reports = []

    def run(label, tools, git_worktree, trace_bash, skill_first):
        report = trial(binary, base, label, len(tools), args.timeout, git_worktree,
                       trace_bash, args.fixture_shape, skill_first, args.cli_v2)
        completed = [row["tool"] for row in report["events"]
                     if row["event"] == "tool_use" and row["status"] == "completed"]
        requests = [row["results"] for row in report["model"] if row["event"] == "request"]
        report["passed"] = (
            not report["timeout"] and report["exitCode"] == 0 and completed == tools
            and requests == list(range(len(tools) + 1))
            and any(row["event"] == "text" for row in report["events"])
            and [row["event"] for row in report["shell"]] == ["start", "exit:0"] * tools.count(shell_tool)
        )
        reports.append(report)
        print(json.dumps(report), flush=True)

    with tempfile.TemporaryDirectory(prefix="od-minimal-opencode-") as temporary:
        base = Path(temporary)
        run("text-control", [], False, False, False)
        tools = ["skill", shell_tool] if args.skill_first else [shell_tool, shell_tool]
        for index in range(args.repeats):
            for git_worktree in (False, True):
                run(f"bash-{index + 1}-git-{int(git_worktree)}", tools, git_worktree, True, args.skill_first)
    summary = {"total": len(reports), "passed": sum(report["passed"] for report in reports)}
    print(json.dumps(summary))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps({
            **summary, "ripgrepOnPath": shutil.which("rg") is not None, "cases": reports,
        }, indent=2) + "\n", encoding="utf-8")
    return 0 if all(report["passed"] for report in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
