from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path
import sys
import threading
import time
from typing import Any, Mapping

logger = logging.getLogger(__name__)

MAX_PREPARE_WORKERS = 2


def process_high_water_bytes() -> int | None:
    try:
        for line in Path('/proc/self/status').read_text(encoding='utf-8').splitlines():
            if line.startswith('VmHWM:'):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    try:
        import resource
        value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        return value if sys.platform == 'darwin' else value * 1024
    except (ImportError, OSError, ValueError):
        return None


@dataclass
class _PrepareCall:
    done: bool = False
    started: bool = False
    timed_out: bool = False
    abandoned: bool = False
    cancel_accounted: bool = False
    deadline: float | None = None
    timeout_wall: float | None = None
    abandon_wall: float | None = None
    finished_wall: float | None = None
    outcome: str = 'completed'
    context: Any = None
    error: BaseException | None = None
    wall_ms: float | None = None
    cpu_ms: float | None = None


@dataclass(frozen=True)
class MemoryPrepareResult:
    context: Any = None
    outcome: str = 'completed'
    waited_ms: float = 0.0
    wall_ms: float | None = None
    cpu_ms: float | None = None
    active_workers: int = 0
    metrics: dict[str, Any] | None = None
    error: BaseException | None = None


class MemoryPrepareRunner:
    def __init__(self, max_workers: int = MAX_PREPARE_WORKERS):
        if max_workers < 1:
            raise ValueError('max_workers must be at least 1')
        self.max_workers = max_workers
        self._slots = threading.BoundedSemaphore(max_workers)
        self._lock = threading.Lock()
        self._active = 0
        self._active_peak = 0
        self._dispatches = 0
        self._completed = 0
        self._failed = 0
        self._timeouts = 0
        self._rejected = 0
        self._cancelled = 0
        self._background_finished = 0
        self._background_wall_total = 0.0
        self._background_wall_max = 0.0
        self._background_cpu_total = 0.0
        self._background_cpu_max = 0.0
        self._memory_high_water = process_high_water_bytes()

    def _snapshot_locked(self) -> dict[str, Any]:
        return {
            'maxWorkers': self.max_workers,
            'activeWorkers': self._active,
            'activeWorkersPeak': self._active_peak,
            'dispatches': self._dispatches,
            'completed': self._completed,
            'failed': self._failed,
            'timeoutCount': self._timeouts,
            'rejectedCount': self._rejected,
            'cancelledCount': self._cancelled,
            'backgroundFinished': self._background_finished,
            'backgroundWallMsTotal': round(self._background_wall_total, 3),
            'backgroundWallMsMax': round(self._background_wall_max, 3),
            'backgroundWorkerCpuMsTotal': round(self._background_cpu_total, 3),
            'backgroundWorkerCpuMsMax': round(self._background_cpu_max, 3),
            'memoryHighWaterBytes': self._memory_high_water,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def _result_from_call(self, call: _PrepareCall, waited_ms: float, outcome: str,
                          active: int, snapshot: dict[str, Any]) -> MemoryPrepareResult:
        return MemoryPrepareResult(
            context=call.context if outcome == 'completed' else None,
            outcome=outcome,
            waited_ms=round(waited_ms, 3),
            wall_ms=round(call.wall_ms, 3) if call.wall_ms is not None else None,
            cpu_ms=round(call.cpu_ms, 3) if call.cpu_ms is not None else None,
            active_workers=active,
            metrics=snapshot,
            error=call.error,
        )

    def _mark_timeout_locked(self, call: _PrepareCall, wall: float | None) -> None:
        if call.timed_out:
            return
        call.timed_out = True
        call.timeout_wall = wall
        self._timeouts += 1

    def _release_cancelled_future(self, call: _PrepareCall, future: asyncio.Future) -> None:
        if not future.cancelled():
            return
        with self._lock:
            if call.done or call.started:
                return
            call.done = True
            call.outcome = 'cancelled'
            self._active -= 1
            self._slots.release()

    def _run(self, call: _PrepareCall, target, args, kwargs, fields) -> None:
        with self._lock:
            if call.done:
                return
            call.started = True
        started = time.perf_counter()
        cpu_started = time.thread_time()
        context = None
        error = None
        outcome = 'completed'
        try:
            context = target(*args, **kwargs)
        except BaseException as exc:
            error = exc
            outcome = 'failed'
        finished_wall = time.perf_counter()
        residual = None
        background = False
        with self._lock:
            wall_ms = (finished_wall - started) * 1000
            cpu_ms = (time.thread_time() - cpu_started) * 1000
            call.done = True
            call.finished_wall = finished_wall
            call.outcome = outcome
            call.context = context
            call.error = error
            call.wall_ms = wall_ms
            call.cpu_ms = cpu_ms
            if call.deadline is not None and finished_wall > call.deadline and not call.abandoned:
                self._mark_timeout_locked(call, call.deadline)
            background = call.timed_out or call.abandoned
            if background:
                marker = call.abandon_wall if call.abandoned else call.timeout_wall
                marker = marker if marker is not None else started
                residual = max(0.0, (finished_wall - marker) * 1000)
                self._background_finished += 1
                self._background_wall_total += residual
                self._background_wall_max = max(self._background_wall_max, residual)
                self._background_cpu_total += cpu_ms
                self._background_cpu_max = max(self._background_cpu_max, cpu_ms)
            if outcome == 'completed':
                self._completed += 1
            else:
                self._failed += 1
            self._active -= 1
            high_water = process_high_water_bytes()
            if high_water is not None and (
                self._memory_high_water is None or high_water > self._memory_high_water
            ):
                self._memory_high_water = high_water
            active = self._active
            snapshot = self._snapshot_locked()
            self._slots.release()
        if background:
            field_text = ' '.join(f'{key}={value}' for key, value in (fields or {}).items())
            logger.warning(
                'agent.memory.context.background_finished %s wall_ms=%.3f worker_cpu_ms=%.3f '
                'residual_wall_ms=%.3f active_workers=%d active_workers_peak=%d timeout_count=%d '
                'rejected_count=%d memory_high_water_bytes=%s',
                field_text, wall_ms, cpu_ms, residual or 0.0, active,
                snapshot['activeWorkersPeak'], snapshot['timeoutCount'],
                snapshot['rejectedCount'], snapshot['memoryHighWaterBytes'],
            )

    async def prepare(self, target, *args, timeout: float, fields: Mapping[str, Any] | None = None,
                      **kwargs) -> MemoryPrepareResult:
        if not self._slots.acquire(blocking=False):
            with self._lock:
                self._rejected += 1
                active = self._active
                snapshot = self._snapshot_locked()
            return MemoryPrepareResult(outcome='rejected', active_workers=active, metrics=snapshot)
        started = time.perf_counter()
        call = _PrepareCall(deadline=started + max(0.0, timeout))
        with self._lock:
            self._dispatches += 1
            self._active += 1
            self._active_peak = max(self._active_peak, self._active)
            active = self._active
        try:
            future = asyncio.get_running_loop().run_in_executor(
                None, self._run, call, target, args, kwargs, dict(fields or {}))
        except BaseException:
            with self._lock:
                self._active -= 1
                self._slots.release()
            raise
        future.add_done_callback(lambda done: self._release_cancelled_future(call, done))
        try:
            remaining = max(0.0, (call.deadline or started) - time.perf_counter())
            await asyncio.wait_for(asyncio.shield(future), remaining)
        except TimeoutError:
            waited_ms = (time.perf_counter() - started) * 1000
            with self._lock:
                if call.done:
                    active = self._active
                    snapshot = self._snapshot_locked()
                    if call.timed_out or (
                        call.finished_wall is not None and call.finished_wall > (call.deadline or started)
                    ):
                        self._mark_timeout_locked(call, call.deadline)
                        return self._result_from_call(call, waited_ms, 'timeout', active, snapshot)
                    outcome = 'completed' if call.outcome == 'completed' else 'failed'
                    return self._result_from_call(call, waited_ms, outcome, active, snapshot)
                self._mark_timeout_locked(call, time.perf_counter())
                active = self._active
                snapshot = self._snapshot_locked()
            return MemoryPrepareResult(
                outcome='timeout', waited_ms=round(waited_ms, 3), active_workers=active, metrics=snapshot,
            )
        except asyncio.CancelledError:
            with self._lock:
                if not call.done:
                    call.abandoned = True
                    call.abandon_wall = time.perf_counter()
                    self._cancelled += 1
                elif call.outcome == 'cancelled' and not call.cancel_accounted:
                    call.cancel_accounted = True
                    self._cancelled += 1
            raise
        waited_ms = (time.perf_counter() - started) * 1000
        with self._lock:
            active = self._active
            snapshot = self._snapshot_locked()
            if call.timed_out:
                return self._result_from_call(call, waited_ms, 'timeout', active, snapshot)
            outcome = 'completed' if call.outcome == 'completed' else 'failed'
            return self._result_from_call(call, waited_ms, outcome, active, snapshot)


DEFAULT_RUNNER = MemoryPrepareRunner(MAX_PREPARE_WORKERS)


async def prepare_memory_context_async(target, *args, timeout: float,
                                       fields: Mapping[str, Any] | None = None,
                                       **kwargs) -> MemoryPrepareResult:
    return await DEFAULT_RUNNER.prepare(target, *args, timeout=timeout, fields=fields, **kwargs)


def memory_prepare_metrics() -> dict[str, Any]:
    return DEFAULT_RUNNER.snapshot()
