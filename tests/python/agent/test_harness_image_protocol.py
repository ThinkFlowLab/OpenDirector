import asyncio
from base64 import b64encode
from binascii import crc32
from io import BytesIO
import json
from pathlib import Path
import sys

from PIL import Image
import pytest

from opendirector.agent import harness_generation as harness
from opendirector.domain.generation import GenerationError
from opendirector.domain.projects import ProjectError


pytestmark = pytest.mark.cpu
CONFIG = {'url': 'harness://codex', 'kind': 'image', 'harnessModelId': 'fixture-model',
          'inputModalities': ['text', 'image']}
APP_SERVER = """
import json
from pathlib import Path
import sys
import time

scenario, result_path, trace, command = sys.argv[1:]
assert command == 'app-server'

def read():
    return json.loads(sys.stdin.readline())

def send(**message):
    print(json.dumps(message), flush=True)

initialize = read()
assert initialize['method'] == 'initialize'
assert initialize['params']['capabilities'] == {'experimentalApi': True}
send(id=initialize['id'], result={})
assert read() == {'method': 'initialized'}
start = read()
assert start['method'] == 'thread/start'
assert start['params']['model'] == 'fixture-model'
assert Path(start['params']['cwd']).resolve() == Path.cwd()
assert start['params']['ephemeral'] is True
assert start['params']['sandbox'] == 'read-only'
assert start['params']['approvalPolicy'] == 'never'
send(id=start['id'], result={'thread': {'id': 'fixture-thread'}})
turn = read()
assert turn['method'] == 'turn/start'
assert turn['params']['threadId'] == 'fixture-thread'
text, image = turn['params']['input']
assert text == {'type': 'text', 'text': 'Rain on the final tram', 'text_elements': []}
assert image['type'] == 'localImage'
reference = Path(image['path'])
assert reference.resolve().parent == Path.cwd()
assert reference.read_bytes().startswith(b'\\x89PNG')
send(id=turn['id'], result={'turn': {'id': 'fixture-turn'}})
send(id=91, method='item/commandExecution/requestApproval', params={'threadId': 'fixture-thread'})
approval = read()
assert approval['id'] == 91 and approval['error']['code'] == -32601
Path(trace).write_text(str(reference))
if scenario == 'timeout':
    time.sleep(30)
    sys.exit()

item = {'type': 'imageGeneration', 'status': 'completed', **json.loads(Path(result_path).read_bytes())}
if scenario == 'invalid-event':
    print('[]', flush=True)
if scenario == 'invalid-item':
    item = None
send(method='item/completed', params={'threadId': 'another-thread', 'item': {
    'type': 'imageGeneration', 'status': 'completed', 'result': '%%%'}})
send(method='item/completed', params={'threadId': 'fixture-thread', 'item': item})
send(method='turn/completed', params={'threadId': 'fixture-thread', 'turn': {'status': 'completed'}})
"""


def image_bytes(format_='PNG', size=(4, 3)):
    output = BytesIO()
    Image.new('RGB', size, '#a64831').save(output, format_)
    return output.getvalue()


@pytest.mark.parametrize(('result_source', 'failure'), [
    ('base64', None),
    ('saved-jpeg', None),
    ('malformed', 'harness_generation_failed'),
    ('invalid-event', 'harness_generation_failed'),
    ('invalid-item', 'harness_generation_failed'),
    ('non-image', 'harness_generation_failed'),
    ('broken-pixels', 'harness_generation_failed'),
    ('oversize', 'harness_image_missing'),
    ('timeout', 'harness_timeout'),
])
def test_codex_image_app_server_exchange(tmp_path, monkeypatch, result_source, failure):
    root = tmp_path.resolve() / 'generated_images'
    root.mkdir()
    png = image_bytes()
    result = {'result': b64encode(png).decode()}
    if result_source == 'saved-jpeg':
        path = root / 'result.jpg'
        path.write_bytes(image_bytes('JPEG'))
        result = {'savedPath': str(path)}
    elif result_source == 'malformed':
        result = {'result': '%%%'}
    elif result_source == 'non-image':
        result = {'result': b64encode(b'plain text').decode()}
    elif result_source == 'broken-pixels':
        start = png.index(b'IDAT')
        end = start + 4 + int.from_bytes(png[start - 4:start], 'big')
        chunk = b'IDAT' + bytes(end - start - 4)
        damaged = png[:start] + chunk + crc32(chunk).to_bytes(4, 'big') + png[end + 4:]
        with Image.open(BytesIO(damaged)) as image:
            image.verify()
        result = {'result': b64encode(damaged).decode()}
    elif result_source == 'oversize':
        monkeypatch.setattr(harness, 'IMAGE_LIMIT', 2048)
        result = {'result': b64encode(b'x' * 2049).decode()}
    elif result_source == 'timeout':
        monkeypatch.setattr(harness, 'HARNESS_TURN_TIMEOUT_SECONDS', 2)
    payload, script, trace = (tmp_path / name for name in ('result.json', 'app_server.py', 'approvals.txt'))
    payload.write_text(json.dumps(result), encoding='utf-8')
    script.write_text(APP_SERVER, encoding='utf-8')
    monkeypatch.setattr(harness.native, 'codex_environment', lambda: {'CODEX_HOME': str(tmp_path)})
    monkeypatch.setattr(harness.prompt_rewrite, 'cli_args', lambda _runtime: [
        sys.executable, str(script), result_source, str(payload), str(trace),
    ])
    parts = [{'type': 'text', 'text': 'Rain on the final tram'}, {
        'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{b64encode(png).decode()}'},
    }]
    if failure:
        with pytest.raises(GenerationError) as issue:
            asyncio.run(harness.generate(CONFIG, parts))
        assert issue.value.details.providerCode == failure
    else:
        artifact = asyncio.run(harness.generate(CONFIG, parts))
        assert artifact.suffix == 'png'
        with Image.open(BytesIO(artifact.data)) as image:
            assert image.format == 'PNG' and image.size == (4, 3)
        if result_source == 'base64':
            assert artifact.data == png
    assert trace.is_file()
    assert not Path(trace.read_text()).exists()


def test_image_result_rejects_unusable_items_and_large_dimensions(tmp_path):
    encoded = b64encode(image_bytes(size=(4001, 4000))).decode()
    assert harness._image_bytes({'status': 'succeeded', 'result': encoded}, tmp_path) is None
    assert harness._image_bytes({'status': 'failed', 'result': '%%%'}, tmp_path) is None
    assert harness._image_bytes({'status': 'completed', 'failure': 'failure', 'result': '%%%'}, tmp_path) is None
    assert harness._image_bytes({'status': 'completed'}, tmp_path) is None


def test_saved_image_limits_and_root(tmp_path, monkeypatch):
    workspace = tmp_path.resolve()
    root = workspace / 'generated_images'
    root.mkdir()
    outside = workspace / 'outside.png'
    outside.write_bytes(image_bytes())
    for path, error in ((outside, ValueError), (root / '..' / outside.name, ProjectError)):
        with pytest.raises(error):
            harness._image_bytes({'status': 'completed', 'savedPath': str(path)}, root)
    large = root / 'large.png'
    large.write_bytes(image_bytes())
    monkeypatch.setattr(harness, 'IMAGE_LIMIT', large.stat().st_size - 1)
    assert harness._image_bytes({'status': 'completed', 'savedPath': str(large)}, root) is None
