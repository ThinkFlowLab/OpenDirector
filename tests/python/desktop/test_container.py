"""Docker deployment contracts, container preflight and host/listener boundaries."""
import errno
import io
import json
import os
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
import yaml

from opendirector import cli, installation
from opendirector import launcher as launcher_module
from opendirector.infrastructure import local_projects
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.main import create_app


pytestmark = pytest.mark.cpu
ROOT = Path(__file__).resolve().parents[3]


def bound_port():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    return listener, listener.getsockname()[1]


def test_serve_and_dev_default_to_loopback_and_forward_explicit_host(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher_module, "start", lambda *args, **kwargs: calls.append((args, kwargs)) or 0)
    from typer.testing import CliRunner

    runner = CliRunner()
    served = runner.invoke(cli.app, ["serve", "--port", "8123"])
    assert served.exit_code == 0, served.output
    assert calls[-1][1]["host"] == "127.0.0.1"
    developed = runner.invoke(cli.app, ["dev", "--port", "8124", "--host", "0.0.0.0"])
    assert developed.exit_code == 0, developed.output
    assert calls[-1][1]["host"] == "0.0.0.0"


@pytest.mark.parametrize("host", ["127.0.0.1", "0.0.0.0"])
def test_launcher_forwards_host_and_keeps_loopback_url_discovery_and_probe(tmp_path, monkeypatch, host):
    (tmp_path / "index.html").touch()
    process = Mock()
    process.poll.return_value = None
    healthy = MagicMock()
    healthy.__enter__.return_value = SimpleNamespace(status=200)
    opener = SimpleNamespace(open=Mock(return_value=healthy))
    spawned = []
    output = io.BytesIO()
    with io.TextIOWrapper(output, encoding="utf-8") as stdout:
        monkeypatch.setattr(sys, "stdout", stdout)
        monkeypatch.setattr(launcher_module, "web_root", lambda: tmp_path)
        monkeypatch.setattr(launcher_module, "data_root", lambda: tmp_path)
        monkeypatch.setattr(launcher_module, "require_free_port", lambda *_: None)
        monkeypatch.setattr(launcher_module.subprocess, "Popen",
                            lambda command, **kwargs: spawned.append((command, kwargs)) or process)
        monkeypatch.setattr(launcher_module.urllib.request, "build_opener", lambda *_: opener)
        monkeypatch.setattr(launcher_module.time, "sleep", Mock(side_effect=KeyboardInterrupt))

        assert launcher_module.start("serve", 8123, host=host) == 0
        printed = output.getvalue().decode("utf-8")

    command, kwargs = spawned[0]
    assert command[command.index("--host") + 1] == host
    assert kwargs["env"]["OPENDIRECTOR_API_URL"] == "http://127.0.0.1:8123"
    request = opener.open.call_args.args[0]
    assert request.full_url == "http://127.0.0.1:8123/api/health"
    assert request.get_header("X-opendirector-request") == "1"
    assert "OpenDirector: http://127.0.0.1:8123" in printed


@pytest.mark.parametrize("arguments,expected", [
    ([], "127.0.0.1"),
    (["--host", "0.0.0.0"], "0.0.0.0"),
])
def test_api_server_uses_explicit_host_and_keeps_graceful_shutdown(monkeypatch, tmp_path, arguments, expected):
    from opendirector_api import server as server_module

    monkeypatch.setenv("OPENDIRECTOR_ROOT", str(tmp_path))
    captured = {}

    class Config:
        def __init__(self, app, **kwargs):
            captured.update(kwargs)

    class Server:
        def __init__(self, config):
            self.config = config

        def run(self):
            return None

    monkeypatch.setattr(server_module.uvicorn, "Config", Config)
    monkeypatch.setattr(server_module.uvicorn, "Server", Server)
    monkeypatch.setattr(sys, "argv", ["server", "--port", "8123", *arguments])
    server_module.main()
    assert captured["host"] == expected
    assert captured["port"] == 8123
    assert captured["timeout_graceful_shutdown"] == 10


