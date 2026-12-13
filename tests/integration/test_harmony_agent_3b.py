"""Harmony formal ledger/tool composition and fixed validation, without a live model."""
from copy import deepcopy
from pathlib import Path
import json
from uuid import uuid4
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.tools import ToolRegistry, DEFINITIONS, TOOLS
from opendirector_backend.modules.assistant.rules import fingerprint
from opendirector_local.harmony import create_host_runtime, BASIC_AGENT_TOOLS
from opendirector_local.harmony_agent_validation import FIRST, SECOND
from tests.integration.test_harmony_projects_2b import running, create, enter
from tests.integration.test_harmony_content_2c import node, save_text, import_png, state


def uid():return str(uuid4())


@pytest.fixture
def runtime(tmp_path):
    (tmp_path/'cache').mkdir()
    r=create_host_runtime(tmp_path,tmp_path/'cache',validation_faults=True)
    try:yield r
    finally:r.assistant.interrupt_active();r.projects.close_all();r.processes.shutdown()


def test_profile_is_eight_strict_tools_and_full_catalog_fingerprint_is_unchanged(runtime):
    restricted=runtime.agent_validation.bridge.registry;full=ToolRegistry(runtime.nodes.catalog)
    assert len(full.describe()['tools'])==len(DEFINITIONS)
    descriptors=[dict(name=n,mode=m,description=d,inputSchema=full._inline(TOOLS+k+'Arguments'),outputSchemaRef=TOOLS+'Result') for n,k,m,d in DEFINITIONS]
    assert full.describe()==dict(version=fingerprint({'adapter':'m8-tools-v1','tools':descriptors,'outputs':[full._inline(TOOLS+k+'Data') for _,k,_,_ in DEFINITIONS]}),tools=descriptors)
    assert tuple(restricted.binding()['toolNames'])==BASIC_AGENT_TOOLS
    assert restricted.binding()['version']!=full.binding()['version']
    for name in ['web_search','creation_submit','job_list','timeline_create']:
        with pytest.raises(ContractError,match='AGENT_TOOL_UNAVAILABLE'):restricted.arguments(name,'{}')
    for kind in ['image','video','audio']:
        with pytest.raises(ContractError,match='AGENT_TOOL_UNAVAILABLE'):restricted.arguments('node_create',json.dumps({'kind':kind}))
    assert runtime.agent_tools.generation is None and runtime.agent_tools.tasks is not None
    assert runtime.agent_tools.web is None and runtime.agent_tools.media is None
    with pytest.raises(ContractError,match='AGENT_TOOL_UNAVAILABLE'):ToolRegistry(runtime.nodes.catalog,tool_names=['node_read','node_read'])
    with pytest.raises(ContractError,match='AGENT_TOOL_UNAVAILABLE'):ToolRegistry(runtime.nodes.catalog,tool_names=['shell'])


def test_fixed_suite_formal_versions_receipts_and_repeated_request_no_effects(runtime):
    pid=runtime.projects.create('3B formal validation')['id'];before=runtime.projects.read(pid)
    assert runtime.agent_validation.read(pid)['report'] is None
    assert runtime.projects.read(pid)==before and not runtime.assistant.store.path.exists()
    request=dict(contractVersion=1,projectId=pid,requestId=uid())
    result=runtime.agent_validation.run(request)
    assert result['report']['passed'] and len(result['report']['checks'])==19,result
    saved=deepcopy(runtime.projects.read(pid))
    assert runtime.agent_validation.run(request)==result
    assert runtime.projects.read(pid)==saved
    read=runtime.agent_validation.read(pid)
    assert len(read['runs'])==3 and [r['status'] for r in read['runs']]==['succeeded','succeeded','stopped']
    assert [v['content']['text'] for v in read['persistedArtifacts'][0]['versions']]==[FIRST,SECOND]
    assert len(saved['nodes'])==2 and len(saved['assets'])==2 and len(saved['resultVersions'])==2
    assert all(r['model']['modelName']=='3B-controlled-no-network' for r in read['runs'])
    assert result['report']['liveModelRequests']==0


