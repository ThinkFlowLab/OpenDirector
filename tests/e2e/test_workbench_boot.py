"""Linux + sandboxed Chrome: built UI and CLI use the same real host."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import sync_playwright
from opendirector_connection.discovery import discover,request_json
ROOT = Path(__file__).resolve().parents[2]


def test_built_web_and_cli_share_local_capability_catalog():
    output = ROOT / ".local/m1-01"
    output.mkdir(parents=True, exist_ok=True)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()
    url = f"http://127.0.0.1:{port}"
    binary_directory = Path(sys.executable).parent
    log = (output / "host.log").open("w")
    process = subprocess.Popen([str(binary_directory / "opendirector-local"), "--port", str(port),
        "--web-dir", str(ROOT / "apps/web/dist")], cwd=ROOT, stdout=log, stderr=log)
    errors = []
    try:
        deadline = time.monotonic() + 10
        while True:
            assert process.poll() is None, (output / "host.log").read_text()
            try:
                with urlopen(url + "/api/v1/health", timeout=.5) as response:
                    assert json.load(response)["status"] == "ready"
                break
            except (URLError, TimeoutError):
                assert time.monotonic() < deadline
                time.sleep(.05)
        cli = subprocess.run([str(binary_directory / "opendirector"), "--url", url, "capabilities"], capture_output=True, text=True, timeout=15)
        assert cli.returncode == 0, cli.stderr
        catalog = json.loads(cli.stdout)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chromium", chromium_sandbox=True)
            try:
                page = browser.new_page(viewport={"width": 1400, "height": 900})
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(request_json(discover(),'/api/v1/host/bootstrap',{'contractVersion':1})['url'])
                page.get_by_role("status").filter(has_text="本机已连接").wait_for()
                page.get_by_role('button', name='画布菜单').click()
                assert page.get_by_test_id("create-project").is_enabled()
                assert page.get_by_role('menuitemradio', name='未命名画布', exact=True).get_attribute('aria-checked') == 'true'
                page.keyboard.press('Escape')
                assert page.get_by_test_id("node-type").count() == len([n for n in catalog["nodeTypes"] if n["availability"]["available"] and (n["definition"].get("initialBinding") or n["definition"].get("createCommand"))])
                assert set(page.locator("[data-kind]").evaluate_all("nodes => nodes.map(n => n.dataset.kind)")) == {
                    n["definition"]["kind"] for n in catalog["nodeTypes"] if n["availability"]["available"] and (n["definition"].get("initialBinding") or n["definition"].get("createCommand"))}
                page.screenshot(path=str(output / "workbench.png"), full_page=True)
                page.route("**/api/v1/health", lambda route: route.fulfill(status=200, content_type="application/json", body='{"unexpected":true}'))
                page.reload()
                page.get_by_role("alert").wait_for()
                assert "响应格式不符合约定" in page.get_by_role("alert").inner_text()
                page.unroute("**/api/v1/health")
                page.get_by_role("button", name="重新连接").click()
                page.get_by_role("status").filter(has_text="本机已连接").wait_for()
                assert not errors
            finally:
                browser.close()
        report = {"status": "passed", "sandbox": True, "nodeKinds": [n["definition"]["kind"] for n in catalog["nodeTypes"] if n["availability"]["available"] and (n["definition"].get("initialBinding") or n["definition"].get("createCommand"))],
                  "defaultCanvasCreated": True, "projectCreationEnabled": True, "invalidResponseRejected": True, "reconnectPassed": True,
                  "cliMatchesBrowser": True, "pageErrors": errors}
        (output / "browser-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()
