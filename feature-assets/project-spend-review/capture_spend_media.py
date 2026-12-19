import hashlib
import json
import os
from email.parser import BytesParser
from email.policy import default
from pathlib import Path

import httpx
import pytest

from opendirector.application.media_tools.creation_tool_assets import CreationToolAssets


@pytest.fixture(autouse=True)
def capture_http(request, monkeypatch):
    calls = request.node.spend_http = []
    original = httpx.MockTransport.handle_async_request
    async def handle(transport, value):
        raw = await value.aread()
        entry = dict(method=value.method, path=value.url.path)
        content_type = value.headers.get('content-type', '')
        if 'application/json' in content_type:
            entry['body'] = json.loads(raw)
        elif 'multipart/' in content_type:
            body = BytesParser(policy=default).parsebytes(b'Content-Type: ' + content_type.encode() + b'\r\n\r\n' + raw)
            fields, files = {}, []
            for part in body.iter_parts():
                name, data = part.get_param('name', header='content-disposition'), part.get_payload(decode=True)
                if part.get_filename():
                    files.append(dict(field=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
                else:
                    fields[name] = data.decode()
            entry.update(fields=fields, files=files)
        calls.append(entry)
        return await original(transport, value)
    monkeypatch.setattr(httpx.MockTransport, 'handle_async_request', handle)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != 'call' or not report.passed:
        return
    store, pid, _ = item.funcargs['project']
    snapshot = store.snapshot(pid)
    root = Path(os.environ['SPEND_MEDIA_EVIDENCE']) / item.name
    root.mkdir(parents=True, exist_ok=True)
    assets = CreationToolAssets(store)
    ids = {job.asset.assetId for job in snapshot.jobs if job.asset is not None}
    ids.update(asset.id for asset in snapshot.assets if asset.provenance.toolTaskId)
    outputs = []
    for number, asset in enumerate(asset for asset in snapshot.assets if asset.id in ids):
        data = assets.read_bytes(pid, asset.id)
        filename = f'output-{number}' + Path(asset.name).suffix
        (root / filename).write_bytes(data)
        outputs.append(dict(id=str(asset.id), file=filename, bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                            metadata=asset.metadata.model_dump(mode='json')))
    assert outputs
    report = dict(test=item.nodeid, modelResponses='HTTP transport fixtures; no real-provider billing', requests=item.spend_http,
        projectId=str(pid), outputs=outputs,
        calls=[c.model_dump(mode='json', exclude={'line': {'providerUrl', 'sourceUrl'}}) for c in snapshot.spendCalls],
        jobs=[dict(id=str(job.id), status=job.status, inputs=job.inputSnapshot.model_dump(mode='json'), parameters=job.adapterParameters)
              for job in snapshot.jobs],
        tools=[{key: r.toolTask[key] for key in ['id', 'tool', 'parameters', 'sourceAssetIds', 'imageExecution', 'videoExecution']
                if key in r.toolTask} for r in snapshot.spendRequests if r.toolTask],
        decisions=[dict(id=str(r.id), status=r.status, quote=r.quote.model_dump(mode='json')) for r in snapshot.spendRequests])
    (root / 'receipt.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
