"""Real staged host SSE, separate-client writes and browser draft/reconnect safety."""
import json
import time
from threading import Thread
import httpx
from playwright.sync_api import sync_playwright,expect
from opendirector_local.harmony_connection import project_link
from tests.integration.test_harmony_projects_2b import running,create,enter,rename
from tests.integration.test_harmony_content_2c import state,node,save_text,import_png


def batch(lines):
    data=[]
    for line in lines:
        if not line and data:return json.loads('\n'.join(data))
        if line.startswith('data: '):data.append(line[6:])
    raise AssertionError('SSE ended before a complete batch')


def test_real_sync_gap_resume_resync_auth_and_idle_shutdown(tmp_path):
    with running(tmp_path) as (process,client,record,_):
        _,receipt=create(client);pid=receipt['projectId'];enter(client,pid)
        before=state(client,pid)
        _,changed=rename(client,pid,1,'订阅前的窗口修改')
        path=f'/api/v1/projects/{pid}/changes'
        with httpx.Client(base_url=record['url'],trust_env=False,timeout=8) as other:
            assert other.get(path).status_code==401
            auth={'Authorization':'Bearer '+record['token']}
            assert other.get(path,headers={**auth,'Origin':'https://outside.example'}).status_code==403
            assert other.get(path+'?after=-1',headers=auth).status_code==400
            with other.stream('GET',path,headers={**auth,'Last-Event-ID':str(before['changeCursor'])}) as response:
                assert response.status_code==200
                first=batch(response.iter_lines())
                assert first['cursor']==changed['changeCursor'] and first['changes'][0]['operationId']==changed['operationId']
            _,later=rename(client,pid,2,'断流期间的修改')
            with other.stream('GET',path+'?after='+str(first['cursor']),headers=auth) as response:
                assert batch(response.iter_lines())['changes'][0]['operationId']==later['operationId']
            with other.stream('GET',path+'?after=9007199254740991',headers=auth) as response:
                invalid=batch(response.iter_lines())
                assert invalid['status']=='resync_required' and invalid['reason']=='cursor_ahead'
            query={'contractVersion':1,'projectId':pid,'query':'project.changes','payload':{'after':later['changeCursor'],'limit':128}}
            assert client.post('/api/v1/query',json=query).json()['changes']==[]
            with other.stream('GET',path+'?after='+str(later['changeCursor']),headers=auth) as response:
                assert batch(response.iter_lines())['changes']==[]
                # An idle observer owns no project lock or long-lived work admission.
                deadline=time.monotonic()+4
                while True:
                    r=client.post(f'/api/v1/projects/{pid}/close',json={'contractVersion':1})
                    if r.status_code==200:break
                    assert r.json()['code']=='PROJECT_BUSY' and time.monotonic()<deadline
                    time.sleep(.05)
                assert client.get('/api/v1/host/status').json()['openProjects']==[]
                client.post('/api/v1/host/stop',json={'contractVersion':1}).raise_for_status()
                process.wait(timeout=8)
                assert process.returncode==0


