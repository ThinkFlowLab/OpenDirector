"""An interrupted 32-tool run must not silently acquire the new tool catalog."""
import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.tools import DEFINITIONS,ToolRegistry
from tests.integration.test_harmony_agent_5c import product_host
from tests.integration.test_text_generation_transport import configure
from tests.integration.test_task_closure import eventually
from packages.backend.tests.test_agent_loop import request


def test_old_interrupted_run_retains_tool_identity_and_resume_never_resubmits(tmp_path):
    calls=[]
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                yield ('data: '+json.dumps({'choices':[{'delta':{'content':'讨论中。'}}]})+'\n\n').encode()
                await asyncio.sleep(.1)
    def respond(body):
        calls.append(body)
        return httpx.Response(200,headers={'content-type':'text/event-stream'},stream=Stream())
    with product_host(tmp_path,respond) as (r,c,_):
        old=[d[0] for d in DEFINITIONS if d[0] not in {'audio_voices','web_search','web_read','asset_import_url'}][:32]
        r.agent_tools.registry=ToolRegistry(r.nodes.catalog,tool_names=old,node_create_kinds={'text','image','video','audio'})
        pid=c.enter_workspace()['workspace']['projectId'];configure(c)
        h=dict(r=r,pid=pid,session=r.assistant.create_session(pid))
        run=r.agent_engine.submit(request(h,'仅讨论，保留原工具身份。'))['run']
        eventually(lambda:len(calls),lambda n:n==1)
        assert len(calls[0]['tools'])==32
        binding=r.agent_tools.registry.binding();state=c.snapshot(pid)
    count=len(calls)
    with product_host(tmp_path,respond) as (r,c,_):
        assert len(calls)==count
        q=dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=run['runId']))
        retained=r.assistant.query(q)['run']
        assert retained['status']=='interrupted' and retained['toolCatalog']==binding
        with pytest.raises(ContractError) as error:
            r.agent_engine.resume(dict(contractVersion=1,projectId=pid,runId=run['runId'],requestId=str(uuid4())))
        assert error.value.code=='AGENT_TOOL_CATALOG_CHANGED'
        assert len(calls)==count and c.snapshot(pid)==state
        assert r.assistant.query(q)['run']['toolCatalog']==binding
