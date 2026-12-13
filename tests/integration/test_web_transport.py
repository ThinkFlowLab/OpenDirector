"""Authenticated web API/CLI over real durable common service, controlled network."""
import asyncio,json
from dataclasses import replace
from uuid import uuid4
import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_local.transport import create_app
from opendirector_backend.modules.web.service import WebResearch
from opendirector_backend.modules.web.storage import WebStore
from packages.backend.tests.test_web_research import HTTP,Search
from .test_agent_recovery_transport import server,close,cli


def test_fixed_network_status_removed_configuration_and_cli_reuse_original_request(tmp_path):
 r=create_runtime(generation_adapters=());pid=r.projects.create('联网传输')['id'];http=HTTP();provider=Search();r=replace(r,web=WebResearch(WebStore(tmp_path/'web.sqlite3'),r.nodes.catalog,r.projects,http=http,search_provider=provider));app=create_app(r);before=r.projects.read(pid)
 request=dict(contractVersion=1,projectId=pid,scopeId=str(uuid4()),requestId=str(uuid4()),operation='web.search',arguments=dict(query='构图',limit=3))
 async def check():
  async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1') as c:
   assert (await c.get('/api/v1/web/status')).status_code==401
   c.headers['Authorization']='Bearer '+app.state.host.auth.token
   response=await c.get('/api/v1/web/status');status=response.json()['status'];assert status['providerId']=='bing' and status['searchEnabled'] and status['readEnabled'] and response.headers['cache-control']=='no-store'
   assert (await c.post('/api/v1/web/configure',json=dict(searchEnabled=False,apiKey='unused'))).status_code==404
   assert (await c.get('/api/v1/web/settings')).status_code==404
   bad=await c.post('/api/v1/web/request',json={**request,'apiKey':'never-echo'});assert bad.status_code==400 and 'never-echo' not in bad.text
   csrf=app.state.host.auth.bootstrap();await c.post('/api/v1/session/exchange',json=dict(contractVersion=1,code=csrf),headers={'Origin':'http://127.0.0.1'});del c.headers['Authorization']
   assert (await c.post('/api/v1/web/request',json=request,headers={'Origin':'http://127.0.0.1'})).status_code==403
 try:
  asyncio.run(check())
  with server(r):
   path=tmp_path/'request.json';path.write_text(json.dumps(request));out=cli('web','request','--file',str(path));assert out['status']=='succeeded' and len(out['data']['sources'])==3
   assert cli('web','request','--file',str(path))==out and provider.calls==1
   assert cli('web','lookup','--project',pid,'--request-id',request['requestId'])==out
   assert cli('web','status')['status']['providerId']=='bing' and r.projects.read(pid)==before
 finally:close(r)


@pytest.mark.parametrize('name',['settings','configure'])
def test_removed_web_cli_configuration_commands_are_rejected_locally(name):
 from opendirector_cli.parser import build_parser
 parser=build_parser('test');assert parser.parse_args(['web','status']).action=='status'
 with pytest.raises(ContractError,match='CLI_ARGUMENT_ERROR'):parser.parse_args(['web',name])
