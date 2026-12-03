import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from opencode_ci_trace import save_opencode_trace


@pytest.mark.cpu
@pytest.mark.merge
@pytest.mark.skipif(sys.platform != "linux" or not shutil.which("gcc"), reason="Linux clock interposition")
def test_clock_probe_routes_known_future_read_and_exports_only_counters(tmp_path):
    def progress(stage, **facts):
        report = os.environ.get("OPENDIRECTOR_CI_CLOCK_PREFLIGHT_REPORT")
        if report:
            Path(report).write_text(json.dumps({"stage": stage, **facts}) + "\n", encoding="utf-8")

    source = Path(__file__).resolve().parents[1] / "scripts/ci/opencode_clock_probe.c"
    shim = tmp_path / "clock.so"
    progress("compile_shim")
    subprocess.run(["gcc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-shared", "-fPIC",
                    str(source), "-ldl", "-o", str(shim)], check=True)
    fake = tmp_path / "fake.c"
    fake.write_text("""#define _GNU_SOURCE
#include <time.h>
#include <sys/syscall.h>
#include <unistd.h>
int clock_gettime(clockid_t id, struct timespec *value) {
    int result = (int)syscall(SYS_clock_gettime, id, value);
    if (result == 0 && id == CLOCK_MONOTONIC) value->tv_sec += 2;
    return result;
}
""")
    fake_shim = tmp_path / "fake.so"
    progress("compile_fake")
    subprocess.run(["gcc", "-shared", "-fPIC", str(fake), "-o", str(fake_shim)], check=True)
    driver = tmp_path / "driver.c"
    driver.write_text("""#define _GNU_SOURCE
#include <stdio.h>
#include <time.h>
#include <sys/syscall.h>
#include <unistd.h>
int main(void) {
    struct timespec observed, kernel;
    if (clock_gettime(CLOCK_MONOTONIC, &observed) != 0) return 2;
    if (syscall(SYS_clock_gettime, CLOCK_MONOTONIC, &kernel) != 0) return 3;
    printf("%lld\\n", ((long long)observed.tv_sec - kernel.tv_sec) * 1000
           + (observed.tv_nsec - kernel.tv_nsec) / 1000000);
    return 0;
}
""")
    binary = tmp_path / "driver"
    progress("compile_driver")
    subprocess.run(["gcc", str(driver), "-o", str(binary)], check=True)
    cases = []
    for mode in ("libc", "syscall"):
        root = tmp_path / mode
        root.mkdir()
        progress(mode + "_driver")
        result = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=5,
            env={**os.environ, "LD_PRELOAD": f"{shim}:{fake_shim}", "OD_CI_CLOCK_MODE": mode,
                 "OD_CI_CLOCK_TARGET": str(binary.resolve()),
                 "OD_CI_BOUNDARIES": str(root / "process-boundaries.log")})
        ahead = int(result.stdout)
        progress(mode + "_value", aheadMs=ahead)
        assert ahead >= 1900 if mode == "libc" else abs(ahead) < 100
        save_opencode_trace(root, root / "reports", "clock", "probe")
        events = json.loads((root / "reports/clock.json").read_text())["events"]
        progress(mode + "_events", events=events)
        assert [event["event"] for event in events] == ["opencode.clockAhead", "opencode.clock"]
        assert events[0]["aheadMs"] >= 1900
        assert events[1]["clockSource"] == mode
        assert str(tmp_path) not in json.dumps(events)
        cases.append({"mode": mode, "aheadMs": ahead, "events": events})
    bypass = tmp_path / "bypass.log"
    progress("bypass")
    result = subprocess.run([str(binary)], check=True, capture_output=True, text=True, timeout=5,
        env={**os.environ, "LD_PRELOAD": f"{shim}:{fake_shim}", "OD_CI_CLOCK_MODE": "syscall",
             "OD_CI_CLOCK_TARGET": str(tmp_path / "other"), "OD_CI_BOUNDARIES": str(bypass)})
    bypass_ahead = int(result.stdout)
    progress("bypass_value", aheadMs=bypass_ahead)
    assert bypass_ahead >= 1900 and not bypass.exists()
    progress("passed", cases=cases, bypassAheadMs=bypass_ahead)


@pytest.mark.cpu
@pytest.mark.merge
def test_clock_events_drop_raw_identity_and_invalid_values(tmp_path):
    (tmp_path / "process-boundaries.log").write_text(
        "10 opencode.clock 987654 libc\n11 opencode.clockAhead 987654 2500\n"
        "12 opencode.clock 987654 private_canary\n13 opencode.clockAhead 987654 private_canary\n")
    save_opencode_trace(tmp_path, tmp_path / "reports", "clock", "probe")
    raw = (tmp_path / "reports/clock.json").read_text()
    assert "987654" not in raw and "private_canary" not in raw
    events = json.loads(raw)["events"]
    assert len(events) == 2 and events[0]["span"] == events[1]["span"]
