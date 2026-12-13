import asyncio
import json

import httpx

from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from opendirector_local.view_preferences import ProjectViewPreferences


def test_device_views_round_trip_without_project_writes_and_preserve_unknown_versions():
    runtime=create_runtime();app=create_app(runtime)
    first=runtime.projects.create('A');second=runtime.projects.create('B')
    before=runtime.projects.read(first['id'])
    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',
            headers={'Authorization':'Bearer '+app.state.host.auth.token}) as client:
            path='/api/v1/projects/'+first['id']+'/view'
            assert (await client.get(path)).json()['viewport'] is None
            value={'contractVersion':1,'viewport':{'x':125,'y':-90,'zoom':1.25}}
            assert (await client.post(path,json=value)).json()['viewport']==value['viewport']
            assert (await client.get('/api/v1/projects/'+second['id']+'/view')).json()['viewport'] is None
            # A distant set of current consumers can need a fitted view below
            # the manual zoom floor. Device persistence must keep that fit.
            value={'contractVersion':1,'viewport':{'x':120,'y':90,'zoom':.005}}
            assert (await client.post(path,json=value)).json()['viewport']==value['viewport']
            assert (await client.get(path)).json()['viewport']==value['viewport']
            invalid=dict(value,viewport={'x':0,'y':0,'zoom':5})
            assert (await client.post(path,json=invalid)).status_code==400
            invalid=dict(value,viewport={'x':0,'y':0,'zoom':0})
            assert (await client.post(path,json=invalid)).status_code==400
            assert runtime.projects.read(first['id'])==before
            reloaded=ProjectViewPreferences(runtime)
            assert reloaded.read(first['id'])['viewport']==value['viewport']
            file=reloaded.directory/(first['id']+'.json')
            future=json.loads(file.read_text());future['version']=999;file.write_text(json.dumps(future))
            original=file.read_bytes()
            assert (await client.get(path)).status_code==400
            assert (await client.post(path,json=value)).status_code==400
            assert file.read_bytes()==original and runtime.projects.read(first['id'])==before
    try:asyncio.run(check())
    finally:runtime.projects.close_all()
