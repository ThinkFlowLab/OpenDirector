"""Public deletion contract, stale clients and HTTP content/cache revocation."""
from uuid import uuid4

from .test_asset_transport import environment, run, uploaded


async def preview(client, pid, ids):
    response = await client.post('/api/v1/query', json={
        'contractVersion': 1, 'projectId': pid, 'query': 'assets.delete_preview',
        'payload': {'assetIds': ids}})
    assert response.status_code == 200, response.text
    return response.json()['impact']


def deletion(pid, impact):
    return {'contractVersion': 1, 'projectId': pid, 'operationId': str(uuid4()),
            'command': 'assets.delete', 'expectedVersions': impact['expectedVersions'],
            'payload': {'assetIds': impact['assetIds'], 'impactFingerprint': impact['impactFingerprint']}}


def test_content_gone_overrides_range_etag_and_download_after_durable_deletion(environment):
    async def check(client, runtime, project, nodes):
        pid = project['id']
        path, registered = await uploaded(client, project, nodes['text'])
        aid = registered['changes'][0]['id']
        etag = (await client.get(path)).headers['etag']
        request = deletion(pid, await preview(client, pid, [aid]))
        before = runtime.projects.read(pid)
        denied = await client.post('/api/v1/commands', json=request, headers={'Origin':'http://evil.invalid'})
        assert denied.status_code == 403 and runtime.projects.read(pid) == before
        response = await client.post('/api/v1/commands', json=request)
        assert response.status_code == 200 and response.json()['outcome'] == 'applied', response.text
        receipt = response.json()
        assert (await client.post('/api/v1/commands', json=request)).json() == receipt
        for method, suffix, headers in [
            ('GET', '', {}), ('HEAD', '', {}), ('GET', '', {'Range':'bytes=1-2'}),
            ('GET', '', {'If-None-Match':etag}), ('GET', '?download=true', {})]:
            result = await client.request(method, path+suffix, headers=headers)
            assert result.status_code == 410, result.text
            if method != 'HEAD':
                assert result.json()['code'] == 'ASSET_DELETED'
        assert (await preview(client, pid, [aid]))['items'][0]['deletion']
        assert not (runtime.assets.layout(pid)['assets']/aid).exists()
        runtime.projects.close(pid)
        assert runtime.projects.read(pid)['assetDeletions'][0]['assetId'] == aid
        recovery = await client.post(f'/api/v1/projects/{pid}/assets/recovery', json={'contractVersion':1,'resume':True})
        assert not any(item['status']=='issue' for item in recovery.json()['items'])
    run(environment, check)


def test_public_preview_detects_new_consumer_and_rejects_entire_batch(environment):
    async def check(client, runtime, project, nodes):
        pid = project['id']
        _, first = await uploaded(client, project, nodes['text'])
        _, second = await uploaded(client, project, nodes['text'], b'second')
        ids = [first['changes'][0]['id'], second['changes'][0]['id']]
        request = deletion(pid, await preview(client, pid, ids))
        asset=next(a for a in runtime.projects.read(pid)['assets'] if a['id']==ids[0])
        added = await client.post('/api/v1/commands', json={
            'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'expectedVersions':[],
            'command':'nodes.add_assets','payload':{'items':[{
                'asset':{'assetId':ids[0],'kind':asset['kind'],'fingerprint':asset['fingerprint']},'position':{'x':100,'y':100}}]}})
        assert added.json().get('outcome')=='applied', added.text
        stale = await client.post('/api/v1/commands', json=request)
        assert stale.json()['outcome']=='rejected' and stale.json()['error']['code']=='IMPACT_CHANGED', stale.text
        assert not runtime.projects.read(pid)['assetDeletions']
        assert all((runtime.assets.layout(pid)['assets']/aid).exists() for aid in ids)
        refreshed = deletion(pid, await preview(client, pid, ids))
        assert (await client.post('/api/v1/commands', json=refreshed)).json()['outcome']=='applied'
        assert len(runtime.projects.read(pid)['assetDeletions'])==2
    run(environment, check)
