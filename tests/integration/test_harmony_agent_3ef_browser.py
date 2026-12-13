"""Combined 3E/3F UI exercises actual task persistence, waiting, resume and outputs."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
from threading import Event
import re
import json
import os
import time
import httpx
from playwright.sync_api import sync_playwright,expect
from packages.backend.tests.test_agent_loop import frames,call
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_agent_3c import model,request
from tests.integration.test_harmony_agent_3ef import configured,accepted,state_until,query
from opendirector_local.harmony import create_host_runtime


def test_browser_formal_task_host_wait_release_outputs_and_stop(tmp_path):
    with application(tmp_path) as (r,pid,link,_),sync_playwright() as pw:
        with ThreadPoolExecutor(max_workers=1) as executor:m=executor.submit(model,r).result()
        agent_wire=[];task_wire=[];target={'jid':None};release=Event()
        class TaskStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                while not release.is_set():await asyncio.sleep(.03)
                yield ('data: '+json.dumps({'choices':[{'delta':{'content':'3EF 正式文本任务结果：雨夜小猫找到了归处。'}}]})+'\n\n').encode()
                yield b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        def respond(req):
            body=json.loads(req.content)
            if not body.get('tools'):task_wire.append(body);return httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=TaskStream())
            agent_wire.append(body)
            if body['messages'][-1]['role']!='tool':return call('job_get',dict(jobId=target['jid']))
            result=json.loads(body['messages'][-1]['content'])
            if result['tool']=='job_get':return call('await_jobs',dict(jobIds=[target['jid']]))
            return frames({'content':'已等待正式任务完成，结果已登记并采用。'})
        r.models.adapter.transport=httpx.MockTransport(respond)
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#chat-new-session')).to_be_enabled(timeout=20000)
        page.fill('#chat-session-title','3EF 综合任务对话');page.click('#chat-new-session');expect(page.locator('#chat-body')).to_be_enabled(timeout=20000)
        page.click('#task-new-node');expect(page.locator('#task-config-state')).to_contain_text('尚未保存',timeout=10000)
        page.fill('#task-prompt','只生成雨夜小猫的正式剧本正文');page.select_option('#task-model',m['id']);page.click('#task-config-save')
        try:expect(page.locator('#task-submit')).to_be_enabled(timeout=10000)
        except AssertionError:
            print('TASK_DIAGNOSTIC',errors,page.locator('#message').text_content(),page.locator('#chat-status').text_content(),page.evaluate('({config:taskPanel.configuration,dirty:taskPanel.dirty,busy})'))
            raise
        page.check('#task-hold');page.click('#task-submit')
        expect(page.locator('#task-list')).to_contain_text('queued',timeout=10000)
        target['jid']=r.projects.read(pid)['jobs'][0]['id'];assert not task_wire
        page.locator('#task-list button').filter(has_text='恢复／释放任务').first.click()
        page.locator('#task-list button').filter(has_text='将任务编号填入助手').first.click();expect(page.locator('#chat-body')).to_have_value(re.compile('.*'+target['jid']+'.*'))
        page.click('#chat-send');expect(page.locator('#chat-thread')).to_contain_text('waiting_jobs',timeout=40000)
        assert len(task_wire)==1
        release.set()
        expect(page.locator('#chat-thread')).to_contain_text('已等待正式任务完成',timeout=40000)
        expect(page.locator('#task-list')).to_contain_text('succeeded',timeout=10000)
        assert len(task_wire)==1 and len(agent_wire)==3
        page.locator('#task-list button').filter(has_text='读取任务与成果').first.click();page.locator('#task-outputs button').filter(has_text='只读预览正文').click()
        expect(page.locator('#task-outputs')).to_contain_text('3EF 正式文本任务结果',timeout=10000)
        page.click('#task-copy');expect(page.locator('#task-report')).to_be_visible();report=json.loads(page.locator('#task-report').input_value())
        assert report['stage']=='3EF' and len(report['tools'])==14 and report['tasks'][0]['status']=='succeeded'
        count=len(task_wire)+len(agent_wire);page.reload();expect(page.locator('#chat-thread')).to_contain_text('已等待正式任务完成',timeout=20000)
        page.wait_for_timeout(1200);assert len(task_wire)+len(agent_wire)==count
        release.clear();page.click('#task-config-read');page.check('#task-hold');page.click('#task-submit');expect(page.locator('#task-list .node-card')).to_have_count(2,timeout=10000)
        target['jid']=next(j['id'] for j in r.projects.read(pid)['jobs'] if j['status']=='queued')
        expect(page.locator('#chat-body')).to_have_value('',timeout=10000)
        page.locator('#task-list .node-card').filter(has_text=target['jid']).locator('button').filter(has_text='恢复／释放任务').click()
        page.locator('#task-list .node-card').filter(has_text=target['jid']).locator('button').filter(has_text='将任务编号填入助手').click()
        page.click('#chat-send');expect(page.locator('#chat-thread article').last).to_contain_text('waiting_jobs',timeout=30000)
        page.click('#chat-stop');expect(page.locator('#chat-thread article').last).to_contain_text('stopped',timeout=10000)
        assert len(task_wire)==2
        release.set();expect(page.locator('#task-list .node-card').filter(has_text=target['jid'])).to_contain_text('succeeded',timeout=10000)
        page.click('#task-config-read');page.check('#task-hold');page.click('#task-submit')
        expect(page.locator('#task-list .node-card')).to_have_count(3,timeout=10000)
        held=next(j['id'] for j in r.projects.read(pid)['jobs'] if j['status']=='queued')
        page.locator('#task-list .node-card').filter(has_text=held).locator('button').filter(has_text='取消任务').click()
        expect(page.locator('#task-list')).to_contain_text('cancelled',timeout=10000)
        assert len(task_wire)==2 and not errors,errors
        browser.close()


def test_browser_reconciles_and_resumes_original_wait_after_host_reopen(tmp_path):
    meta={};wire=[]
    def prepared(old,pid):
        # An actual SDK call waits for a real held Job. Close and reopen the host
        # before the browser attaches, matching the device restart workflow.
        m=model(old);sid=old.text_agent.session(dict(contractVersion=1,projectId=pid,title='3EF 原等待恢复验收'))['session']['sessionId']
        from tests.integration.test_harmony_agent_3ef import command,submit
        nid=submit(old,command(old,pid,'node.create',dict(kind='text',title='原等待任务',position=dict(x=1,y=2))))['location']['nodeId']
        base=query(old,pid,'generation.get',{'nodeId':nid});submit(old,command(old,pid,'generation.save',dict(nodeId=nid,specId=None,promptParts=[dict(type='text',text='生成正式正文')],modelBinding=dict(modelConfigId=m['id'],modelId=m['modelName'],capabilityKey='openai.text.deepseek'),parameterSchemaKey=None,parameters={}),base['expectedVersions']))
        old.jobs.start();_,receipt=accepted(old,pid,nid,held=True);jid=receipt['jobIds'][0]
        release=Event()
        class TaskStream(httpx.AsyncByteStream):
            async def __aiter__(self):
                while not release.is_set():await asyncio.sleep(.02)
                yield b'data: {"choices":[{"delta":{"content":"existing formal output"}}]}\n\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        old.models.adapter.transport=httpx.MockTransport(lambda req:call('await_jobs',dict(jobIds=[jid])) if json.loads(req.content).get('tools') else httpx.Response(200,headers={'Content-Type':'text/event-stream'},stream=TaskStream()))
        job=query(old,pid,'job.get',{'jobId':jid})['task']['job']
        submit(old,command(old,pid,'job.resume',{'jobId':jid},[dict(objectType='job',id=jid,revision=job['revision'])]))
        run=old.text_agent.submit(request(pid,sid,'等待原任务完成。'))['run'];state_until(lambda:old.agent_engine.reconciler.current(pid,run['runId']),lambda x:x['status']=='waiting_jobs')
        old.agent_engine.close();release.set();state_until(lambda:query(old,pid,'job.get',{'jobId':jid}),lambda v:v['task']['job']['status']=='succeeded');old.jobs.stop();old.projects.close_all();old.processes.shutdown();meta.update(pid=pid,sid=sid,rid=run['runId'],jid=jid)
        def respond(req):
            body=json.loads(req.content);wire.append(body)
            return frames({'content':'原等待恢复完成，任务结果已保留。' if body.get('tools') else '恢复后正式任务结果'})
        return create_host_runtime(old.paths.files,old.paths.cache,validation_faults=True,model_transport=httpx.MockTransport(respond))
    with application(tmp_path,before_start=prepared) as (r,pid,link,_),sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#chat-thread')).to_contain_text('interrupted',timeout=20000);assert not wire
        page.click('#chat-reconcile');expect(page.locator('#chat-resume')).to_be_enabled(timeout=10000);page.click('#chat-resume')
        expect(page.locator('#chat-thread')).to_contain_text('原等待恢复完成',timeout=30000)
        assert len(wire)==1
        page.click('#chat-copy');expect(page.locator('#chat-report')).to_be_visible(timeout=10000)
        report=json.loads(page.locator('#chat-report').input_value());assert report['runs'][-1]['runId']==meta['rid'] and report['runs'][-1]['usage']['modelRequests']==2
        with r.assistant.store.transaction() as db:assert len(r.assistant._records(db,meta['rid'],'run_control'))==1
        assert len(r.projects.read(pid)['jobs'])==len(r.projects.read(pid)['resultVersions'])==1 and not errors,errors
        browser.close()
