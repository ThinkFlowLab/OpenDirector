"""Built UI plus installed host: actual local edits with controlled dialogue only."""
import json
import pytest
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,sse
from .test_node_toolbar import imported
from .test_node_content import png,settle
from .test_agent_media_web import movie


@pytest.mark.parametrize('mode',['image','frames','noop'])
def test_local_edit_readonly_results_and_refresh_without_resubmit(agent_web,tmp_path,mode):
    h=agent_web;c=h['client'];pid=h['pid'];page=h['page']
    nid=imported(c,pid,'video' if mode=='frames' else 'image',movie(tmp_path) if mode=='frames' else png(120,80),'source.mp4' if mode=='frames' else 'source.png',200,150)
    settle(page);source=next(n for n in c.snapshot(pid)['nodes'] if n['id']==nid);original=source['currentResultVersionId']
    operation=dict(key='video.extract_frames',frames=['last','first','last']) if mode=='frames' else dict(key='image.transform',aspectRatio='1:1') if mode=='image' else dict(key='image.transform')
    def respond(body):
        last=body['messages'][-1]
        if last['role']!='tool':return sse(tool='media_edit_context',args=dict(nodeId=nid))
        out=json.loads(last['content'])
        if out['tool']=='media_edit_context':return sse(tool='media_edit',args=dict(nodeId=nid,basisRef=out['basisRef'],operation=operation))
        assert out['data']['noChange']==(mode=='noop'),out
        return sse('没有变化，保留原内容。' if mode=='noop' else '本地编辑完成，原文件保留。')
    h['state']['respond']=respond
    # Selecting a source before an Agent request must not select all new frames.
    page.get_by_test_id('canvas-node-'+nid).locator('.node-card-heading').click()
    panel,editor=assistant(h);editor.click();editor.fill('请按指定参数进行本地编辑，不生成新的模型内容。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    cards=panel.locator('[data-agent-result-node]');expect(cards).to_have_count(0 if mode=='noop' else 3 if mode=='frames' else 1,timeout=15000)
    state=c.snapshot(pid);assert len(h['requests'])==3
    if mode=='noop':assert not state['jobs'] and len(state['assets'])==1 and panel.locator('[data-agent-task]').count()==0
    else:
        assert len(state['jobs'])==1 and state['jobs'][0]['kind']=='media_edit'
        expect(panel.locator('[data-agent-task]')).to_contain_text('当前采用 3/3 项' if mode=='frames' else '当前已采用')
        panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click()
        expect(cards.locator('.agent-artifact-content')).to_have_count(3 if mode=='frames' else 1)
        assert not cards.locator('.node-history,.node-history-trigger,.node-port').count()
        if mode=='frames':
            assert next(n for n in state['nodes'] if n['id']==nid)['currentResultVersionId']==original
            expect(page.get_by_test_id('canvas-node-'+nid)).to_have_class(__import__('re').compile('is-selected'))
    page.reload();expect(page.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=20000)
    assert c.snapshot(pid)==state and len(h['requests'])==3 and not h['errors']
