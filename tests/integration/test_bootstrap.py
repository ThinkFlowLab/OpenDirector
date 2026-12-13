import ast
import asyncio
import json
from pathlib import Path
import subprocess
import sys

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from opendirector_cli.client import LocalClient

ROOT = Path(__file__).resolve().parents[2]


def test_local_health_discovery_and_guarded_submission():
    runtime = create_runtime()
    app=create_app(runtime)
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1",
            headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            assert (await client.get("/api/v1/health")).json()["platform"] == sys.platform
            catalog = (await client.get("/api/v1/capabilities")).json()
            assert catalog == runtime.capabilities.describe()
            example = json.loads((ROOT / "packages/contracts/examples/commands.example.json").read_text())["valid"][0]["value"]
            # Generation is delivered since M4; exercise a still-unavailable
            # declared command when checking the capability admission gate.
            example['command']='document.save'
            example['payload']={'documentId':example['operationId'],'data':{}}
            refused = await client.post("/api/v1/commands", json=example)
            assert refused.status_code == 501 and refused.json()["code"] == "CAPABILITY_UNAVAILABLE"
            malformed = await client.post("/api/v1/commands", content='{"command":"node.move","command":"nodes.delete"}', headers={'Content-Type':'application/json'})
            assert malformed.status_code == 400 and malformed.json()["code"] == "DUPLICATE_JSON_KEY"
            assert (await client.get("/api/v1/health", headers={"Host": "invalid.example"})).status_code == 400
    asyncio.run(check())


@pytest.mark.parametrize("platform", ["freebsd", "unknown"])
def test_platforms_without_implementations_fail_explicitly(platform):
    with pytest.raises(ContractError, match="UNSUPPORTED_PLATFORM"):
        create_runtime(platform)


@pytest.mark.parametrize('platform', [p for p in ['linux', 'win32', 'darwin'] if p != sys.platform])
def test_native_platform_services_cannot_be_simulated_by_changing_a_flag(platform):
    with pytest.raises(ContractError, match='PLATFORM_RUNTIME_MISMATCH'):
        create_runtime(platform)


@pytest.mark.parametrize("url", ["https://127.0.0.1", "http://example.com", "http://user@localhost:8765", "http://localhost:8765/other"])
def test_cli_cannot_select_a_remote_or_ambiguous_project_host(url):
    with pytest.raises(ContractError, match="INVALID_LOCAL_URL"):
        LocalClient(url)


def test_python_entry_points_start_without_project_storage():
    for module, arguments in [("opendirector_local", ["--check"]), ("opendirector_cli", ["doctor"]),
                              ("opendirector_contracts", ["check"])]:
        result = subprocess.run([sys.executable, "-m", module, *arguments], capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stderr
        assert isinstance(json.loads(result.stdout), dict)


def test_python_module_boundaries():
    for directory, forbidden in [(ROOT / "packages/backend/src", {"fastapi", "uvicorn", "opendirector_local", "opendirector_cli"}),
                                 (ROOT / "packages/connection/src", {"opendirector_backend", "opendirector_local", "opendirector_cli"}),
                                 (ROOT / "apps/cli/src", {"opendirector_backend", "opendirector_local"})]:
        for path in directory.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                imports = [alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
                assert not any(name.split(".")[0] in forbidden for name in imports), path
    for path in (ROOT / "apps/web/src").rglob("*.ts*"):
        assert "opendirector_backend" not in path.read_text()
