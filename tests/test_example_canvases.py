"""Example canvases are proxied through the Host from a host-pinned catalog."""
import json
from importlib.resources import files

import httpx
import pytest
from fastapi.testclient import TestClient

from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.main import create_app
from opendirector_api.examples import _host_allowed

pytestmark = pytest.mark.cpu

ZIP = b"PK\x03\x04" + b"0" * 128
MAX_BYTES = 256 * 1024 * 1024
REAL_ASYNC_CLIENT = httpx.AsyncClient


class Body(httpx.AsyncByteStream):
    def __init__(self, data):
        self.data = data

    async def __aiter__(self):
        yield self.data


def catalog():
    return json.loads(files("opendirector_api").joinpath("example-canvases.json").read_text(encoding="utf-8"))


def api(tmp_path):
    return TestClient(create_app(LocalProjects(tmp_path)), headers={"X-OpenDirector-Request": "1"})


def mock_transport(monkeypatch, handler):
    def factory(**kwargs):
        return REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), timeout=kwargs.get("timeout", 20))
    monkeypatch.setattr(httpx, "AsyncClient", factory)


def test_the_catalog_uses_a_trusted_https_source():
    for item in catalog()["items"]:
        url = item["url"]
        assert url.startswith("https://"), url
        assert _host_allowed(httpx.URL(url).host), url


def test_the_catalog_pins_the_inner_canvas_digest():
    for item in catalog()["items"]:
        inner = item["inner"]
        assert item["contentKind"] == "zip-wrapper"
        assert len(inner["sha256"]) == 64 and inner["sha256"].strip("0123456789abcdef") == ""
        assert inner["bytes"] > 0 and inner["archiveVersion"] >= 1


def test_the_quark_cdn_is_accepted_after_the_share_redirect():
    assert _host_allowed("lz.qaiu.top")
    assert _host_allowed("dl-c-sz-u.drive.quark.cn")
    assert _host_allowed("drive.quark.cn")
    assert not _host_allowed("drive.quark.cn.example.com")
    assert not _host_allowed("example.com")


def test_a_download_follows_the_share_to_the_cdn(monkeypatch, tmp_path):
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "lz.qaiu.top":
            return httpx.Response(302, headers={"location": "https://dl-c-sz-u.drive.quark.cn/obj/example.zip?auth_key=1"})
        return httpx.Response(200, stream=Body(ZIP), headers={"content-length": str(len(ZIP))})

    mock_transport(monkeypatch, handler)
    with api(tmp_path) as client:
        response = client.get("/api/example-canvases/image-canvas/download")
    assert response.status_code == 200
    assert response.content == ZIP
    assert response.headers["X-OpenDirector-Archive-Bytes"] == str(len(ZIP))
    assert hosts == ["lz.qaiu.top", "dl-c-sz-u.drive.quark.cn"]


def test_a_redirect_outside_the_catalog_hosts_is_refused(monkeypatch, tmp_path):
    def handler(request):
        if request.url.host == "lz.qaiu.top":
            return httpx.Response(302, headers={"location": "https://example.com/example.zip"})
        raise AssertionError("the refused redirect must not be fetched")

    mock_transport(monkeypatch, handler)
    with api(tmp_path) as client:
        assert client.get("/api/example-canvases/video-canvas/download").status_code == 502


@pytest.mark.parametrize("location", [
    "http://dl-c-sz-u.drive.quark.cn/example.zip",
    "https://user:secret@dl-c-sz-u.drive.quark.cn/example.zip",
    "https://dl-c-sz-u.drive.quark.cn:8443/example.zip",
])
def test_a_redirect_with_an_unsafe_destination_is_refused(monkeypatch, tmp_path, location):
    fetched = []

    def handler(request):
        fetched.append(str(request.url))
        if len(fetched) == 1:
            return httpx.Response(302, headers={"location": location})
        raise AssertionError("the refused redirect must not be fetched")

    mock_transport(monkeypatch, handler)
    with api(tmp_path) as client:
        assert client.get("/api/example-canvases/image-canvas/download").status_code == 502
    assert fetched == ["https://lz.qaiu.top/parser?url=https://pan.quark.cn/s/3e10a6c3591b"]


def test_a_redirect_chain_over_the_limit_is_refused(monkeypatch, tmp_path):
    hops = []

    def handler(request):
        hops.append(request.url)
        return httpx.Response(302, headers={"location": "https://drive.quark.cn/hop.zip"})

    mock_transport(monkeypatch, handler)
    with api(tmp_path) as client:
        assert client.get("/api/example-canvases/image-canvas/download").status_code == 502
    assert len(hops) == 5


def test_an_unreachable_source_returns_502(monkeypatch, tmp_path):
    def handler(request):
        raise httpx.ConnectError("unreachable", request=request)

    mock_transport(monkeypatch, handler)
    with api(tmp_path) as client:
        assert client.get("/api/example-canvases/video-canvas/download").status_code == 502


def test_an_oversized_archive_is_refused(monkeypatch, tmp_path):
    def handler(request):
        if request.url.host == "lz.qaiu.top":
            return httpx.Response(302, headers={"location": "https://drive.quark.cn/example.zip"})
        return httpx.Response(200, content=ZIP, headers={"content-length": str(MAX_BYTES + 1)})

    mock_transport(monkeypatch, handler)
    with api(tmp_path) as client:
        assert client.get("/api/example-canvases/image-canvas/download").status_code == 502


def test_an_unknown_example_is_not_found(tmp_path):
    with api(tmp_path) as client:
        assert client.get("/api/example-canvases/unknown/download").status_code == 404
