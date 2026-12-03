import json
import os
import shutil
import subprocess
import sys

import pytest

from opencode_ci_probe import process_environment, record_gateway_event, watchdog_probe
from opencode_ci_resources import SAMPLE_FILE, sample_resources
from opencode_ci_trace import LIMIT, save_opencode_trace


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
    save_opencode_trace(worker, destination, "test_example[image-model]", "watchdog")
    report, = destination.glob("*.json")
    contents = report.read_text(encoding="utf-8")
    assert canary not in contents
    assert json.loads(contents)["events"] == [
        {"source": "model", "turn": 1, "event": "model.completed", "elapsedMs": 3, "tMs": 0},
        {"source": "opencode", "turn": 1, "event": "tool_use", "tool": "bash",
         "status": "completed", "elapsedMs": 5, "tMs": 10},
        {"source": "opencode", "event": "loop", "tMs": 15},
    ]


@pytest.mark.cpu
@pytest.mark.merge
def test_runner_resources_align_to_model_events_and_drop_raw_fields(tmp_path):
    proc = tmp_path / "proc"
    (proc / "pressure").mkdir(parents=True)
    (proc / "pressure" / "cpu").write_text("some avg10=0.02 avg60=0.00 avg300=0.00 total=700\n")
    (proc / "pressure" / "io").write_text("some total=12\nfull total=8\n")
    (proc / "stat").write_text("cpu 100 10 30 70 4 3 2 1 50\n")
    (proc / "meminfo").write_text("MemFree: 300 kB\nMemAvailable: 800 kB\n")
    (proc / "41").mkdir()
    (proc / "41" / "schedstat").write_text("1234 987 20\n")
    metrics = sample_resources(proc, 41)
    assert metrics == {
        "cpuSomeUs": 700, "ioSomeUs": 12, "ioFullUs": 8, "cpuTotalTicks": 220,
        "cpuStealTicks": 1, "memAvailableKiB": 800, "mainCpuNs": 1234, "mainRunQueueNs": 987,
    }
    worker_case = tmp_path / "worker" / "test_case0"
    worker_case.mkdir(parents=True)
    (worker_case / SAMPLE_FILE).write_text(
        json.dumps({"at": 9, **metrics, "cliIndex": 1, "raw": "private-test-value"}) + "\n{",
        encoding="utf-8",
    )
    (worker_case / "run.model.jsonl").write_text(
        json.dumps({"event": "model.completed", "timestamp": 10}), encoding="utf-8",
    )
    reports = tmp_path / "reports"
    save_opencode_trace(tmp_path, reports, "passed", "worker-exit-zero")
    report = json.loads((reports / "passed.json").read_text())
    assert report["runnerSamples"] == [{**metrics, "cliIndex": 1, "tMs": 0}]
    assert report["events"][0]["tMs"] == 1000


@pytest.mark.cpu
@pytest.mark.merge
@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("bash") or not shutil.which("git"),
                    reason="Linux Bash and Git probe")
def test_process_probes_preserve_command_exit_and_do_not_record_arguments(tmp_path):
    canary = "private-test-value"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    env = process_environment(tmp_path, dict(os.environ))
    assert subprocess.run(["bash", "-c", "exit 7", canary], env=env).returncode == 7
    assert subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], env=env, cwd=repo,
                          capture_output=True, check=True).stdout.strip() == b"true"
    record_gateway_event(tmp_path, "gateway.start", 98765)
    record_gateway_event(tmp_path, "gateway.return", 98765, "success")
    destination = tmp_path / "reports"
    save_opencode_trace(tmp_path, destination, "probe", "watchdog")
    raw = (destination / "probe.json").read_text()
    assert canary not in raw and "98765" not in raw
    events = json.loads(raw)["events"]
    assert [event["event"] for event in events] == [
        "bash.start", "bash.exit", "git.start", "git.exit", "gateway.start", "gateway.return",
    ]
    assert events[1]["exitCode"] == 7
    assert events[2]["operation"] == events[3]["operation"] == "rev-parse"
    assert events[4]["span"] == events[5]["span"] and events[5]["status"] == "success"


