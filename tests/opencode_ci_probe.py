"""Optional Linux process boundaries for the bundled OpenCode CI fixture."""

import os
from pathlib import Path
import shutil
import re
import subprocess
import time

from opencode_ci_trace import native_symbol


def native_stack_probe(root, cli_pids):
    if os.environ.get("OPENDIRECTOR_CI_NATIVE_STACK") != "1":
        return
    for pid in cli_pids[-1:]:
        status, frames = "missing", []
        if shutil.which("gdb") and shutil.which("sudo") and shutil.which("timeout"):
            command = ["sudo", "-n", "timeout", "--signal=KILL", "3s", "gdb", "--batch", "--nx", "--quiet",
                       "-iex", "set auto-load off", "-iex", "set debuginfod enabled off",
                       "-ex", "set print thread-events off", "-ex", "set print frame-arguments none",
                       "-ex", "set print entry-values no", "-p", str(pid),
                       "-ex", "python import gdb; next(t for t in gdb.selected_inferior().threads() "
                       f"if t.ptid[1] == {int(pid)}).switch()",
                       "-ex", "bt 20", "-ex", "detach"]
            try:
                result = subprocess.run(command, capture_output=True, text=True, timeout=5,
                                        env={**os.environ, "DEBUGINFOD_URLS": "", "LC_ALL": "C"})
                for line in result.stdout.splitlines():
                    match = re.match(r"^#(\d+)\s+(?:0x[0-9a-fA-F]+\s+in\s+)?([^\s(]+)", line)
                    if match and int(match[1]) < 20:
                        frames.append((int(match[1]), native_symbol(match[2])))
                status = "timeout" if result.returncode in {124, 137} else (
                    "error" if result.returncode else "ok" if frames else "empty")
            except subprocess.TimeoutExpired:
                status = "timeout"
            except OSError:
                status = "error"
        with (root / "process-boundaries.log").open("a", encoding="utf-8") as output:
            output.write(f"{time.time()} opencode.stack {pid} {status}\n")
            for depth, symbol in frames[:20]:
                output.write(f"{time.time()} opencode.frame {pid} {depth} {symbol}\n")


def process_environment(root: Path, env: dict[str, str]):
    probe = root / "ci-probe"
    probe.mkdir(exist_ok=True)
    git = shutil.which("git", path=env.get("PATH", os.defpath))
    if git is None:
        return env
    startup = probe / "bash-env"
    startup.write_text("""unset BASH_ENV
printf '%s bash.start %s\n' "$EPOCHREALTIME" "$BASHPID" >> "$OD_CI_BOUNDARIES"
for od_fd in 1 2; do
    if [[ -p /proc/$BASHPID/fd/$od_fd ]]; then
        while read -r od_key od_value; do
            if [[ $od_key == ino: ]]; then
                printf '%s %s %s\\n' "$BASHPID" "$od_fd" "$od_value" >> "$OD_CI_BASH_PIPES"
                break
            fi
        done < "/proc/$BASHPID/fdinfo/$od_fd"
    fi
done
unset od_fd od_key od_value
trap 'rc=$?; printf "%s bash.exit %s %s\\n" "$EPOCHREALTIME" "$BASHPID" "$rc" >> "$OD_CI_BOUNDARIES"' EXIT
""", encoding="utf-8")
    git_probe = probe / "git"
    git_probe.write_text("""#!/bin/sh
operation=other
for arg do
    case "$arg" in
        add|write-tree|diff|diff-files|diff-index|check-ignore|rev-parse|ls-files|status|config|hash-object|cat-file)
            operation=$arg; break ;;
    esac
done
printf '%s git.start %s %s\n' "$(date +%s.%N)" "$$" "$operation" >> "$OD_CI_BOUNDARIES"
"$OD_CI_REAL_GIT" "$@"
rc=$?
printf '%s git.exit %s %s %s\n' "$(date +%s.%N)" "$$" "$operation" "$rc" >> "$OD_CI_BOUNDARIES"
exit "$rc"
""", encoding="utf-8")
    git_probe.chmod(0o700)
    clock_shim = env.get("OPENDIRECTOR_CI_CLOCK_SHIM")
    clock_env = {"LD_PRELOAD": clock_shim + (":" + env["LD_PRELOAD"] if env.get("LD_PRELOAD") else "")} if clock_shim else {}
    return {
        **env, **clock_env, "BASH_ENV": str(startup), "OD_CI_REAL_GIT": git,
        "OD_CI_BOUNDARIES": str(root / "process-boundaries.log"),
        "OD_CI_BASH_PIPES": str(root / "bash-pipes.log"),
        "PATH": str(probe) + os.pathsep + env.get("PATH", os.defpath),
    }


def _process_status(path):
    try:
        state, parent, *_ = (path / "stat").read_text().rsplit(") ", 1)[1].split()
        return state, parent
    except FileNotFoundError:
        return "gone", None
    except (OSError, IndexError, ValueError):
        return "unknown", None


def _cpu_ticks(path):
    try:
        fields = path.read_text().rsplit(") ", 1)[1].split()
        if fields[0] in {"Z", "X", "x"}:
            return None
        return int(fields[19]), int(fields[11]) + int(fields[12])
    except (OSError, IndexError, ValueError):
        return None


