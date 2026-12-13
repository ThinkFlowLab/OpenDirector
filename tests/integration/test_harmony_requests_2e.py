"""Original public command recovery across Harmony host, page and port lifetimes."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import time
from uuid import uuid4
import httpx
import pytest
from playwright.sync_api import sync_playwright,expect
from opendirector_contracts import ContractError
from opendirector_local.harmony import create_host_runtime
from opendirector_local.harmony_connection import project_link
from tests.integration.test_harmony_projects_2b import running,create,enter,rename
from tests.integration.test_harmony_content_2c import node,state,text_request,save_text,import_png,content,SAMPLE


def req(pid,name,payload,versions=()):
    return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':name,'expectedVersions':list(versions),'payload':payload}


def prepare(client,command):
    r=client.post('/api/v1/requests/prepare',json=command);assert r.status_code==200,r.text
    return r.json()


def submit(client,r,mode='none'):
    return client.post('/api/v1/requests/'+r['id']+'/submit',json={'contractVersion':1,'validationFault':mode})


def check(client,r):
    response=client.post('/api/v1/requests/'+r['id']+'/reconcile',json={'contractVersion':1})
    assert response.status_code==200,response.text;return response.json()


def test_original_request_prepare_cancel_identity_and_durable_replay(tmp_path):
    command=req(None,'project.create',{'name':'原请求唯一项目'})
    with running(tmp_path) as (_,client,first,__):
        r=prepare(client,command);assert r['state']=='prepared' and r['lastCheck']=='not_found' and r['attempts']==0
        assert client.get('/api/v1/projects').json()['projects']==[]
        assert prepare(client,command)['id']==r['id']
        different=deepcopy(command);different['payload']['name']='改变原请求'
        assert client.post('/api/v1/requests/prepare',json=different).status_code==409
        assert check(client,r)['state']=='prepared'
    with running(tmp_path) as (_,client,second,__):
        assert second['instanceId']!=first['instanceId']
        retained=client.get('/api/v1/requests').json();assert retained['requests'][0]['request']==command
        saved=submit(client,r).json();assert saved['state']=='confirmed' and saved['receipt']['outcome']=='applied'
        pid=saved['receipt']['projectId'];before=state(client,pid)
        assert submit(client,r).json()['receipt']==saved['receipt']
        assert client.post('/api/v1/commands',json=command).json()==saved['receipt']
        assert state(client,pid)==before and len(client.get('/api/v1/projects').json()['projects'])==1
        assert client.post('/api/v1/requests/'+r['id']+'/cancel',json={'contractVersion':1}).status_code==409
        assert client.post('/api/v1/requests/'+r['id']+'/acknowledge',json={'contractVersion':1,'requestFingerprint':r['requestFingerprint']}).status_code==200
        other=prepare(client,req(pid,'node.create',{'kind':'text','position':{'x':0,'y':0}}))
        other2=prepare(client,req(pid,'node.create',{'kind':'image','position':{'x':40,'y':0}}))
        assert client.post('/api/v1/requests/'+other['id']+'/cancel',json={'contractVersion':1}).json()['state']=='cancelled'
        assert submit(client,other).status_code==409
        listing=client.get('/api/v1/requests').json()
        assert [r['id'] for r in listing['requests']]==[other2['id']]
        assert len(state(client,pid)['nodes'])==0


@pytest.mark.parametrize('mode',['disconnect_before_submit','disconnect_after_commit','malformed_after_commit','wrong_identity_after_commit'])
def test_real_response_failures_preserve_original_and_never_duplicate(tmp_path,mode):
    with running(tmp_path) as (_,client,__,___):
        _,created=create(client);pid=created['projectId'];enter(client,pid)
        r=prepare(client,req(pid,'node.create',{'kind':'text','position':{'x':0,'y':0}}))
        if mode.startswith('disconnect'):
            with pytest.raises(httpx.RemoteProtocolError):submit(client,r,mode)
        else:
            response=submit(client,r,mode);assert response.status_code==200
            if mode.startswith('malformed'):
                with pytest.raises(json.JSONDecodeError):response.json()
            else:assert response.json()['receipt']['operationId']!=r['request']['operationId']
        found=check(client,r)
        if mode=='disconnect_before_submit':
            assert found['state']=='unknown' and found['lastCheck']=='not_found'
            assert client.post('/api/v1/requests/'+r['id']+'/cancel',json={'contractVersion':1}).status_code==409
            assert state(client,pid)['nodes']==[]
        else:assert found['state']=='confirmed' and found['receipt']['operationId']==r['request']['operationId']
        result=submit(client,r).json();assert result['state']=='confirmed'
        assert len(state(client,pid)['nodes'])==1
        assert client.post('/api/v1/commands',json=r['request']).json()==result['receipt']
        assert len(state(client,pid)['nodes'])==1


def test_processing_not_found_and_parallel_requests_are_independent(tmp_path):
    with running(tmp_path) as (_,client,record,__):
        _,created=create(client);pid=created['projectId'];enter(client,pid)
        first=prepare(client,req(pid,'node.create',{'kind':'text','position':{'x':0,'y':0}}))
        second=prepare(client,req(pid,'node.create',{'kind':'image','position':{'x':40,'y':0}}))
        with httpx.Client(base_url=record['url'],headers=client.headers,trust_env=False,timeout=10) as worker,ThreadPoolExecutor() as pool:
            task=pool.submit(submit,worker,first,'delay_before_submit')
            deadline=time.monotonic()+5
            while True:
                observed=check(client,first)
                if observed['processing']:break
                assert time.monotonic()<deadline;time.sleep(.02)
            q={'contractVersion':1,'projectId':pid,'query':'operation.get','payload':{'operationId':first['request']['operationId']}}
            assert client.post('/api/v1/query',json=q).json()['status']=='not_found'
            assert observed['state']=='submitting'
            assert submit(client,first).status_code==409
            assert client.post('/api/v1/requests/'+first['id']+'/cancel',json={'contractVersion':1}).status_code==409
            assert submit(client,second).json()['state']=='confirmed'
            client.post('/api/v1/requests/'+second['id']+'/acknowledge',json={'contractVersion':1,'requestFingerprint':second['requestFingerprint']}).raise_for_status()
            assert first['id'] in [r['id'] for r in client.get('/api/v1/requests').json()['requests']]
            assert task.result().json()['state']=='confirmed'
        assert len(state(client,pid)['nodes'])==2


def test_conflict_receipt_and_external_operation_identity_are_not_overwritten(tmp_path):
    with running(tmp_path) as (_,client,__,___):
        _,created=create(client);pid=created['projectId'];enter(client,pid)
        n=node(client,pid,'text');save_text(client,pid,n,'正式正文')
        stale=text_request(pid,n,'过期的草稿');r=prepare(client,stale)
        rejected=submit(client,r).json();assert rejected['state']=='confirmed' and rejected['receipt']['error']['code']=='VERSION_CONFLICT'
        assert len(state(client,pid)['resultVersions'])==1
        assert submit(client,r).json()['receipt']==rejected['receipt']
        fresh=req(pid,'project.rename',{'name':'正确名称'},[{'objectType':'project','id':pid,'revision':1}]);kept=prepare(client,fresh)
        wrong=deepcopy(fresh);wrong['payload']['name']='另一入口先用这个ID'
        assert client.post('/api/v1/commands',json=wrong).json()['outcome']=='applied'
        result=check(client,kept);assert result['state']=='refused' and result['failure']['code']=='OPERATION_ID_REUSED'
        assert submit(client,kept).json()['state']=='refused'
        assert state(client,pid)['project']['name']=='另一入口先用这个ID'


@pytest.mark.parametrize('kind',['text','image'])
@pytest.mark.parametrize('mode,exitcode',[('exit_after_prepare',73),('exit_after_commit',74)])
def test_real_publication_process_exit_recovers_original_request_once(tmp_path,kind,mode,exitcode):
    with running(tmp_path) as (process,client,first,paths):
        _,created=create(client);pid=created['projectId'];enter(client,pid);n=node(client,pid,kind)
        if kind=='text':command=text_request(pid,n,'发布中断后恢复原请求\n中文正文')
        else:
            response=client.post(f'/api/v1/projects/{pid}/uploads?kind=image',content=SAMPLE.read_bytes(),headers={'Content-Type':'application/octet-stream'});response.raise_for_status()
            command=req(pid,'node.import_file',{'nodeId':n['id'],'importToken':response.json()['importToken'],'name':'sample.png','incomingPolicy':'reject','impactFingerprint':None},[{'objectType':'node','id':n['id'],'revision':n['revision']}])
        kept=prepare(client,command)
        with pytest.raises(httpx.RemoteProtocolError):submit(client,kept,mode)
        process.wait(timeout=5);assert process.returncode==exitcode
        manifest=paths.projects/pid/'staging/publications'/(command['operationId']+'.json')
        assert manifest.exists();original=json.loads(manifest.read_text());asset_id=original['asset']['id']
    with running(tmp_path) as (_,client,second,paths):
        assert second['instanceId']!=first['instanceId']
        result=check(client,kept);assert result['state']=='confirmed' and result['request']==command
        s=state(client,pid);assert len(s['assets'])==len(s['resultVersions'])==1 and s['assets'][0]['id']==asset_id
        assert s['resultVersions'][0]['operationId']==command['operationId']
        body,_=content(client,pid,s,n['id'])
        assert body.text=='发布中断后恢复原请求\n中文正文' if kind=='text' else body.content==SAMPLE.read_bytes()
        assert not manifest.exists()
        assert submit(client,kept).json()['receipt']==result['receipt']
        assert client.post('/api/v1/commands',json=command).json()==result['receipt']
        assert state(client,pid)==s
        assert client.get('/api/v1/host/status').json()['issues']==[]


def test_journal_corruption_and_unsupported_fault_preserve_original_files(tmp_path):
    (tmp_path/'cache').mkdir();runtime=create_host_runtime(tmp_path,tmp_path/'cache')
    try:
        r=runtime.requests.prepare(req(None,'project.create',{'name':'待发送'}))
        with pytest.raises(ContractError,match='INVALID_ARGUMENT'):runtime.requests.submit(r['id'],origin='ui',validation_fault='exit_after_prepare')
        assert runtime.requests.get(r['id'])['state']=='prepared'
        path=runtime.requests.path;damaged=b'broken request database';path.write_bytes(damaged)
        listing=runtime.requests.listing();assert listing['issues'] and path.read_bytes()==damaged
        with pytest.raises(ContractError,match='REQUEST_JOURNAL_UNAVAILABLE'):runtime.requests.prepare(req(None,'project.create',{'name':'不应提交'}))
        assert runtime.projects.list_projects()['projects']==[] and path.read_bytes()==damaged
    finally:runtime.projects.close_all();runtime.processes.shutdown()


def test_browser_pending_request_controls_and_receipt_integrity(tmp_path):
    with running(tmp_path) as (_,client,record,__):
        _,a=create(client,'原请求 A');pid=a['projectId'];_,b=create(client,'原请求 B');other=b['projectId'];enter(client,pid)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
                expect(page.locator('#message')).to_have_text('已完成')
                page.locator('#request-mode').select_option('prepare_only');page.locator('#create-text').click()
                expect(page.locator('#requests .node-card')).to_have_count(1)
                expect(page.locator('#requests')).to_contain_text('尚未发送')
                assert state(client,pid)['nodes']==[]
                pending_a=client.get('/api/v1/requests').json()['requests'][0]['id']
                # Other projects and read-only navigation remain available.
                page.locator('.project').filter(has_text='原请求 B').get_by_role('button').click()
                expect(page.locator('#current')).to_contain_text(other)
                expect(page.locator('#create-text')).to_be_enabled()
                page.locator('#create-text').click();expect(page.locator('#nodes .node-card')).to_have_count(1)
                # SSE may render the node before the originating HTTP request
                # has acknowledged its receipt. Wait for that action to finish.
                expect(page.locator('#create-text')).to_be_enabled()
                assert len(client.get('/api/v1/requests').json()['requests'])==1
                page.locator(f'#requests [data-request-id="{pending_a}"]').get_by_role('button',name='取消未发送请求',exact=True).click()
                expect(page.locator('#requests .node-card')).to_have_count(0)
                assert state(client,pid)['nodes']==[]
                page.locator('#text-body').fill('第一版正式正文');page.locator('#save-text').click()
                expect(page.locator('.saved-text')).to_have_text('第一版正式正文')
                page.locator('#text-body').fill('提交前中断后的原正文')
                page.locator('#request-mode').select_option('disconnect_before_submit');page.locator('#save-text').click()
                expect(page.locator('#requests')).to_contain_text('结果待确认')
                expect(page.locator('#text-body')).to_have_value('提交前中断后的原正文')
                expect(page.locator('.saved-text')).to_have_text('第一版正式正文')
                expect(page.locator('#requests').get_by_role('button',name='取消未发送请求')).to_have_count(0)
                original=client.get('/api/v1/requests').json()['requests'][0]
                page.locator('#requests').get_by_role('button',name='按原请求重试',exact=True).click()
                expect(page.locator('#requests .node-card')).to_have_count(0)
                expect(page.locator('.saved-text')).to_have_text('提交前中断后的原正文')
                assert len(state(client,other)['resultVersions'])==2
                known=client.get('/api/v1/requests/'+original['id']).json();assert known['attempts']==2 and known['request']==original['request']
                page.locator('#discard-text').click()
                page.locator('#text-body').fill('已提交但回执身份错误')
                page.locator('#request-mode').select_option('wrong_identity_after_commit');page.locator('#save-text').click()
                expect(page.locator('#message')).to_contain_text('RECEIPT_UNKNOWN')
                expect(page.locator('#requests .node-card')).to_have_count(1)
                expect(page.locator('#text-body')).to_have_value('已提交但回执身份错误')
                page.locator('#reconcile').click();expect(page.locator('#requests .node-card')).to_have_count(0)
                expect(page.locator('.saved-text')).to_have_text('已提交但回执身份错误')
                assert len(state(client,other)['resultVersions'])==3
                # Editing during a slow accepted save does not lose newer text.
                page.locator('#discard-text').click();page.locator('#text-body').fill('正在提交的正文')
                page.locator('#request-mode').select_option('delay_before_submit');page.locator('#save-text').click()
                expect(page.locator('#message')).to_have_text('处理中…')
                page.locator('#text-body').fill('提交期间继续编辑的草稿')
                expect(page.locator('.saved-text')).to_have_text('正在提交的正文')
                expect(page.locator('#message')).to_have_text('已完成')
                expect(page.locator('#text-body')).to_have_value('提交期间继续编辑的草稿')
                expect(page.locator('#draft-status')).not_to_contain_text('已被其他操作修改')
                assert errors==[]
            finally:browser.close()


def test_browser_new_origin_restores_pending_and_never_resubmits(tmp_path):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            page=browser.new_page()
            with running(tmp_path) as (_,client,first,__):
                _,r=create(client,'跨实例原请求');pid=r['projectId'];enter(client,pid)
                page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url']);expect(page.locator('#message')).to_have_text('已完成')
                page.locator('#request-mode').select_option('prepare_only');page.locator('#create-text').click()
                expect(page.locator('#requests')).to_contain_text('尚未发送')
                kept=client.get('/api/v1/requests').json()['requests'][0]
                assert kept['attempts']==0
            with running(tmp_path) as (_,client,second,__):
                assert first['instanceId']!=second['instanceId']
                # A fresh page has no localStorage handoff from the old port.
                page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url']);expect(page.locator('#message')).to_have_text('已完成')
                expect(page.locator('#requests')).to_contain_text(kept['request']['operationId'])
                assert client.get('/api/v1/requests/'+kept['id']).json()['attempts']==0
                assert state(client,pid)['nodes']==[]
                page.locator('#requests').get_by_role('button',name='发送原请求',exact=True).click()
                expect(page.locator('#requests .node-card')).to_have_count(0)
                expect(page.locator('#nodes .node-card')).to_have_count(1)
                assert len(state(client,pid)['nodes'])==1
        finally:browser.close()


def test_stop_during_actual_work_drains_then_new_host_queries_original(tmp_path):
    with running(tmp_path) as (process,client,record,__):
        _,created=create(client);pid=created['projectId'];enter(client,pid)
        kept=prepare(client,req(pid,'node.create',{'kind':'text','position':{'x':0,'y':0}}))
        with httpx.Client(base_url=record['url'],headers=client.headers,trust_env=False,timeout=10) as worker,ThreadPoolExecutor() as pool:
            task=pool.submit(submit,worker,kept,'delay_before_submit')
            deadline=time.monotonic()+5
            while not check(client,kept)['processing']:
                assert time.monotonic()<deadline;time.sleep(.02)
            assert client.post('/api/v1/host/stop',json={'contractVersion':1}).status_code==202
            process.wait(timeout=8);assert process.returncode==0
            assert task.result().json()['state']=='confirmed'
    with running(tmp_path) as (_,client,__,___):
        found=check(client,kept);assert found['state']=='confirmed' and found['attempts']==1
        assert len(state(client,pid)['nodes'])==1
        assert submit(client,kept).json()['receipt']==found['receipt']
        assert len(state(client,pid)['nodes'])==1


def test_request_endpoints_keep_authentication_source_and_csrf_guards(tmp_path):
    with running(tmp_path) as (_,client,record,__):
        with httpx.Client(base_url=record['url'],trust_env=False) as browser:
            assert browser.get('/api/v1/requests').status_code==401
            command=req(None,'project.create',{'name':'CSRF 不应创建'})
            assert browser.post('/api/v1/requests/prepare',json=command).status_code==401
            code=client.post('/api/v1/host/bootstrap',json={'contractVersion':1}).json()['url'].split('#code=')[1]
            exchange=browser.post('/api/v1/session/exchange',json={'contractVersion':1,'code':code},headers={'Origin':record['url']});exchange.raise_for_status()
            assert browser.post('/api/v1/requests/prepare',json=command,headers={'Origin':record['url']}).status_code==403
            headers={'Origin':record['url'],'X-OpenDirector-CSRF':exchange.json()['csrfToken']}
            assert browser.post('/api/v1/requests/prepare',json=command,headers={**headers,'Origin':'https://outside.example'}).status_code==403
            assert browser.post('/api/v1/requests/prepare',json=command,headers=headers).status_code==200
            assert client.get('/api/v1/projects').json()['projects']==[]


def test_journal_keeps_full_text_capacity_private_files_and_releases_descriptors(tmp_path):
    (tmp_path/'cache').mkdir();runtime=create_host_runtime(tmp_path,tmp_path/'cache')
    try:
        created=runtime.commands.submit(req(None,'project.create',{'name':'原请求容量边界'}));pid=created['projectId']
        made=runtime.commands.submit(req(pid,'node.create',{'kind':'text','position':{'x':0,'y':0}}));n=runtime.projects.read(pid)['nodes'][0]
        command=text_request(pid,n,'a'*(1024*1024))
        kept=runtime.requests.prepare(command)
        assert runtime.requests.get(kept['id'])['request']==command
        # The request envelope exceeds 1 MiB including metadata; discovery-record
        # size limits must not accidentally reduce the public text capacity.
        assert len(json.dumps(command).encode())>1024*1024
        assert runtime.requests.path.stat().st_mode&0o777==0o600
        assert runtime.requests.root.stat().st_mode&0o777==0o700
        before=len(list(Path('/proc/self/fd').iterdir()))
        for _ in range(20):assert runtime.requests.get(kept['id'])['state']=='prepared'
        after=len(list(Path('/proc/self/fd').iterdir()));assert after<=before+1
    finally:runtime.projects.close_all();runtime.processes.shutdown()


def test_browser_acknowledgement_loss_does_not_make_known_save_unknown(tmp_path):
    with running(tmp_path) as (_,client,__,___):
        _,r=create(client,'回执已知但确认丢失');pid=r['projectId'];enter(client,pid);n=node(client,pid,'text')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page();page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url']);expect(page.locator('#message')).to_have_text('已完成')
                page.route('**/acknowledge',lambda route:route.abort())
                page.locator('#text-body').fill('已明确成功的正文');page.locator('#save-text').click()
                expect(page.locator('#message')).to_have_text('已完成')
                expect(page.locator('.saved-text')).to_have_text('已明确成功的正文')
                expect(page.locator('#requests')).to_contain_text('已确认')
                expect(page.locator('#save-text')).to_be_enabled()
                retained=client.get('/api/v1/requests').json()['requests'][0]
                assert retained['state']=='confirmed' and retained['attempts']==1
                page.unroute('**/acknowledge');page.locator('#requests').get_by_role('button',name='确认处理结果',exact=True).click()
                expect(page.locator('#requests .node-card')).to_have_count(0)
                assert len(state(client,pid)['resultVersions'])==1
            finally:browser.close()


def test_browser_actual_timeout_keeps_original_without_forging_failure(tmp_path):
    with running(tmp_path) as (_,client,__,___):
        _,r=create(client,'提交超时保留原请求');pid=r['projectId'];enter(client,pid)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=browser.new_page();page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url']);expect(page.locator('#message')).to_have_text('已完成')
                held=[];page.route('**/requests/*/submit',lambda route:held.append(route))
                page.locator('#create-text').click()
                expect(page.locator('#message')).to_contain_text('RECEIPT_UNKNOWN',timeout=15000)
                kept=client.get('/api/v1/requests').json()['requests'][0]
                assert kept['state']=='prepared' and kept['attempts']==0
                assert state(client,pid)['nodes']==[]
                expect(page.locator('#requests')).to_contain_text(kept['request']['operationId'])
                for route in held:
                    try:route.abort()
                    except Exception:pass
                page.unroute('**/requests/*/submit')
                page.locator('#requests').get_by_role('button',name='取消未发送请求',exact=True).click()
                expect(page.locator('#requests .node-card')).to_have_count(0)
                assert state(client,pid)['nodes']==[]
                # Cancelling the server's prepared record fences a late submit.
                assert submit(client,kept).status_code==409
            finally:browser.close()
