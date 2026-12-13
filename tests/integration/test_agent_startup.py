"""Shared startup preparation, optional dependencies, and late-import ownership."""
import asyncio
from threading import Event,Thread
import time
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant import sdk
from opendirector_backend.modules.assistant.runtime import AgentRuntime
from opendirector_local.bootstrap import create_runtime
from opendirector_local.lifecycle import HostLifecycle
from opendirector_local.transport import create_app


def test_missing_sdk_fails_explicitly_without_import_or_network(monkeypatch):
    monkeypatch.setattr(sdk,'_ready',False)
    monkeypatch.setattr(sdk.util,'find_spec',lambda _name:None)
    with pytest.raises(ContractError,match='AGENT_ENGINE_UNAVAILABLE') as caught:sdk.load()
    assert '重新启动工作台' in caught.value.message


def test_wrong_sdk_version_is_rejected_before_framework_import(monkeypatch):
    monkeypatch.setattr(sdk,'_ready',False)
    monkeypatch.setattr(sdk.util,'find_spec',lambda _name:SimpleNamespace(origin=None))
    monkeypatch.setattr(sdk.metadata,'version',lambda _name:'0.1.19')
    with pytest.raises(ContractError,match='AGENT_ENGINE_VERSION_MISMATCH'):sdk.load()


def test_published_sdk_does_not_require_a_source_tree_identity(monkeypatch):
    monkeypatch.setattr(sdk,'_ready',False)
    monkeypatch.setattr(sdk,'util',SimpleNamespace(find_spec=lambda _name:SimpleNamespace(origin=None)))
    sdk.load()
    assert sdk._ready


@pytest.fixture
def engine():
    value=AgentRuntime(None,None,None)
    yield value
    value.close()


def test_prepare_publishes_running_loop_and_reuses_one_worker(engine,monkeypatch):
    calls=[];monkeypatch.setattr(sdk,'load',lambda:calls.append(1))
    assert engine.availability_error() is not None and calls==[]
    engine.prepare();thread=engine.thread;loop=engine.loop
    assert engine.availability_error() is None and loop.is_running()
    for _ in range(3):engine.prepare()
    assert calls==[1] and engine.thread is thread and engine.loop is loop and engine.owned=={}
    engine.close();engine.close()
    assert not thread.is_alive() and loop.is_closed()
    with pytest.raises(ContractError,match='HOST_STOPPING'):engine.prepare()


def test_timed_out_wait_reuses_inflight_import_instead_of_starting_another(engine,monkeypatch):
    entered,release=Event(),Event();calls=[]
    def load():calls.append(1);entered.set();assert release.wait(5)
    monkeypatch.setattr(sdk,'load',load)
    try:
        with pytest.raises(ContractError,match='AGENT_ENGINE_UNAVAILABLE'):engine.prepare(timeout=.02)
        assert entered.is_set() and engine.availability_error() is not None
        worker=engine.thread
        with pytest.raises(ContractError,match='AGENT_ENGINE_UNAVAILABLE'):engine.prepare(timeout=.02)
        assert engine.thread is worker and calls==[1]
        release.set();engine.prepare(timeout=2)
        assert engine.availability_error() is None and calls==[1]
    finally:release.set()


@pytest.mark.parametrize('code',['AGENT_ENGINE_UNAVAILABLE','AGENT_ENGINE_VERSION_MISMATCH','unexpected'])
def test_failed_preparation_is_observable_and_not_automatically_retried(engine,monkeypatch,code):
    calls=[]
    def load():
        calls.append(1)
        if code=='unexpected':raise RuntimeError('PRIVATE_FAILURE_DETAILS')
        raise ContractError(code,'受控助手运行环境不可用')
    monkeypatch.setattr(sdk,'load',load)
    expected='AGENT_ENGINE_UNAVAILABLE' if code=='unexpected' else code
    for _ in range(2):
        with pytest.raises(ContractError,match=expected):engine.prepare()
    error=engine.availability_error()
    assert error.code==expected and 'PRIVATE_FAILURE_DETAILS' not in error.message
    assert calls==[1] and engine.loop is None


def test_stop_unblocks_wait_and_late_import_cannot_create_execution_loop(engine,monkeypatch):
    entered,release=Event(),Event();errors=[]
    def load():entered.set();assert release.wait(5)
    def prepare():
        try:engine.prepare()
        except ContractError as error:errors.append(error.code)
    monkeypatch.setattr(sdk,'load',load)
    waiter=Thread(target=prepare);waiter.start();assert entered.wait(2)
    closer=Thread(target=engine.close);closer.start()
    try:
        waiter.join(2)
        assert not waiter.is_alive() and errors==['HOST_STOPPING']
        release.set();closer.join(2)
        assert not closer.is_alive() and not engine.thread.is_alive() and engine.loop is None
    finally:release.set();waiter.join(5);closer.join(5)


@pytest.fixture
def runtime():
    value=create_runtime()
    yield value
    value.agent_engine.close();value.jobs.stop();value.archives.close();value.processes.shutdown();value.projects.close_all()


def application(runtime):
    controller=HostLifecycle(runtime);controller.state='starting'
    return create_app(runtime,controller=controller,restore=True),controller


