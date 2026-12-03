"""Bounded Linux resource samples for the diagnostic OpenCode regression."""

from contextlib import suppress
import json
from pathlib import Path
import threading
import time


SAMPLE_LIMIT = 110
SAMPLE_FILE = "runner-resources.jsonl"
PRESSURE_FIELDS = {
    "cpu": ("some",),
    "memory": ("some", "full"),
    "io": ("some", "full"),
}
SAMPLE_FIELDS = {
    "cpuTotalTicks", "cpuStealTicks", "memAvailableKiB",
    "cliIndex", "mainCpuNs", "mainRunQueueNs", "schedStatsEnabled",
    *(f"{resource}{kind.title()}Us" for resource, kinds in PRESSURE_FIELDS.items() for kind in kinds),
}


def sample_resources(proc, cli_pid):
    metrics = {}
    for resource, kinds in PRESSURE_FIELDS.items():
        with suppress(OSError, ValueError):
            for line in (proc / "pressure" / resource).read_text().splitlines():
                kind, *fields = line.split()
                if kind in kinds:
                    for field in fields:
                        if field.startswith("total="):
                            metrics[f"{resource}{kind.title()}Us"] = int(field.removeprefix("total="))
    with suppress(OSError, ValueError, IndexError):
        with (proc / "stat").open() as source:
            cpu = [int(field) for field in source.readline().split()[1:9]]
        metrics.update(cpuTotalTicks=sum(cpu), cpuStealTicks=cpu[7])
    with suppress(OSError, ValueError, IndexError):
        for line in (proc / "meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                metrics["memAvailableKiB"] = int(line.split()[1])
                break
    if cli_pid is not None:
        with suppress(OSError, ValueError):
            sample = (proc / str(cli_pid) / "schedstat").read_text().split()
            cpu, wait = map(int, sample[:2])
            metrics.update(mainCpuNs=cpu, mainRunQueueNs=wait)
        with suppress(OSError, ValueError):
            metrics["schedStatsEnabled"] = int((proc / "sys/kernel/sched_schedstats").read_text())
    return metrics


def start_resource_probe(root, cli_pids):
    """Sample before and during a worker without delaying watchdog cleanup."""
    stop = threading.Event()

    def record():
        with suppress(OSError), (root / SAMPLE_FILE).open("x", encoding="utf-8") as stream:
            for _ in range(SAMPLE_LIMIT):
                at = time.time()
                cli_index = len(cli_pids)
                pid = cli_pids[cli_index - 1] if cli_index else None
                metrics = sample_resources(Path("/proc"), pid)
                stream.write(json.dumps({"at": at, "cliIndex": cli_index, **metrics}) + "\n")
                stream.flush()
                if stop.wait(1):
                    break

    threading.Thread(target=record, daemon=True).start()
    return stop.set


def read_resource_samples(root):
    path = root / SAMPLE_FILE
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 100_000:
        return []
    samples = []
    with path.open(encoding="utf-8", errors="replace") as stream:
        for _, line in zip(range(SAMPLE_LIMIT), stream):
            with suppress(ValueError):
                data = json.loads(line)
                if not isinstance(data, dict):
                    continue
                at = data.get("at")
                if type(at) not in (float, int) or not 0 < at < 10_000_000_000:
                    continue
                samples.append({"at": at, **{key: value for key, value in data.items()
                                             if key in SAMPLE_FIELDS and type(value) is int and value >= 0}})
    return samples
