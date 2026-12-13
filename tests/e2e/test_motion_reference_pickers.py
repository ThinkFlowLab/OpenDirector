"""Shared generation and assistant references over both production runtimes."""
import json

from playwright.sync_api import expect

from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_agent_web import assistant, query
from .test_generation_panel import open_panel, configuration
from .test_motion_stage2 import save_bundle
from .test_node_content import command, settle, node, version
from opendirector_contracts.catalog import data_directory


def test_motion_reference_categories_drafts_and_metadata_only_assistant_submission(app):
    h=app;page=h['page'];client=h['client'];pid=h['pid']
    source=command(client,pid,'node.create',dict(kind='motion',title='动效参考源',position=dict(x=1100,y=650)))['location']['nodeId']
    bundle=json.loads((data_directory('examples')/'motion.example.json').read_text())['valid'][0]['value']
    save_bundle(client,pid,source,bundle)
    page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')

    for kind in ('text','image','video','audio','motion'):
        target=command(client,pid,'node.create',dict(kind=kind,title='目标'+kind,position=dict(x=500,y=140)))['location']['nodeId']
        settle(page);panel,editor=open_panel(page,target)
        editor.fill('保留前文 @')
        picker=page.get_by_role('dialog',name='选择生成参考',exact=True)
        expect(picker.get_by_role('button',name='动效',exact=True)).to_be_enabled()
        # "All" and the explicit category expose the same public candidate.
        expect(picker.get_by_role('option').filter(has_text='动效参考源')).to_have_count(1)
        picker.get_by_role('button',name='动效',exact=True).click()
        option=picker.get_by_role('option').filter(has_text='动效参考源')
        expect(option.locator('small')).to_have_text('动效')
        option.click();expect(editor.locator('[data-prompt-reference]')).to_have_count(1)
        # The + entry uses the same category; repeated tags retain one graph edge.
        panel.get_by_role('button',name='添加生成参考',exact=True).click()
        picker.get_by_role('button',name='动效',exact=True).click()
        picker.press('ArrowLeft')
        expect(picker.get_by_role('button',name='文本',exact=True)).to_have_attribute('aria-pressed','true')
        picker.press('ArrowRight')
        expect(picker.get_by_role('button',name='动效',exact=True)).to_have_attribute('aria-pressed','true')
        option.hover();picker.press('Enter')
        expect(editor.locator('[data-prompt-reference]')).to_have_count(2)
        expect(panel.locator('.generation-reference')).to_have_count(1)
        editor.press('Escape');settle(page)
        saved=configuration(client,pid,target)
        assert [r['sourceNodeId'] for r in saved['references']]==[source]
        assert len([p for p in saved['spec']['promptParts'] if p['type']=='reference'])==2
        command(client,pid,'node.set_visibility',dict(nodeId=target,visible=False),[version(node(client,pid,target))])
        settle(page)

    panel,editor=assistant(h)
    editor.fill('只讨论节点信息 @')
    picker=page.get_by_role('dialog',name='引用画布节点',exact=True)
    picker.get_by_role('button',name='动效',exact=True).click()
    expect(picker.get_by_role('option')).to_have_count(1)
    expect(picker.get_by_role('option').locator('small')).to_have_text('动效节点信息（暂不读取分镜内容）')
    editor.press('ArrowRight')
    expect(picker.get_by_role('button',name='时间线',exact=True)).to_have_attribute('aria-pressed','true')
    editor.press('ArrowLeft');editor.press('Enter')
    expect(editor.locator('[data-prompt-reference]')).to_have_count(1)
    expect(panel.locator('.agent-input-scope')).to_have_text('动效参考仅提供节点信息，暂不读取分镜代码或渲染画面。')
    page.wait_for_timeout(1100)
    sid=query(h,'agent.session.list',after=0,limit=100)['items'][-1]['sessionId']
    parts=query(h,'agent.session.get',sessionId=sid)['session']['draft']['parts']
    assert next(p for p in parts if p['type']=='reference')==dict(type='reference',nodeId=source,label='动效参考源',kind='motion')
    page.reload();settle(page)
    panel=page.get_by_role('complementary',name='AI 助手');editor=panel.get_by_role('textbox',name='创作想法')
    expect(editor).to_contain_text('动效参考源',timeout=15000)
    before=client.snapshot(pid)
    panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    run=query(h,'agent.session.thread',sessionId=sid,before=None,limit=30)['items'][-1]
    assert next(p for p in run['input']['parts'] if p['type']=='reference')['kind']=='motion'
    records=query(h,'agent.run.records',runId=run['runId'],kind='read_basis',after=0,limit=100)['items']
    snapshot=next(r['snapshot'] for r in records if r.get('snapshot',{}).get('scope')=='input_reference')
    current=node(client,pid,source)
    assert snapshot['kind']=='motion' and snapshot['contentAccess']=='node_facts'
    assert snapshot['nodeId']==source and snapshot['resultVersionId']==current['currentResultVersionId']
    assert len(h['requests'])==1
    assert all(isinstance(m['content'],str) for m in h['requests'][0]['messages'])
    assert bundle['source'] not in json.dumps(h['requests'][0],ensure_ascii=False)
    assert client.snapshot(pid)==before and not h['errors']