def test_api_keeps_host_origin_and_request_header_checks(tmp_path):
    with TestClient(create_app(LocalProjects(tmp_path)), headers={"X-OpenDirector-Request": "1"}) as client:
        assert client.get("/api/health", headers={"Host": "127.0.0.1:8000"}).status_code == 200
        assert client.get("/api/health", headers={"Host": "localhost:8000"}).status_code == 200
        assert client.get("/api/health", headers={"Host": "192.168.1.10:8000"}).status_code == 403
        assert client.get("/api/health", headers={"Origin": "http://127.0.0.1:8000"}).status_code == 200
        assert client.get("/api/health", headers={"Origin": "http://192.168.1.10:8000"}).status_code == 403
        assert client.get("/api/health", headers={"X-OpenDirector-Request": ""}).status_code == 403


def test_container_data_root_requires_existing_real_mountpoint_and_cleans_probe(tmp_path, monkeypatch):
    missing = tmp_path / "missing"
    with pytest.raises(installation.DataRootError) as error:
        installation.prepare_data_root(missing, container=True)
    assert "not mounted" in str(error.value) and "未挂载" in str(error.value)

    not_directory = tmp_path / "file"
    not_directory.write_text("data", encoding="utf-8")
    with pytest.raises(installation.DataRootError) as error:
        installation.prepare_data_root(not_directory, container=True)
    assert "not a directory" in str(error.value) and "不是目录" in str(error.value)

    directory = tmp_path / "data"
    directory.mkdir()
    monkeypatch.setattr(installation.os.path, "ismount", lambda path: False)
    with pytest.raises(installation.DataRootError) as error:
        installation.prepare_data_root(directory, container=True)
    assert "not a mounted data volume" in str(error.value) and "不是已挂载的数据卷" in str(error.value)

    monkeypatch.setattr(installation.os.path, "ismount", lambda path: True)
    monkeypatch.setenv("OPENDIRECTOR_ROOT", str(directory))
    assert installation.prepare_data_root(directory, container=True) == directory
    assert list(directory.iterdir()) == []


def test_container_data_root_rejects_symlink(tmp_path, monkeypatch):
    target = tmp_path / "real"
    target.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("the platform does not create symbolic links for this user")
    monkeypatch.setenv("OPENDIRECTOR_ROOT", str(link))
    monkeypatch.setattr(installation.os.path, "ismount", lambda path: True)
    with pytest.raises(installation.DataRootError) as error:
        installation.prepare_data_root(link, container=True)
    assert "symbolic link" in str(error.value) and "符号链接" in str(error.value)


@pytest.mark.parametrize("code,expected", [
    (errno.EACCES, ("not writable", "不可写")),
    (errno.EPERM, ("not writable", "不可写")),
    (errno.EROFS, ("read-only", "只读")),
    (errno.ENOSPC, ("full", "空间已满")),
])
def test_container_data_root_reports_unwritable_causes(tmp_path, monkeypatch, code, expected):
    directory = tmp_path / "data"
    directory.mkdir()
    monkeypatch.setattr(installation.os.path, "ismount", lambda path: True)

    def denying_open(*args, **kwargs):
        raise OSError(code, "injected failure")

    monkeypatch.setattr(installation.os, "open", denying_open)
    with pytest.raises(installation.DataRootError) as error:
        installation.prepare_data_root(directory, container=True)
    message = str(error.value).lower()
    assert all(part in message for part in expected)
    assert list(directory.iterdir()) == []


def test_ordinary_data_root_still_auto_creates(tmp_path):
    root = tmp_path / "new" / "nested" / "data"
    assert installation.prepare_data_root(root) == root
    assert root.is_dir()
    assert list(root.iterdir()) == []

    blocked = tmp_path / "file"
    blocked.write_text("not a directory", encoding="utf-8")
    with pytest.raises(installation.DataRootError) as error:
        installation.prepare_data_root(blocked)
    assert "not a directory" in str(error.value) and "不是文件夹" in str(error.value)