@pytest.mark.cpu
@pytest.mark.merge
@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("bash") or not shutil.which("git"),
                    reason="Linux Bash and Git probe")
def test_watchdog_probe_distinguishes_exited_bash_from_open_pipe(tmp_path):
    env = process_environment(tmp_path, dict(os.environ))
    read_fd, write_fd = os.pipe()
    try:
        try:
            with subprocess.Popen(["bash", "-c", "exit 0"], env=env, stdout=write_fd, stderr=write_fd) as bash:
                os.waitid(os.P_PID, bash.pid, os.WEXITED | os.WNOWAIT)
                watchdog_probe(tmp_path, (os.getpid(),))
                assert bash.wait(timeout=5) == 0
            watchdog_probe(tmp_path, (os.getpid(),))
        finally:
            os.close(write_fd)
        watchdog_probe(tmp_path, (os.getpid(),))
    finally:
        os.close(read_fd)
    destination = tmp_path / "reports"
    save_opencode_trace(tmp_path, destination, "probe", "watchdog")
    events = json.loads((destination / "probe.json").read_text())["events"]
    start, exit_, zombie_cli, zombie, first_cli, held, second_cli, closed = events
    assert start["event"] == "bash.start" and exit_["event"] == "bash.exit"
    assert zombie_cli["event"] == first_cli["event"] == second_cli["event"] == "opencode.watchdog"
    assert first_cli["state"] == second_cli["state"] == "R"
    assert zombie["event"] == held["event"] == closed["event"] == "bash.watchdog"
    assert zombie["span"] == held["span"] == closed["span"] == start["span"]
    assert zombie["state"] == "Z" and zombie["parentRole"] == "opencode"
    assert held["state"] == closed["state"] == "gone"
    assert held["parentRole"] == closed["parentRole"] == "unknown"
    assert held["stdoutWriters"] == held["stderrWriters"] == 1
    assert closed["stdoutWriters"] == closed["stderrWriters"] == 0
    assert closed["stdoutReaders"] == closed["stderrReaders"] == 1
    assert set(held) == {
        "event", "source", "span", "state", "parentRole", "tMs",
        "stdoutReaders", "stdoutWriters", "stderrReaders", "stderrWriters",
    }


@pytest.mark.cpu
@pytest.mark.merge
def test_trace_cap_keeps_latest_events_across_files(tmp_path):
    (tmp_path / "a.model.jsonl").write_text(
        json.dumps({"event": "model.completed", "timestamp": LIMIT + 1}) + "\n", encoding="utf-8",
    )
    (tmp_path / "z.model.jsonl").write_text("".join(
        json.dumps({"event": "model.request", "timestamp": timestamp}) + "\n"
        for timestamp in range(LIMIT)
    ), encoding="utf-8")
    save_opencode_trace(tmp_path, tmp_path / "reports", "capped", "watchdog")
    report = json.loads((tmp_path / "reports/capped.json").read_text())
    assert report["droppedEvents"] == 1
    assert report["events"][-1]["event"] == "model.completed"
    assert report["events"][-1]["tMs"] == LIMIT * 1000


@pytest.mark.cpu
@pytest.mark.merge
def test_git_watchdog_exports_recent_process_relationships_without_raw_ids(tmp_path, monkeypatch):
    import opencode_ci_probe

    (tmp_path / "process-boundaries.log").write_text("".join(
        f"{pid} git.start {pid} diff\n{pid}.1 git.exit {pid} diff 0\n"
        for pid in range(100, 110)
    ), encoding="utf-8")
    statuses = {"200": ("R", "1"), "109": ("Z", "200"), "108": ("S", "300")}
    monkeypatch.setattr(opencode_ci_probe, "_process_status",
                        lambda path: statuses.get(path.name, ("gone", None)))
    watchdog_probe(tmp_path, (200,))
    save_opencode_trace(tmp_path, tmp_path / "reports", "git", "watchdog")
    events = json.loads((tmp_path / "reports/git.json").read_text())["events"]
    samples = [event for event in events if event["event"] == "git.watchdog"]
    assert len(samples) == 8
    assert [event["state"] for event in samples] == ["gone"] * 6 + ["S", "Z"]
    assert [event["parentRole"] for event in samples] == ["unknown"] * 6 + ["other", "opencode"]
    assert all(event["operation"] == "diff" for event in samples)
    starts = [event for event in events if event["event"] == "git.start"]
    assert [event["span"] for event in samples] == [event["span"] for event in starts[-8:]]
    assert all(set(event) == {"event", "source", "operation", "span", "state", "parentRole", "tMs"}
               for event in samples)


