"""Timeline agent web handoff; provider controlled, public editing/rendering real."""
import json
import pytest
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,sse
from .test_node_toolbar import imported
from .test_node_content import png,settle,command
from .test_timeline_editor import read,edit
from ..integration.test_task_closure import eventually


@pytest.mark.parametrize('render',[False,True])
def test_agent_timeline_saved_or_rendered_results_refresh_and_manual_handoff(agent_web,render):
    h=agent_web;c=h['client'];pid=h['pid'];page=h['page'];source=imported(c,pid,'image',png(120,80),'source.png',200,150);stage={}
    def respond(body):
        if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:return sse('用户要求创建时间线并加入固定图片，按明确要求决定是否导出。')
        last=body['messages'][-1]
        if last['role']!='tool':return sse(tool='timeline_create',args=dict(title='网页 Agent 时间线'))
        out=json.loads(last['content']);assert out['status']=='succeeded',out
        if out['tool']=='timeline_create':stage['nid']=out['data']['nodeId'];return sse(tool='node_read',args=dict(nodeId=source))
        if out['tool']=='node_read':stage['sourceBasis']=out['basisRef'];return sse(tool='timeline_get',args=dict(nodeId=stage['nid']))
        if out['tool']=='timeline_get':return sse(tool='timeline_edit',args=dict(nodeId=stage['nid'],basisRef=out['basisRef'],operation=dict(key='add',sourceNodeId=source,sourceBasisRef=stage['sourceBasis'])))
        if out['tool']=='timeline_edit':return sse(tool='timeline_plan',args=dict(nodeId=stage['nid'])) if render else sse('编排已保存，尚未导出。')
        if out['tool']=='timeline_plan':return sse(tool='timeline_render',args=dict(nodeId=stage['nid'],basisRef=out['basisRef']))
        assert out['tool']=='timeline_render' and out['data']['waitResult']['outcome']=='completed';return sse('成片已导出。')
    h['state']['respond']=respond;settle(page);panel,editor=assistant(h);editor.fill('创建时间线加入指定图片，'+('导出成片。' if render else '只保存编排。'));panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=45000)
    card=panel.locator('[data-agent-result-node]');expect(card).to_have_count(1);expect(card).to_contain_text('成片已导出' if render else '编排已保存，尚未导出')
    assert '内容未保存' not in card.inner_text();state=c.snapshot(pid);assert len(state['nodes'])==2+int(render) and len(state['jobs'])==int(render)
    nid=stage['nid'];panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(card.locator('.agent-artifact-content')).to_be_visible()
    if render:
        expect(card.locator('video')).to_have_count(1);card.locator('.agent-artifact-content').hover();eventually(lambda:card.locator('video').evaluate('(v)=>v.currentTime'),lambda t:t>0)
    assert card.locator('.node-history,.node-history-trigger,.node-port').count()==0
    page.reload();panel=page.get_by_role('complementary',name='AI 助手');expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=20000);assert c.snapshot(pid)==state
    panel.locator('[data-agent-result-node]').get_by_role('button',name='定位节点：网页 Agent 时间线').click()
    page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器');expect(e.locator('.timeline-edit-clip')).to_have_count(1)
    e.get_by_role('button',name='添加音轨',exact=True).click();eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['audioTracks'])==1)
    e.get_by_role('button',name='关闭时间线编辑器',exact=True).click();expect(e).to_have_count(0)
    expect(panel.locator('[data-agent-result-node]')).to_contain_text('后续修改')
    assert not h['errors']


def test_failed_local_timeline_save_blocks_assistant_send_without_losing_draft(agent_web):
    h=agent_web;c=h['client'];pid=h['pid'];page=h['page'];nid=command(c,pid,'timeline.create',dict(position=dict(x=200,y=200)))['location']['nodeId'];settle(page)
    page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器');expect(e).to_be_visible()
    page.get_by_role('button',name='AI 助手',exact=True).click();panel=page.get_by_role('complementary',name='AI 助手');editor=panel.get_by_role('textbox',name='创作想法')
    page.route('**/api/v1/commands',lambda route:route.abort('failed'));e.get_by_role('button',name='添加音轨',exact=True).click();expect(e.get_by_role('button',name='重试保存')).to_be_visible(timeout=15000)
    editor.click();editor.fill('读取当前时间线。');panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.locator('.chat-error')).to_contain_text('尚未结算')
    expect(editor).to_have_text('读取当前时间线。');assert not h['requests']
    page.unroute('**/api/v1/commands');e.get_by_role('button',name='重试保存',exact=True).click();eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['audioTracks'])==1)
    def respond(body):
        if body['messages'][-1]['role']!='tool':return sse(tool='timeline_get',args=dict(nodeId=nid))
        out=json.loads(body['messages'][-1]['content']);assert any(track['kind']=='audio' for track in out['data']['tracks']);return sse('已读取保存后的时间线。')
    h['state']['respond']=respond;panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000);assert not h['errors']
