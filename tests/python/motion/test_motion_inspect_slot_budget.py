from __future__ import annotations

import threading
import time as real_time

import pytest

from opendirector.application.motion import motion_web_render as mwr

pytestmark = pytest.mark.cpu

_WEB = {
    "version": 1,
    "baseWidth": 1280,
    "baseHeight": 720,
    "html": '<h1 data-clip-id="t1">Hi</h1>',
    "css": "",
    "script": "",
}

_WORK_BUDGET_FLOOR_SECONDS = 3.0
_BUDGET_SECONDS = _WORK_BUDGET_FLOOR_SECONDS - 2.0
_SLOT_WAIT_SECONDS = _WORK_BUDGET_FLOOR_SECONDS - 0.1
_POLLS_UNTIL_READY = 3


class _Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def monotonic(self) -> float:
        return self.now

    def __getattr__(self, name: str):
        return getattr(real_time, name)


class _OccupiedSlots:
    def __init__(self, clock: _Clock) -> None:
        self._clock = clock
        self.granted = 0
        self.released = 0

    def acquire(self, timeout=None) -> bool:
        self.granted += 1
        self._clock.now += _SLOT_WAIT_SECONDS
        return True

    def release(self) -> None:
        self.released += 1


class _NeverFreeSlots:
    def __init__(self, clock: _Clock) -> None:
        self._clock = clock
        self.attempts = 0

    def acquire(self, timeout=None) -> bool:
        self.attempts += 1
        self._clock.now += 0.1
        return False

    def release(self) -> None:
        return None


class _CaptureReached(Exception):
    pass


class _FakeChrome:
    def __init__(self, clock: _Clock) -> None:
        self._clock = clock
        self.session_id = "fake-session"
        self.proc = None
        self.cancel_event = None
        self.started = False
        self.closed = False
        self.polls = 0
        self.reached_capture = False

    def start(self) -> None:
        self.started = True

    def configure_network_policy(self, **kwargs) -> None:
        return None

    def pump_events(self, timeout) -> None:
        return None

    def send(self, method, params=None, session_id=None):
        params = params or {}
        expression = str(params.get("expression") or "")
        self._clock.now += 0.05
        if "getTimelineSummary" in expression:
            self.reached_capture = True
            raise _CaptureReached("frame capture started")
        if "inspectFrame" in expression:
            self.polls += 1
            self._clock.now += 0.15
            return {"result": {"value": self.polls >= _POLLS_UNTIL_READY}}
        return {"result": {"value": True}}

    def close(self) -> None:
        self.closed = True


def _inspect_with(monkeypatch, slots, chrome):
    monkeypatch.setattr(mwr, "time", slots._clock)
    monkeypatch.setattr(mwr, "_CHROME_CONCURRENCY_SEMAPHORE", slots)
    monkeypatch.setattr(mwr, "find_chrome_binary", lambda: "/fake/chrome")
    monkeypatch.setattr(mwr, "_ChromePipeSession", lambda *args, **kwargs: chrome)
    return mwr.inspect_web_motion_frames(web=_WEB, deadline_seconds=_BUDGET_SECONDS)


def test_inspect_budget_survives_the_wait_for_a_chrome_slot(monkeypatch):
    clock = _Clock()
    slots = _OccupiedSlots(clock)
    chrome = _FakeChrome(clock)

    result = _inspect_with(monkeypatch, slots, chrome)

    assert chrome.started, result
    assert chrome.reached_capture, (
        "the inspect never reached frame capture: "
        f"{result.get('errorCode')} {result.get('error')}"
    )
    assert result.get("errorCode") != "motion_inspect_timeout", result


def test_inspect_reports_a_busy_slot_without_starting_chrome(monkeypatch):
    clock = _Clock()
    slots = _NeverFreeSlots(clock)
    chrome = _FakeChrome(clock)

    result = _inspect_with(monkeypatch, slots, chrome)

    assert result.get("ok") is False, result
    assert result.get("errorCode") == "motion_inspect_busy", result
    assert chrome.started is False, "a queued inspect must not launch Chrome"
    assert chrome.polls == 0
    assert slots.attempts > 1, "the queue wait must be bounded by a deadline, not by one attempt"


def _client(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from opendirector.application.motion.motion_generation import MotionGeneration
    from opendirector.infrastructure.model_configs import ModelConfigs
    from opendirector_api.motion import motion_routes

    app = FastAPI()
    app.include_router(motion_routes(MotionGeneration(ModelConfigs(tmp_path), object())))
    return TestClient(app)


class _ForbiddenChrome:
    def __init__(self, *args, **kwargs) -> None:
        raise AssertionError("a queued inspect must not launch Chrome")


def test_busy_slot_reaches_the_http_response(monkeypatch, tmp_path):
    monkeypatch.setattr(mwr, "_INSPECT_QUEUE_WAIT_SECONDS", 0.3)
    monkeypatch.setattr(mwr, "_CHROME_CONCURRENCY_SEMAPHORE", threading.BoundedSemaphore(0))
    monkeypatch.setattr(mwr, "find_chrome_binary", lambda: "/fake/chrome")
    monkeypatch.setattr(mwr, "_ChromePipeSession", _ForbiddenChrome)
    client = _client(tmp_path)
    body = {"web": _WEB, "width": 640, "height": 360, "fps": 30, "duration": 1.0}

    english = client.post("/api/creation/motion/inspect-frames", json=body,
                          headers={"Accept-Language": "en-US"})
    chinese = client.post("/api/creation/motion/inspect-frames", json=body,
                          headers={"Accept-Language": "zh-CN"})

    for response in (english, chinese):
        assert response.status_code == 200, response.text
        assert response.json()["ok"] is False, response.json()
        assert response.json()["errorCode"] == "motion_inspect_busy", response.json()
    assert "browser" in english.json()["error"], english.json()
    assert "浏览器" in chinese.json()["error"], chinese.json()