def test_cross_project_reads_and_foreign_basis_never_grant_write(runtime):
    pid=runtime.projects.create('3B scoped')['id'];other=runtime.projects.create('other')['id']
    foreign=runtime.commands.submit(dict(contractVersion=1,projectId=other,operationId=uid(),command='node.create',expectedVersions=[],payload=dict(kind='text',position=dict(x=0,y=0))),origin='ui')['location']['nodeId']
    request=dict(contractVersion=1,projectId=pid,requestId=uid())
    runtime.agent_validation.run(request)
    report=runtime.agent_validation.read(pid)['report']
    run=runtime.agent_validation.start(report)
    before=deepcopy(runtime.projects.read(other))
    _,out=runtime.agent_validation.invoke(pid,run,'node_read',dict(nodeId=foreign))
    assert out['status']=='failed' and out['error']['code']=='NOT_FOUND'
    _,out=runtime.agent_validation.invoke(pid,run,'text_save',dict(nodeId=foreign,basisRef=uid(),text='cannot cross projects'))
    assert out['status']=='rejected'
    assert runtime.projects.read(other)==before
    runtime.agent_validation.finish(pid,run)
    with pytest.raises(ContractError,match='AGENT_RUN_NOT_FOUND'):
        runtime.assistant.query(dict(contractVersion=1,projectId=other,query='agent.run.get',payload=dict(runId=run['runId'])))


def test_changed_catalog_rejects_dispatch(runtime):
    pid=runtime.projects.create('changed catalog')['id']
    report=dict(projectId=pid,requestId=uid(),runIds=[],sessionIds=[],admissions=[])
    run=runtime.agent_validation.start(report)
    call=runtime.agent_validation.pending(pid,run,'node_create',dict(kind='text'))
    from opendirector_backend.modules.assistant.tool_bridge import ToolBridge
    full=ToolBridge(runtime.assistant,runtime.queries,runtime.commands,runtime.assets,runtime.nodes,registry=ToolRegistry(runtime.nodes.catalog,tool_names=['node_create'],node_create_kinds={'text'}))
    before=runtime.projects.read(pid)
    out=full.execute(pid,run['runId'],call['id'])
    assert out['status']=='rejected' and out['error']['code']=='AGENT_TOOL_CATALOG_CHANGED'
    assert runtime.projects.read(pid)==before


def test_acceptance_report_gap_recovered_without_replaying(runtime,monkeypatch):
    pid=runtime.projects.create('acceptance crash')['id'];request=dict(contractVersion=1,projectId=pid,requestId=uid())
    real=runtime.agent_validation.save
    def crash(report):
        if report['runIds']:raise KeyboardInterrupt('controlled crash after Agent acceptance')
        real(report)
    monkeypatch.setattr(runtime.agent_validation,'save',crash)
    with pytest.raises(KeyboardInterrupt):runtime.agent_validation.run(request)
    monkeypatch.setattr(runtime.agent_validation,'save',real)
    snapshot=runtime.projects.read(pid)
    assert runtime.assistant.interrupt_active()
    read=runtime.agent_validation.read(pid)
    assert len(read['runs'])==1 and read['runs'][0]['status']=='interrupted'
    assert runtime.projects.read(pid)==snapshot
    out=runtime.agent_validation.reconcile(request)
    assert out['report']['status']=='abandoned' and not out['report']['passed']
    assert runtime.projects.read(pid)==snapshot
    again=runtime.agent_validation.run(request)
    assert again['report']==out['report'] and runtime.projects.read(pid)==snapshot


def test_fixed_validation_requires_explicit_enablement(tmp_path):
    (tmp_path/'cache').mkdir();r=create_host_runtime(tmp_path,tmp_path/'cache')
    try:
        assert r.agent_validation is None and r.assistant is not None
        assert tuple(r.agent_tools.registry.binding()['toolNames'])==BASIC_AGENT_TOOLS+('job_list','job_get','await_jobs','job_cancel','job_reconcile','job_resume')
    finally:r.projects.close_all();r.processes.shutdown()


