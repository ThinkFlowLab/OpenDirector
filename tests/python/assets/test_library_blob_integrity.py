from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from opendirector.infrastructure.library_store import LibraryStore
from opendirector.infrastructure.local_projects import LocalProjects
from opendirector_api.main import create_app

pytestmark = pytest.mark.cpu


def png(color='green', size=(13, 7)):
    buffer = BytesIO()
    Image.new('RGB', size, color).save(buffer, format='PNG')
    return buffer.getvalue()


def damaged(payload: bytes) -> bytes:
    return payload[: len(payload) // 2]


@pytest.fixture
def store(tmp_path):
    return LocalProjects(tmp_path)


@pytest.fixture
def client(store):
    return TestClient(create_app(store), headers={'X-OpenDirector-Request': '1'})


def upload(client, data, name='frame.png'):
    return client.post(f'/api/library/items/upload?name={name}', content=data,
                       headers={'content-type': 'image/png'})


def test_damaged_blob_is_repaired_by_the_next_upload(tmp_path):
    payload = png('green')
    blobs = LibraryStore(tmp_path)
    sha = blobs.put_blob(payload)
    blobs.blob_path(sha).write_bytes(damaged(payload))

    blobs.put_blob(payload)

    assert blobs.blob_path(sha).read_bytes() == payload


def test_damaged_blob_is_not_served_as_library_content(client, tmp_path):
    payload = png('teal')
    item = upload(client, payload).json()
    blob = tmp_path / '.opendirector' / 'library' / 'blobs' / item['blob']
    blob.write_bytes(damaged(payload))

    served = client.get(f"/api/library/items/{item['id']}/content")

    assert served.status_code == 409, served.status_code
    assert served.content != damaged(payload)
    assert served.json()['code'] == 'library_blob_corrupt'

    english = client.get(f"/api/library/items/{item['id']}/content",
                         headers={'Accept-Language': 'en-US'})
    assert english.status_code == 409, english.text
    assert 'content hash' in english.json()['detail'], english.json()


def test_healthy_blob_still_serves_its_bytes(client):
    payload = png('olive')
    item = upload(client, payload).json()

    served = client.get(f"/api/library/items/{item['id']}/content")

    assert served.status_code == 200, served.text
    assert served.content == payload


def test_reupload_after_damage_serves_the_original_bytes(client, tmp_path):
    payload = png('orange')
    first = upload(client, payload, 'first.png').json()
    blob = tmp_path / '.opendirector' / 'library' / 'blobs' / first['blob']
    blob.write_bytes(damaged(payload))

    second = upload(client, payload, 'second.png').json()

    served = client.get(f"/api/library/items/{second['id']}/content")
    assert served.status_code == 200, served.status_code
    assert served.content == payload
    original = client.get(f"/api/library/items/{first['id']}/content")
    assert original.status_code == 200, original.text
    assert original.content == payload
    stored = [path.name for path in (tmp_path / '.opendirector' / 'library' / 'blobs').iterdir()]
    assert stored == [first['blob']], stored


def test_damaged_blob_is_rejected_for_a_byte_range_request(client, tmp_path):
    payload = png('purple')
    item = upload(client, payload).json()
    blob = tmp_path / '.opendirector' / 'library' / 'blobs' / item['blob']
    blob.write_bytes(damaged(payload))

    served = client.get(f"/api/library/items/{item['id']}/content",
                        headers={'Range': 'bytes=0-32'})

    assert served.status_code == 409, served.status_code
    assert served.content != damaged(payload)[:33]
    assert served.json()['code'] == 'library_blob_corrupt'