def test_browser_external_nodes_draft_pause_resync_switch_and_expiry(tmp_path):
    with running(tmp_path) as (_,client,record,__):
        _,r=create(client,'同步项目 A');pid=r['projectId'];enter(client,pid)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                context=browser.new_context();page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
                expect(page.locator('#sync-state')).to_contain_text('"status": "connected"')
                # A separate authenticated HTTP client writes, without page refresh.
                n=node(client,pid,'text');_,saved=save_text(client,pid,n,'外部保存的中文\n原始正文')
                expect(page.locator('.saved-text')).to_have_text('外部保存的中文\n原始正文')
                expect(page.locator('#sync-state')).to_contain_text('"appliedCursor": '+str(saved['changeCursor']))
                page.locator('#text-body').fill('本地尚未发送的草稿')
                n=next(value for value in state(client,pid)['nodes'] if value['id']==n['id'])
                _,changed=save_text(client,pid,n,'其他客户端完成的第二版')
                expect(page.locator('.saved-text')).to_have_text('其他客户端完成的第二版')
                expect(page.locator('#text-body')).to_have_value('本地尚未发送的草稿')
                expect(page.locator('#draft-status')).to_contain_text('原编辑基线均已保留')
                page.locator('#save-text').click()
                expect(page.locator('#message')).to_contain_text('VERSION_CONFLICT')
                expect(page.locator('#text-body')).to_have_value('本地尚未发送的草稿')
                page.locator('#discard-text').click()
                expect(page.locator('#text-body')).to_have_value('其他客户端完成的第二版')
                page.locator('#text-body').fill('单页验证草稿')
                page.get_by_label('并行写入的正文',exact=True).fill('单页并行正式正文')
                page.locator('#external-save-text').click()
                expect(page.locator('.saved-text')).to_have_text('单页并行正式正文')
                expect(page.locator('#text-body')).to_have_value('单页验证草稿')
                expect(page.locator('#draft-status')).to_contain_text('原编辑基线均已保留')
                page.locator('#discard-text').click()
                expect(page.locator('#text-body')).to_have_value('单页并行正式正文')
                image=node(client,pid,'image');import_png(client,pid,image)
                expect(page.locator('img.preview')).to_be_visible()
                expect(page.get_by_text('正式图片已读取 · 256×144',exact=True)).to_be_visible()
                page.locator('img.preview').evaluate('(img)=>{img.dataset.retained="yes"}')
                page.locator('#pause-sync').click()
                expect(page.locator('#sync-state')).to_contain_text('"status": "paused"')
                page.locator('#external-name').fill('暂停期间的新名称')
                page.locator('#external-rename').click()
                expect(page.locator('#message')).to_have_text('已完成')
                expect(page.locator('.project .name')).to_have_text('同步项目 A')
                page.locator('#resume-sync').click()
                expect(page.locator('.project .name')).to_have_text('暂停期间的新名称')
                assert page.locator('img.preview').get_attribute('data-retained')=='yes'
                page.locator('#resync-test').click()
                expect(page.locator('#sync-state')).to_contain_text('"resyncs": 1')
                expect(page.locator('#sync-state')).to_contain_text('"status": "connected"')
                assert page.locator('img.preview').get_attribute('data-retained')=='yes'
                # Force one real network interruption, reconnect from applied cursor.
                interrupted=[False]
                def drop_once(route):
                    if not interrupted[0]:interrupted[0]=True;route.abort()
                    else:route.continue_()
                page.route('**/changes?*',drop_once)
                page.locator('#pause-sync').click();page.locator('#resume-sync').click()
                expect(page.locator('#sync-state')).to_contain_text('"reconnects": 1')
                expect(page.locator('#sync-state')).to_contain_text('"status": "connected"')
                assert interrupted[0]
                # An explicit local validation command updates only through SSE.
                page.locator('#external-name').fill('仅订阅更新')
                page.locator('#external-rename').click()
                expect(page.locator('.project .name')).to_have_text('仅订阅更新')
                _,r=create(client,'同步项目 B');other=r['projectId']
                # Refresh adds newly created project; switch closes A subscription.
                page.locator('#refresh').click();expect(page.locator('.project')).to_have_count(2)
                page.locator('.project').filter(has_text='同步项目 B').get_by_role('button').click()
                expect(page.locator('#sync-state')).to_contain_text(other)
                expect(page.locator('#sync-state')).to_contain_text('"status": "connected"')
                node(client,pid,'text')
                expect(page.locator('.node-card')).to_have_count(0)
                assert page.locator('#current').inner_text().find(other)>=0
                # Expire the browser credential, not private host auth. Controls stop;
                # no creation request is replayed and all formal data remains.
                count=len(state(client,other)['nodes']);context.clear_cookies()
                # The task observer also detects expired credentials now. Do
                # not require clicking controls that it has already disabled.
                expect(page.locator('#connection')).to_contain_text('重新打开')
                expect(page.locator('#create-text')).to_be_disabled()
                assert len(state(client,other)['nodes'])==count
                assert errors==[]
            finally:browser.close()


def test_browser_host_restart_requires_native_entry_and_preserves_content(tmp_path):
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
        try:
            page=browser.new_page()
            with running(tmp_path) as (process,client,first,_):
                _,r=create(client,'宿主重连保留');pid=r['projectId'];enter(client,pid)
                n=node(client,pid,'text');save_text(client,pid,n,'重启前的正式内容')
                before=state(client,pid)
                page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
                expect(page.locator('#sync-state')).to_contain_text('"status": "connected"')
                client.post('/api/v1/host/stop',json={'contractVersion':1}).raise_for_status();process.wait(timeout=8)
                expect(page.locator('#connection')).to_contain_text('重新打开',timeout=20000)
                expect(page.locator('#create-text')).to_be_disabled()
            with running(tmp_path) as (_,client,second,__):
                assert first['instanceId']!=second['instanceId']
                assert state(client,pid)==before
                # Equivalent to the native entry issuing a new one-use connection.
                page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url'])
                expect(page.locator('#sync-state')).to_contain_text('"status": "connected"')
                expect(page.locator('.saved-text')).to_have_text('重启前的正式内容')
                assert state(client,pid)==before
        finally:browser.close()