def test_shared_startup_waits_for_preparation_before_publishing_ready(runtime,monkeypatch):
    entered,release,inside,finish=Event(),Event(),Event(),Event();calls=[];errors=[];published=[];phases=[]
    def load():calls.append(1);entered.set();assert release.wait(5)
    monkeypatch.setattr(sdk,'load',load);app,controller=application(runtime)
    controller.ready_callback=lambda:published.append(runtime.agent_engine.availability_error())
    controller.startup_callback=lambda **value:phases.append(value['step'])
    async def run():
        async with app.router.lifespan_context(app):
            inside.set();await asyncio.to_thread(finish.wait,5)
    def serve():
        try:asyncio.run(run())
        except BaseException as error:errors.append(error)
    thread=Thread(target=serve);thread.start()
    try:
        assert entered.wait(3)
        assert controller.state=='starting' and not inside.is_set() and published==[]
        release.set();assert inside.wait(3)
        assert controller.state=='ready' and published==[None] and calls==[1]
        assert phases.index('assistant-prepare')<phases.index('recovery-start')<phases.index('http-start')
        assert runtime.agent_engine.owned=={} and runtime.projects.list_projects()['projects']==[]
    finally:release.set();finish.set();thread.join(8)
    assert not thread.is_alive() and not errors


@pytest.mark.parametrize('code',['AGENT_ENGINE_UNAVAILABLE','AGENT_ENGINE_VERSION_MISMATCH'])
def test_unavailable_sdk_keeps_core_and_draft_routes_available(runtime,monkeypatch,code):
    calls=[]
    def load():calls.append(1);raise ContractError(code,'受控助手初始化失败')
    monkeypatch.setattr(sdk,'load',load);app,controller=application(runtime)
    async def run():
        async with app.router.lifespan_context(app):
            assert controller.state=='ready'
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',headers={'Authorization':'Bearer '+controller.auth.token}) as client:
                readiness=await client.get('/api/v1/agent/readiness')
                assert readiness.status_code==503 and readiness.json()['code']==code
                assert (await client.get('/api/v1/agent/readiness',headers={'Authorization':''})).status_code==401
                assert (await client.get('/api/v1/health')).json()['status']=='ready'
                response=await client.post('/api/v1/commands',json=dict(contractVersion=1,projectId=None,operationId=str(uuid4()),command='project.create',expectedVersions=[],payload=dict(name='助手失败时仍能访问画布')))
                assert response.status_code==200 and response.json()['outcome']=='applied'
                pid=response.json()['projectId']
                response=await client.post('/api/v1/agent/session',json=dict(contractVersion=1,projectId=pid,title='保留草稿'))
                assert response.status_code==200;session=response.json()['session']
                draft=dict(parts=[dict(type='text',text='稍后继续的草稿')],modelId=None,mode='write')
                saved=await client.post('/api/v1/agent/draft',json=dict(contractVersion=1,projectId=pid,sessionId=session['sessionId'],expectedRevision=session['revision'],draft=draft))
                assert saved.status_code==200 and saved.json()['session']['draft']==draft
                assert (await client.get('/api/v1/agent/readiness')).status_code==503
                assert calls==[1] and runtime.agent_engine.owned=={}
    asyncio.run(run())


def test_startup_timeout_keeps_core_open_and_readiness_observation_does_not_reload(runtime,monkeypatch):
    entered,release=Event(),Event();calls=[]
    def load():calls.append(1);entered.set();assert release.wait(5)
    monkeypatch.setattr(sdk,'load',load)
    original=runtime.agent_engine.prepare;monkeypatch.setattr(runtime.agent_engine,'prepare',lambda:original(timeout=.02))
    app,controller=application(runtime)
    async def run():
        async with app.router.lifespan_context(app):
            assert entered.is_set() and controller.state=='ready'
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1',headers={'Authorization':'Bearer '+controller.auth.token}) as client:
                assert (await client.get('/api/v1/agent/readiness')).status_code==503
                assert (await client.get('/api/v1/agent/readiness')).status_code==503
                release.set();assert await asyncio.to_thread(runtime.agent_engine.ready.wait,2)
                assert (await client.get('/api/v1/agent/readiness')).status_code==204
                assert calls==[1]
    try:asyncio.run(run())
    finally:release.set()


def test_stop_during_shared_startup_never_publishes_ready_or_starts_a_late_loop(runtime,monkeypatch):
    entered,release=Event(),Event();published=[];errors=[]
    def load():entered.set();assert release.wait(5)
    monkeypatch.setattr(sdk,'load',load);app,controller=application(runtime);controller.ready_callback=lambda:published.append(True)
    async def run():
        async with app.router.lifespan_context(app):assert controller.state!='ready'
    def serve():
        try:asyncio.run(run())
        except BaseException as error:errors.append(error)
    thread=Thread(target=serve);thread.start();assert entered.wait(3)
    try:
        controller.request_stop()
        deadline=time.monotonic()+2
        while not runtime.agent_engine.closing and time.monotonic()<deadline:time.sleep(.01)
        assert runtime.agent_engine.closing
        release.set();thread.join(8)
        assert published==[] and not thread.is_alive() and not errors
        assert runtime.agent_engine.loop is None and not runtime.agent_engine.thread.is_alive()
    finally:release.set();thread.join(8)
