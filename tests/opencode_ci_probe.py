"""Optional Linux process boundaries for the bundled OpenCode CI fixture."""

import os
from pathlib import Path
import shutil
import time


def process_environment(root: Path, env: dict[str, str]):
    probe = root / "ci-probe"
    probe.mkdir(exist_ok=True)
    git = shutil.which("git", path=env.get("PATH", os.defpath))
    if git is None:
        return env
    startup = probe / "bash-env"
    startup.write_text("""unset BASH_ENV
printf '%s bash.start %s\n' "$EPOCHREALTIME" "$BASHPID" >> "$OD_CI_BOUNDARIES"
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
    return {
        **env, "BASH_ENV": str(startup), "OD_CI_REAL_GIT": git,
        "OD_CI_BOUNDARIES": str(root / "process-boundaries.log"),
        "PATH": str(probe) + os.pathsep + env.get("PATH", os.defpath),
    }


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