def test_launcher_reports_unwritable_or_missing_container_volume_before_spawning(tmp_path, monkeypatch):
    (tmp_path / "index.html").touch()
    monkeypatch.setattr(launcher_module, "web_root", lambda: tmp_path)
    monkeypatch.setattr(launcher_module, "data_root", lambda: tmp_path / "data")
    monkeypatch.setenv("OPENDIRECTOR_CONTAINER", "1")
    monkeypatch.setattr(installation.os.path, "ismount", lambda path: True)

    def forbidden(*args, **kwargs):
        raise AssertionError("launcher must not spawn the API before preflight succeeds")

    monkeypatch.setattr(launcher_module.subprocess, "Popen", forbidden)
    original_open = installation.os.open
    monkeypatch.setattr(installation.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError(errno.EACCES, "denied")))
    (tmp_path / "data").mkdir()
    stderr = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stderr)
    assert launcher_module.start() == 1
    assert "不可写" in stderr.getvalue() and "not writable" in stderr.getvalue()
    monkeypatch.setattr(installation.os, "open", original_open)


def test_launcher_reports_port_conflict_before_spawning(tmp_path, monkeypatch):
    (tmp_path / "index.html").touch()
    listener, port = bound_port()
    try:
        monkeypatch.setattr(launcher_module, "web_root", lambda: tmp_path)
        monkeypatch.setattr(launcher_module, "data_root", lambda: tmp_path)
        monkeypatch.setattr(launcher_module.subprocess, "Popen",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not spawn")))
        stderr = io.StringIO()
        monkeypatch.setattr(sys, "stderr", stderr)
        assert launcher_module.start("serve", port=port) == 1
        message = stderr.getvalue()
        assert f"端口 {port} 已被占用" in message
        assert f"Port {port} is already in use" in message
        assert "--port" in message
    finally:
        listener.close()


def test_disk_full_settings_save_fails_explicitly_and_recovers(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    headers = {"X-OpenDirector-Request": "1"}
    with TestClient(create_app(local), headers=headers) as client:
        assert client.patch("/api/settings", json={"removeWatermark": False}).status_code == 200
        original_fsync = local_projects.os.fsync
        monkeypatch.setattr(local_projects.os, "fsync",
                            lambda fd: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
        failed = client.patch("/api/settings", json={"removeWatermark": True})
        assert failed.status_code == 503
        assert failed.json()["code"] == "storage_disk_full"
        assert "空间不足" in failed.json()["detail"]
        assert client.get("/api/settings").json()["removeWatermark"] is False
        assert not list(local.state_dir.glob(".opendirector-*.tmp"))
        monkeypatch.setattr(local_projects.os, "fsync", original_fsync)
        recovered = client.patch("/api/settings", json={"removeWatermark": True})
        assert recovered.status_code == 200
        assert client.get("/api/settings").json()["removeWatermark"] is True


def test_disk_full_project_save_fails_explicitly_and_recovers_on_retry(tmp_path, monkeypatch):
    local = LocalProjects(tmp_path)
    headers = {"X-OpenDirector-Request": "1"}
    project_id, command_id = str(uuid4()), str(uuid4())
    command = {"type": "project.create", "commandId": command_id, "projectId": project_id,
               "payload": {"name": "Disk full recovery"}}
    with TestClient(create_app(local), headers=headers) as client:
        original_replace = local_projects.os.replace
        monkeypatch.setattr(local_projects.os, "replace",
                            lambda *args: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device")))
        failed = client.post(f"/api/creation/projects/{project_id}/commands", json=command)
        assert failed.status_code == 503
        assert failed.json()["code"] == "storage_disk_full"
        assert not any(item["id"] == project_id for item in client.get("/api/creation/projects").json()["projects"])
        assert not list(local.state_dir.rglob(".opendirector-*.tmp"))
        monkeypatch.setattr(local_projects.os, "replace", original_replace)
        recovered = client.post(f"/api/creation/projects/{project_id}/commands", json=command)
        assert recovered.status_code == 200
        assert recovered.json()["status"] == "applied"
        assert client.get(f"/api/creation/projects/{project_id}").json()["project"]["name"] == "Disk full recovery"


def test_docker_image_and_entrypoint_contracts():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "OPENDIRECTOR_RELEASE_WHEEL=1" in dockerfile
    assert "pip wheel" in dockerfile
    assert "AS build" in dockerfile and "AS runtime" in dockerfile
    assert "USER 10001:10001" in dockerfile
    assert "OPENDIRECTOR_ROOT=/data" in dockerfile
    assert "HOME=/tmp" in dockerfile
    assert "ffmpeg" in dockerfile and "ffprobe" in dockerfile
    assert "fonts-noto-cjk" in dockerfile and "fonts-dejavu-core" in dockerfile
    assert "git" in dockerfile
    assert "HEALTHCHECK" in dockerfile and "opendirector-healthcheck" in dockerfile
    assert "ENTRYPOINT" in dockerfile
    assert "VOLUME" not in dockerfile
    runtime = dockerfile.split("AS runtime", 1)[1]
    assert "npm ci" not in runtime
    assert "/wheels/*.whl" in runtime

    healthcheck = (ROOT / "docker/healthcheck.py").read_text(encoding="utf-8")
    assert "/api/health" in healthcheck
    assert "X-OpenDirector-Request" in healthcheck
    entrypoint = (ROOT / "docker/entrypoint.sh").read_text(encoding="utf-8")
    assert "--host 0.0.0.0" in entrypoint
    assert "exec opendirector serve" in entrypoint
    assert "pip" not in entrypoint and "npm" not in entrypoint


def test_compose_template_contracts():
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    service = compose["services"]["opendirector"]
    assert service["build"] == {"context": ".", "dockerfile": "Dockerfile"}
    assert service["image"] == "${OPENDIRECTOR_IMAGE:-opendirector:local}"
    assert service["ports"] == ["127.0.0.1:${OPENDIRECTOR_PORT:-8000}:${OPENDIRECTOR_PORT:-8000}"]
    assert service["read_only"] is True
    assert service["user"] == "10001:10001"
    assert service["restart"] == "unless-stopped"
    assert service["stop_grace_period"] == "30s"
    assert service["environment"]["OPENDIRECTOR_ROOT"] == "/data"
    assert service["environment"]["OPENDIRECTOR_CONTAINER"] == "1"
    assert service["environment"]["HOME"] == "/tmp"
    assert service["volumes"] == ["opendirector-data:/data"]
    assert any(item.startswith("/tmp") for item in service["tmpfs"])
    assert service["healthcheck"]["test"] == ["CMD", "/usr/local/bin/opendirector-healthcheck"]
    assert compose["volumes"]["opendirector-data"]["name"] == "${OPENDIRECTOR_DATA_VOLUME:-opendirector-data}"
    assert not any(str(entry).startswith(("/", ".", "~")) for entry in service["volumes"])


def test_dockerignore_excludes_local_credentials_projects_and_build_outputs():
    entries = {
        line.strip()
        for line in (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert {".git", ".env", ".env.*", ".opendirector", "projects", "node_modules", "dist",
            "packages/core/src/opendirector/_bundled", ".cache", "__pycache__"} <= entries


def test_docker_smoke_script_covers_required_flows():
    script = (ROOT / "scripts/ci/docker_smoke.sh").read_text(encoding="utf-8")
    for required in (
        "docker build",
        "docker compose up -d",
        "id -u",
        "ReadonlyRootfs",
        "docker port",
        "/api/health",
        "X-OpenDirector-Request",
        "docker compose down",
        "--network none",
        "not mounted",
        "read-only",
        "port is already allocated",
        "project show",
    ):
        assert required in script, required