def cpu_probe(root, cli_pids):
    proc = Path("/proc")
    paths = {pid: (proc / str(pid) / "stat", proc / str(pid) / "task" / str(pid) / "stat")
             for pid in cli_pids}
    before = {pid: tuple(_cpu_ticks(path) for path in pair) for pid, pair in paths.items()}
    started = time.monotonic()
    time.sleep(0.2)
    after = {pid: tuple(_cpu_ticks(path) for path in pair) for pid, pair in paths.items()}
    elapsed_ms = round((time.monotonic() - started) * 1000)
    with (root / "process-boundaries.log").open("a", encoding="utf-8") as output:
        for pid in paths:
            old, new = before[pid], after[pid]
            if any(a is None or b is None or a[0] != b[0] or b[1] < a[1]
                   for a, b in zip(old, new)):
                continue
            total, main = (b[1] - a[1] for a, b in zip(old, new))
            output.write(f"{time.time()} opencode.cpu {pid} {elapsed_ms} {main} {total} "
                         f"{os.sysconf('SC_CLK_TCK')}\n")


def _pipe_holders(proc, pipes):
    holders = {pipe: [0, 0] for pipe in pipes}
    uid = os.getuid()
    for path in proc.iterdir():
        if not path.name.isdecimal():
            continue
        try:
            if path.stat().st_uid != uid:
                continue
            for descriptor in (path / "fd").iterdir():
                try:
                    pipe = os.readlink(descriptor)
                    if pipe not in holders:
                        continue
                    flags = next(line.split()[1] for line in
                                 (path / "fdinfo" / descriptor.name).read_text().splitlines()
                                 if line.startswith("flags:"))
                    access = int(flags, 8) & os.O_ACCMODE
                except (OSError, StopIteration, ValueError, IndexError):
                    continue
                if access in (os.O_RDONLY, os.O_RDWR):
                    holders[pipe][0] += 1
                if access in (os.O_WRONLY, os.O_RDWR):
                    holders[pipe][1] += 1
        except OSError:
            continue
    return holders


def watchdog_probe(root, cli_pids):
    proc = Path("/proc")
    boundaries = root / "process-boundaries.log"
    bash_pids = {}
    git_pids = {}
    if boundaries.is_file():
        for line in boundaries.read_text().splitlines():
            fields = line.split()
            if len(fields) == 3 and fields[1] == "bash.start" and fields[2].isdecimal():
                bash_pids[fields[2]] = {}
            if len(fields) == 4 and fields[1] == "git.start" and fields[2].isdecimal():
                git_pids[fields[2]] = fields[3]
    bash_pids = dict(list(bash_pids.items())[-4:])
    git_pids = dict(list(git_pids.items())[-8:])
    pipe_log = root / "bash-pipes.log"
    if pipe_log.is_file():
        for line in pipe_log.read_text().splitlines():
            fields = line.split()
            if len(fields) != 3:
                continue
            pid, descriptor, inode = fields
            if pid in bash_pids and descriptor in {"1", "2"} and inode.isdecimal():
                bash_pids[pid][descriptor] = f"pipe:[{inode}]"
    pipes = {pipe for descriptors in bash_pids.values() for pipe in descriptors.values()}
    holders = _pipe_holders(proc, pipes) if pipes else {}
    cli_identities = {str(pid) for pid in cli_pids}
    with boundaries.open("a", encoding="utf-8") as output:
        for pid in cli_pids:
            state, _ = _process_status(proc / str(pid))
            output.write(f"{time.time()} opencode.watchdog {pid} {state}\n")
        for pid, operation in git_pids.items():
            state, parent = _process_status(proc / pid)
            parent_role = "unknown" if parent is None else (
                "opencode" if parent in cli_identities else "other")
            output.write(f"{time.time()} git.watchdog {pid} {operation} {state} {parent_role}\n")
        for pid, descriptors in bash_pids.items():
            state, parent = _process_status(proc / pid)
            parent_role = "unknown"
            if parent is not None:
                parent_role = "opencode" if parent in cli_identities else "other"
            counts = [count for descriptor in ("1", "2") for count in
                      holders.get(descriptors.get(descriptor), ("-", "-"))]
            readers_out, writers_out, readers_err, writers_err = counts
            output.write(f"{time.time()} bash.watchdog {pid} {state} {parent_role} "
                         f"{readers_out} {writers_out} {readers_err} {writers_err}\n")


def gateway_probe(root, original):
    async def call(gateway, call_id, name, arguments):
        if not call_id.startswith("cli:"):
            return await original(gateway, call_id, name, arguments)
        receipt = "error"
        key = time.monotonic_ns()
        record_gateway_event(root, "gateway.start", key)
        try:
            result = await original(gateway, call_id, name, arguments)
            receipt = "error" if result.error else "success"
            return result
        finally:
            record_gateway_event(root, "gateway.return", key, receipt)

    return call


def record_gateway_event(root, event, key, status=""):
    try:
        with (root / "process-boundaries.log").open("a", encoding="utf-8") as output:
            output.write(f"{time.time()} {event} {key} {status}\n")
    except OSError:
        pass
