"""Built browser + installed host + real Jobs and Agent; controlled provider only."""
from threading import Event
import json
import pytest
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,sse,query
from ..integration.test_text_generation_transport import target,submission
from ..integration.test_task_closure import eventually,query as task_query


@pytest.mark.parametrize('waiting',[False,True])
def test_task_feedback_refresh_and_wait_stop_without_cancelling(agent_web,waiting):
    h=agent_web;release=Event();entered=Event()
    def respond(body):
        if not body.get('tools'):
            entered.set()
            if waiting:assert release.wait(35)
            return sse('正式任务生成内容，保留供 Agent 观察。')
        last=body['messages'][-1]
        if last['role']!='tool':return sse(tool='job_get',args={'jobId':jid})
        out=json.loads(last['content'])
        if out['tool']=='job_get':return sse(tool='await_jobs',args={'jobIds':[jid]})
        return sse('指定任务已完成，结果已经正式登记。')
    h['state']['respond']=respond
    c=h['client'];pid=h['pid'];model=c.model_list()['models'][0]
    nid=target(c,pid,model,'先经公共生成命令创建任务，助手仅观察原任务。')
    jid=c.submit(submission(c,pid,nid))['jobIds'][0]
    assert entered.wait(10)
    if not waiting:eventually(lambda:task_query(c,pid,'job.get',jobId=jid),lambda v:v['task']['job']['status']=='succeeded')
    try:
        panel,editor=assistant(h);editor.fill('查询并等待指定任务，然后告诉我结果。');panel.get_by_role('button',name='发送消息',exact=True).click()
        card=panel.locator('[data-agent-task="'+jid+'"]');expect(card).to_be_visible(timeout=25000)
        if waiting:
            expect(panel.locator('[data-run-status="waiting_jobs"]')).to_have_count(1,timeout=25000)
            expect(card).to_contain_text('正在等待')
            panel.locator('.assistant-composer-toolbar').get_by_role('button',name='停止执行',exact=True).click()
            expect(panel.locator('[data-run-status="stopped"]')).to_have_count(1,timeout=10000)
            assert not task_query(c,pid,'job.get',jobId=jid)['task']['job']['cancelRequested']
        else:
            expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
            expect(card).to_contain_text('正式产物 1 项')
            expect(card).to_contain_text('当前已采用')
        before=len(h['requests']);h['page'].reload()
        panel=h['page'].get_by_role('complementary',name='AI 助手')
        expect(panel.locator('[data-agent-task="'+jid+'"]')).to_be_visible(timeout=15000)
        h['page'].wait_for_timeout(600);assert len(h['requests'])==before
        panel.get_by_role('button',name='查看任务面板',exact=True).click();expect(h['page'].locator('#tasks-panel')).to_be_visible()
        assert h['errors']==[]
    finally:release.set()