@pytest.mark.cpu
@pytest.mark.merge
@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("git"), reason="Linux Git probe")
def test_git_watchdog_observes_wrapper_exit_before_parent_reaps_it(tmp_path):
    env = process_environment(tmp_path, dict(os.environ))
    with subprocess.Popen(["git", "--version"], env=env, stdout=subprocess.DEVNULL) as child:
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        watchdog_probe(tmp_path, (os.getpid(),))
        assert child.wait(timeout=5) == 0
        watchdog_probe(tmp_path, (os.getpid(),))
    save_opencode_trace(tmp_path, tmp_path / "reports", "git", "watchdog")
    events = json.loads((tmp_path / "reports/git.json").read_text())["events"]
    samples = [event for event in events if event["event"] == "git.watchdog"]
    assert [event["state"] for event in samples] == ["Z", "gone"]
    assert [event["parentRole"] for event in samples] == ["opencode", "unknown"]
    exit_event, = [event for event in events if event["event"] == "git.exit"]
    assert exit_event["exitCode"] == 0
    assert samples[0]["span"] == samples[1]["span"] == exit_event["span"]


@pytest.mark.cpu
@pytest.mark.merge
def test_cpu_probe_exports_tick_deltas_and_omits_reused_processes(tmp_path, monkeypatch):
    import opencode_ci_probe as probe

    values = iter([(10, 100), (10, 50), (11, 30), None,
                   (10, 125), (10, 70), (12, 40), None])
    monkeypatch.setattr(probe, "_cpu_ticks", lambda path: next(values))
    times = iter([10, 10.25])
    monkeypatch.setattr(probe.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(probe.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(probe.os, "sysconf", lambda key: 100, raising=False)
    probe.cpu_probe(tmp_path, (123456, 234567))
    save_opencode_trace(tmp_path, tmp_path / "reports", "cpu", "watchdog")
    raw = (tmp_path / "reports/cpu.json").read_text()
    assert "123456" not in raw and "234567" not in raw
    assert json.loads(raw)["events"] == [{
        "event": "opencode.cpu", "source": "opencode", "sampleMs": 250,
        "mainTicks": 20, "totalTicks": 25, "ticksPerSecond": 100, "span": 1, "tMs": 0,
    }]


@pytest.mark.cpu
@pytest.mark.merge
def test_cpu_ticks_reads_stat_fields_with_spaces_and_parentheses_in_name(tmp_path):
    from opencode_ci_probe import _cpu_ticks

    stat = tmp_path / "stat"
    fields = ["S"] + ["0"] * 19
    fields[11], fields[12], fields[19] = "12", "3", "987"
    stat.write_text("42 (private ) process) " + " ".join(fields))
    assert _cpu_ticks(stat) == (987, 15)
    fields[0] = "Z"
    stat.write_text("42 (exited) " + " ".join(fields))
    assert _cpu_ticks(stat) is None
    stat.write_text("truncated")
    assert _cpu_ticks(stat) is None
    assert _cpu_ticks(tmp_path / "missing") is None


@pytest.mark.cpu
@pytest.mark.merge
@pytest.mark.skipif(sys.platform != "linux", reason="Linux per-thread CPU accounting")
def test_cpu_probe_observes_live_main_thread_work(tmp_path, monkeypatch):
    import time
    import opencode_ci_probe as probe

    def work(seconds):
        until = time.thread_time() + seconds
        while time.thread_time() < until:
            pass

    monkeypatch.setattr(probe.time, "sleep", work)
    probe.cpu_probe(tmp_path, (os.getpid(),))
    save_opencode_trace(tmp_path, tmp_path / "reports", "cpu", "watchdog")
    event, = json.loads((tmp_path / "reports/cpu.json").read_text())["events"]
    assert event["mainTicks"] > 0 and event["totalTicks"] > 0
    assert event["sampleMs"] >= 100 and event["ticksPerSecond"] == os.sysconf("SC_CLK_TCK")


@pytest.mark.cpu
@pytest.mark.merge
@pytest.mark.parametrize("returncode,expected", [(0, "ok"), (1, "error"), (137, "timeout")])
def test_native_stack_probe_bounds_and_sanitizes_debugger_output(tmp_path, monkeypatch, returncode, expected):
    from types import SimpleNamespace
    import opencode_ci_probe as probe

    monkeypatch.setenv("OPENDIRECTOR_CI_NATIVE_STACK", "1")
    monkeypatch.setattr(probe.shutil, "which", lambda name: name)

    def run(command, **kwargs):
        assert command[:6] == ["sudo", "-n", "timeout", "--signal=KILL", "3s", "gdb"]
        assert kwargs["timeout"] == 5
        assert command[-4:] == ["-ex", "bt 20", "-ex", "detach"]
        assert "set auto-load off" in command
        return SimpleNamespace(returncode=returncode, stdout=(
            "#0 0x123abc in JSC::Heap::collect () at /private/canary:42\n"
            "#1 private_canary (credential=private_canary)\n#2 ?? ()\n"
            "#99 JSC::ShouldNotExport ()\n"), stderr="private_canary")

    monkeypatch.setattr(probe.subprocess, "run", run)
    probe.native_stack_probe(tmp_path, (123456,))
    save_opencode_trace(tmp_path, tmp_path / "reports", "stack", "watchdog")
    raw = (tmp_path / "reports/stack.json").read_text()
    assert all(value not in raw for value in ("private", "123abc", "123456", "ShouldNotExport"))
    events = json.loads(raw)["events"]
    assert events[0]["status"] == expected
    assert [event["symbol"] for event in events[1:]] == ["JSC::Heap::collect", "unknown", "unknown"]


@pytest.mark.cpu
@pytest.mark.merge
def test_native_stack_probe_is_opt_in_and_handles_missing_tools_and_timeout(tmp_path, monkeypatch):
    import opencode_ci_probe as probe

    monkeypatch.delenv("OPENDIRECTOR_CI_NATIVE_STACK", raising=False)
    probe.native_stack_probe(tmp_path, (123,))
    assert not (tmp_path / "process-boundaries.log").exists()
    monkeypatch.setenv("OPENDIRECTOR_CI_NATIVE_STACK", "1")
    monkeypatch.setattr(probe.shutil, "which", lambda name: None)
    probe.native_stack_probe(tmp_path, (123,))
    monkeypatch.setattr(probe.shutil, "which", lambda name: name)

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("gdb", 5, output="private_canary")

    monkeypatch.setattr(probe.subprocess, "run", timeout)
    probe.native_stack_probe(tmp_path, (123,))
    save_opencode_trace(tmp_path, tmp_path / "reports", "stack", "watchdog")
    raw = (tmp_path / "reports/stack.json").read_text()
    assert "private_canary" not in raw
    assert [event["status"] for event in json.loads(raw)["events"]] == ["missing", "timeout"]


@pytest.mark.cpu
@pytest.mark.merge
@pytest.mark.skipif(sys.platform != "linux" or not all(shutil.which(name) for name in ("gdb", "sudo", "timeout")),
                    reason="Linux GDB attach tools")
def test_native_stack_probe_detaches_from_live_process(tmp_path, monkeypatch):
    from opencode_ci_probe import native_stack_probe

    monkeypatch.setenv("OPENDIRECTOR_CI_NATIVE_STACK", "1")
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"]) as child:
        try:
            native_stack_probe(tmp_path, (child.pid,))
            assert child.poll() is None
        finally:
            child.terminate()
            child.wait(timeout=5)
    save_opencode_trace(tmp_path, tmp_path / "reports", "stack", "watchdog")
    events = json.loads((tmp_path / "reports/stack.json").read_text())["events"]
    assert events[0]["status"] == "ok" and len(events) <= 21