def test_http_suite_existing_content_readonly_reload_and_process_restart(tmp_path):
    with running(tmp_path) as (_,client,record,paths):
        _,created=create(client,'3B HTTP scope');pid=created['projectId'];enter(client,pid)
        n=node(client,pid,'text');save_text(client,pid,n,'original text retained')
        image=node(client,pid,'image');_,_,upload=import_png(client,pid,image)
        before=state(client,pid)
        image_result=next(v for v in before['resultVersions'] if v['id']==next(n for n in before['nodes'] if n['id']==image['id'])['currentResultVersionId'])
        image_asset=image_result['asset']['assetId']
        assert client.get('/api/v1/validation/agent-3b',params={'projectId':pid}).json()['report'] is None
        assert state(client,pid)==before
        request=dict(contractVersion=1,projectId=pid,requestId=uid())
        response=client.post('/api/v1/validation/agent-3b',json=request)
        assert response.status_code==200,response.text
        result=response.json();assert result['report']['passed'],result
        after=state(client,pid)
        assert client.post('/api/v1/validation/agent-3b',json=request).json()==result
        assert state(client,pid)==after
        result=client.get('/api/v1/validation/agent-3b',params={'projectId':pid}).json()
        assert len(result['runs'])==3
        assert 'agent.query' in {c['key'] for c in client.get('/api/v1/capabilities').json()['capabilities']}
        assert len(client.get('/api/v1/agent/tools').json()['tools'])==14
        for path in ['/api/v1/chat','/api/v1/agent/execute']:
            assert client.post(path,json={}).status_code==501
        assert client.get('/project-check/agent-check.js').status_code==200
        assert client.post('/api/v1/validation/agent-3b',json={**request,'tool':'shell'}).status_code==400
        import httpx
        assert httpx.get(record['url']+'/api/v1/validation/agent-3b',params={'projectId':pid},trust_env=False).status_code==401
    with running(tmp_path) as (_,client,record,paths):
        read=client.get('/api/v1/validation/agent-3b',params={'projectId':pid}).json()
        assert read['report']==result['report'] and read['runs']==result['runs']
        assert read['persistedArtifacts']==result['persistedArtifacts']
        assert state(client,pid)==after
        from tests.integration.test_harmony_content_2c import SAMPLE
        assert client.get(f'/api/v1/projects/{pid}/assets/{image_asset}/content').content==SAMPLE.read_bytes()
        for kind in ['tool_call','operation_link','model_step','read_basis']:
            q=dict(contractVersion=1,projectId=pid,query='agent.run.records',payload=dict(runId=read['runs'][0]['runId'],kind=kind,after=0,limit=1))
            page=client.post('/api/v1/agent/query',json=q)
            assert page.status_code==200 and page.json()['items']
            if page.json()['nextCursor']:
                q['payload']['after']=page.json()['nextCursor'];assert client.post('/api/v1/agent/query',json=q).status_code==200


def test_browser_3b_explicit_start_and_readonly_refresh(tmp_path):
    from playwright.sync_api import sync_playwright,expect
    from opendirector_local.harmony_connection import project_link
    import os
    with running(tmp_path) as (_,client,record,paths):
        _,created=create(client,'3B browser');pid=created['projectId'];enter(client,pid)
        link=project_link(tmp_path/'files',tmp_path/'cache')['url']
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox'])
            page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(link);expect(page.locator('#agent-run')).to_be_enabled(timeout=20000)
            expect(page.locator('#agent-status')).to_contain_text('尚未运行')
            page.click('#agent-run')
            import time
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                report=client.get('/api/v1/validation/agent-3b',params={'projectId':pid}).json().get('report')
                if report and report.get('passed'):break
                time.sleep(.1)
            page.click('#agent-read');expect(page.locator('#agent-status')).to_contain_text('共 19 项',timeout=30000)
            expect(page.locator('#agent-artifacts')).to_contain_text(FIRST)
            before=state(client,pid);page.reload();expect(page.locator('#agent-status')).to_contain_text('共 19 项',timeout=20000)
            expect(page.locator('#agent-artifacts')).to_contain_text(SECOND)
            page.click('#agent-read');expect(page.locator('#agent-read')).to_be_enabled(timeout=20000)
            assert state(client,pid)==before
            page.click('#agent-copy');expect(page.locator('#agent-report')).to_be_visible()
            copied=json.loads(page.locator('#agent-report').input_value());assert copied['scope']=='device-observation' and copied['userAcceptancePending']
            assert copied['report']['passed'] and not errors,errors
            browser.close()
