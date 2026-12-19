from __future__ import annotations

from pathlib import Path
import threading
import time
from uuid import uuid4

import pytest

from opendirector.application.motion import motion_web_render as mwr
from opendirector.domain.projects import ProjectError

pytestmark = pytest.mark.cpu

_WEB = {
    "version": 1,
    "baseWidth": 1280,
    "baseHeight": 720,
    "html": '<h1 data-clip-id="t1">Hi</h1>',
    "css": "",
    "script": "",
}


class _InterruptingChrome:
    def __init__(self, *args, **kwargs) -> None:
        self.session_id = "fake-session"
        self.cancel_event = None

    def start(self) -> None:
        raise KeyboardInterrupt("simulated hard stop")

    def configure_network_policy(self, **kwargs) -> None:
        return None

    def pump_events(self, timeout) -> None:
        return None

    def send(self, *args, **kwargs):
        return {"result": {"value": True}}

    def close(self) -> None:
        return None


def _start(mgr):
    return mgr.start_job(
        web=_WEB,
        width=1280,
        height=720,
        fps=30,
        duration=1.0,
        media_bindings=[],
        audio_sources=[],
        audio_volume=1.0,
        video_audio_volume=1.0,
        base_url=None,
    )


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_worker_failure_always_reaches_a_terminal_state(monkeypatch):
    monkeypatch.setattr(mwr, "find_chrome_binary", lambda: "/fake/chrome")
    monkeypatch.setattr(mwr, "find_ffmpeg_binary", lambda: "/fake/ffmpeg")
    monkeypatch.setattr(mwr, "_ChromePipeSession", _InterruptingChrome)

    mgr = mwr.MotionWebRenderManager()
    job_id = _start(mgr)["jobId"]

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and mgr.get_status(job_id)["status"] == "running":
        time.sleep(0.02)

    job = mgr._jobs[job_id]
    job["doneEvent"].wait(3.0)
    status = mgr.get_status(job_id)
    assert status["status"] == "failed", status
    assert status["errorCode"], status
    assert not Path(job["tmpDir"]).exists(), "the temp directory outlived the job"


class _ThreadThatCannotStart:
    def __init__(self, *args, **kwargs) -> None:
        self.name = kwargs.get("name")
        self.daemon = kwargs.get("daemon")

    def start(self) -> None:
        raise RuntimeError("can't start new thread")


class _ThreadingWithoutThreads:
    def __init__(self, real) -> None:
        self._real = real

    def Thread(self, *args, **kwargs):  # noqa: N802
        return _ThreadThatCannotStart(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_thread_start_failure_leaves_no_job_behind(monkeypatch):
    monkeypatch.setattr(mwr, "find_chrome_binary", lambda: "/fake/chrome")
    monkeypatch.setattr(mwr, "find_ffmpeg_binary", lambda: "/fake/ffmpeg")
    monkeypatch.setattr(mwr, "threading", _ThreadingWithoutThreads(threading))

    staged: list[Path] = []
    real_mkdtemp = mwr.tempfile.mkdtemp

    def _recording_mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, **kwargs)
        staged.append(Path(path))
        return path

    monkeypatch.setattr(mwr.tempfile, "mkdtemp", _recording_mkdtemp)

    mgr = mwr.MotionWebRenderManager()

    with pytest.raises(ProjectError) as failure:
        _start(mgr)

    assert failure.value.code == "motion_render_failed"
    assert mgr._jobs == {}, "a job whose worker never started stayed behind"
    assert mgr.active_job_count() == 0
    assert mgr._render_pages == {}, "the render page stayed registered"
    assert staged, "the job staged a temp directory"
    assert not staged[0].exists(), "the staged media outlived the failed start"


def _finished_job(mgr, tmp_path, status: str = "done") -> str:
    job_id = uuid4().hex
    output = tmp_path / "done.mp4"
    output.write_bytes(b"\x00\x00\x00\x18ftypmp42")
    with mgr._lock:
        mgr._jobs[job_id] = {
            "jobId": job_id,
            "projectId": None,
            "status": status,
            "frame": 1,
            "totalFrames": 1,
            "percent": 100 if status == "done" else 0,
            "error": None if status == "done" else mwr._MOTION_RENDER_ERROR_MESSAGES["motion_render_failed"],
            "errorCode": None if status == "done" else "motion_render_failed",
            "cancelled": status == "cancelled",
            "cancelEvent": threading.Event(),
            "doneEvent": threading.Event(),
            "chrome": None,
            "ffmpegProc": None,
            "tmpDir": str(tmp_path),
            "outputPath": str(output),
            "updatedAt": time.monotonic(),
        }
    return job_id


@pytest.mark.parametrize("status", ["done", "failed", "cancelled"])
def test_cancel_keeps_a_finished_job_finished(tmp_path, status):
    mgr = mwr.MotionWebRenderManager()
    job_id = _finished_job(mgr, tmp_path, status)

    result = mgr.cancel_job(job_id)

    job = mgr._jobs[job_id]
    assert result["status"] == status, result
    assert job["status"] == status, job["status"]
    assert job["cancelled"] is (status == "cancelled"), "cancelling a finished export rewrote its state"
    assert job["cancelEvent"].is_set() is False
    if status == "done":
        assert mgr.get_video_path(job_id) == Path(job["outputPath"])


def test_cancel_of_an_unknown_job_reports_not_found():
    mgr = mwr.MotionWebRenderManager()

    with pytest.raises(ProjectError) as failure:
        mgr.cancel_job(uuid4().hex)

    assert failure.value.status == 404
    assert failure.value.code == "motion_render_not_found"


def _client(monkeypatch, tmp_path, mgr):
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient
    from opendirector.application.motion.motion_generation import MotionGeneration
    from opendirector.infrastructure.model_configs import ModelConfigs
    from opendirector_api.motion import motion_routes

    async def _project_error(request, error):
        return JSONResponse({"detail": str(error), "code": error.code}, status_code=error.status)

    monkeypatch.setattr("opendirector_api.motion.motion_web_render_manager", mgr)
    app = FastAPI()
    app.add_exception_handler(ProjectError, _project_error)
    app.include_router(motion_routes(MotionGeneration(ModelConfigs(tmp_path), object())))
    return TestClient(app)


def test_cancel_route_answers_404_for_an_unknown_job(monkeypatch, tmp_path):
    mgr = mwr.MotionWebRenderManager()
    client = _client(monkeypatch, tmp_path, mgr)

    response = client.delete(f"/api/creation/motion/render-jobs/{uuid4().hex}")

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "motion_render_not_found"


def test_cancel_route_reports_the_state_it_kept(monkeypatch, tmp_path):
    mgr = mwr.MotionWebRenderManager()
    job_id = _finished_job(mgr, tmp_path)
    client = _client(monkeypatch, tmp_path, mgr)

    response = client.delete(f"/api/creation/motion/render-jobs/{job_id}")

    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True, "status": "done"}
    assert mgr.get_video_path(job_id).is_file(), "the finished export lost its file"
