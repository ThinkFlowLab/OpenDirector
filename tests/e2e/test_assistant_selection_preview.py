"""One shared selection interaction over desktop and Harmony production composition.

Only the model provider is controlled; real UI, draft storage, contracts and
submission execute. Harmony ArkWeb/device performance remains a manual check.
"""
import json
from pathlib import Path
import pytest
from playwright.sync_api import expect
from tests.e2e.test_agent_web import agent_web as desktop_agent_web,assistant,query
from tests.integration.test_harmony_agent_5c import agent_web as harmony_agent_web
from tests.e2e.test_node_content import command,settle

@pytest.fixture(params=['desktop','harmony'])
def app(request):return request.getfixturevalue(request.param+'_agent_web')

def setup(h,count=2):
    ids=[]
    for i in range(count):
        ids.append(command(h['client'],h['pid'],'node.create',dict(kind='text',title=f'参考{i+1}',position=dict(x=200+(i%10)*350,y=150+(i//10)*360)))['location']['nodeId'])
    settle(h['page']);panel,editor=assistant(h)
    return panel,editor,ids

def pick(h,nid,add=True):
    card=h['page'].get_by_test_id('canvas-node-'+nid)
    card.locator('.node-card-heading').click(position=dict(x=12,y=8),modifiers=['Shift'] if add else [])

def ghosts(editor):return editor.locator('[data-preview-reference]')
def tags(editor):return editor.locator('[data-prompt-reference]')
def saved(h):
    sid=query(h,'agent.session.list',after=0,limit=100)['items'][-1]['sessionId']
    return query(h,'agent.session.get',sessionId=sid)['session']['draft']['parts']

def test_preview_is_ephemeral_anchor_is_fixed_and_confirmation_is_one_undo(app):
    h=app;page=h['page'];panel,editor,ids=setup(h)
    editor.fill('请比较前后');editor.press('Home');editor.press('ArrowRight');editor.press('ArrowRight');editor.press('ArrowRight')
    pick(h,ids[1]);pick(h,ids[0]);expect(ghosts(editor)).to_have_count(2)
    expect(editor).to_have_text('请比较参考2参考1前后');expect(tags(editor)).to_have_count(0)
    page.wait_for_timeout(900);assert saved(h)==[dict(type='text',text='请比较前后')]
    # Programmatic focus and copying do not confirm or copy the ghost labels.
    editor.evaluate('e=>{e.focus();let r=document.createRange();r.selectNodeContents(e);let s=getSelection();s.removeAllRanges();s.addRange(r);let c=new DataTransfer();e.dispatchEvent(new ClipboardEvent("copy",{bubbles:true,clipboardData:c}));e.copied=c.getData("text/plain")}')
    expect(editor).to_have_js_property('copied','请比较前后');expect(ghosts(editor)).to_have_count(2)
    # Confirmation uses the preview anchor even though clicking is at the end.
    editor.click(position=dict(x=320,y=25));expect(ghosts(editor)).to_have_count(0);expect(tags(editor)).to_have_count(2)
    expect(editor).to_have_text('请比较参考2参考1前后')
    assert page.locator('.react-flow__node.selected').count()==2
    page.keyboard.insert_text('新增');expect(editor).to_have_text('请比较参考2参考1新增前后')
    editor.press('Control+z');expect(editor).to_have_text('请比较参考2参考1前后')
    editor.press('Control+z');expect(tags(editor)).to_have_count(0);expect(editor).to_have_text('请比较前后');expect(ghosts(editor)).to_have_count(0)
    editor.press('Control+Shift+z');expect(tags(editor)).to_have_count(2)
    # Clearing confirmed content and reopening cannot resurrect this selection.
    editor.fill('');panel.get_by_role('button',name='关闭AI 助手',exact=True).click();page.get_by_role('button',name='与 AI 对话',exact=True).click()
    expect(ghosts(editor)).to_have_count(0);assert h['requests']==[] and h['errors']==[]


def test_direct_send_requires_confirmation_and_normal_submission_remains_unchanged(app):
    h=app;page=h['page'];panel,editor,ids=setup(h,1)
    pick(h,ids[0]);expect(ghosts(editor)).to_have_count(1)
    send=panel.get_by_role('button',name='发送消息',exact=True);expect(send).to_be_enabled(timeout=15000);send.click()
    expect(panel.get_by_role('alert')).to_contain_text('请先点击输入框确认所选节点参考');assert h['requests']==[]
    # Real Tab from the preceding control confirms; programmatic focus does not.
    panel.get_by_role('button',name='新建会话',exact=True).focus();editor.evaluate('e=>e.focus()');expect(ghosts(editor)).to_have_count(1)
    page.keyboard.press('Shift+Tab');page.keyboard.press('Tab');expect(tags(editor)).to_have_count(1);expect(ghosts(editor)).to_have_count(0)
    send.click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    expect(editor).to_have_text('');expect(ghosts(editor)).to_have_count(0)
    runs=query(h,'agent.session.thread',sessionId=query(h,'agent.session.list',after=0,limit=100)['items'][-1]['sessionId'],before=None,limit=30)['items']
    assert runs[0]['input']['references']==[dict(nodeId=ids[0],resultVersionId=None)]
    assert len(h['requests'])==1 and h['errors']==[]


def test_unconfirmed_close_fullscreen_and_session_boundaries(app):
    h=app;page=h['page'];panel,editor,ids=setup(h)
    pick(h,ids[0]);expect(ghosts(editor)).to_have_count(1)
    panel.get_by_role('button',name='关闭AI 助手',exact=True).click();page.get_by_role('button',name='与 AI 对话',exact=True).click();expect(ghosts(editor)).to_have_count(1)
    panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(ghosts(editor)).to_have_count(1);expect(tags(editor)).to_have_count(0)
    panel.get_by_role('button',name='恢复最小宽度',exact=True).click();expect(ghosts(editor)).to_have_count(1)
    panel.get_by_role('button',name='新建会话',exact=True).click();expect(ghosts(editor)).to_have_count(0);expect(editor).to_have_attribute('aria-readonly','false')
    pick(h,ids[1]);expect(ghosts(editor)).to_have_count(2)
    editor.click();expect(tags(editor)).to_have_count(2)
    # Selection unchanged => deleted and undone tags stay consumed.
    editor.fill('');expect(ghosts(editor)).to_have_count(0)
    pick(h,ids[1]);expect(ghosts(editor)).to_have_count(1);expect(ghosts(editor)).to_have_text('参考1')
    pick(h,ids[0]);expect(ghosts(editor)).to_have_count(0)
    assert h['requests']==[] and h['errors']==[]


def test_first_open_selection_range_ime_and_node_removal(app):
    h=app;page=h['page'];c=h['client'];pid=h['pid']
    nid=command(c,pid,'node.create',dict(kind='text',title='先选节点',position=dict(x=200,y=150)))['location']['nodeId']
    settle(page);pick(h,nid);panel,editor=assistant(h);expect(ghosts(editor)).to_have_count(1)
    assert saved(h)==[]
    # Copying only ghosts cannot leak them into clipboard or turn them into text.
    editor.evaluate('e=>{e.focus();let r=document.createRange();r.selectNodeContents(e);let s=getSelection();s.removeAllRanges();s.addRange(r);let c=new DataTransfer();e.dispatchEvent(new ClipboardEvent("copy",{bubbles:true,clipboardData:c}));e.copied=c.getData("text/plain")}')
    expect(editor).to_have_js_property('copied','');editor.click();expect(tags(editor)).to_have_count(1)
    editor.fill('前😀中后');editor.press('Home');editor.press('ArrowRight');editor.press('Shift+ArrowRight');editor.press('Shift+ArrowRight')
    pick(h,nid);pick(h,nid);expect(ghosts(editor)).to_have_count(1);expect(editor).to_have_text('前😀中先选节点后')
    editor.click();page.keyboard.insert_text('插入');expect(editor).to_have_text('前😀中先选节点插入后')
    # The original IME path still commits its text once next to an atomic tag.
    cdp=page.context.new_cdp_session(page)
    cdp.send('Input.imeSetComposition',dict(text='中文',selectionStart=2,selectionEnd=2))
    cdp.send('Input.insertText',dict(text='中文'))
    expect(editor).to_have_text('前😀中先选节点插入中文后');expect(tags(editor)).to_have_count(1)
    editor.fill('');pick(h,nid);pick(h,nid);expect(ghosts(editor)).to_have_count(1)
    page.get_by_test_id('workspace-canvas').focus();page.keyboard.press('Delete')
    expect(ghosts(editor)).to_have_count(0);assert h['requests']==[] and h['errors']==[]


def test_large_batch_reuses_tags_and_keeps_existing_64_limit_at_save_and_send(app):
    h=app;page=h['page'];panel,editor,ids=setup(h,65)
    # Box-select the fitted canvas, using the normal production selection path.
    page.get_by_role('button',name='适应视图',exact=True).click();page.wait_for_timeout(350)
    canvas=page.get_by_test_id('workspace-canvas');box=canvas.bounding_box()
    page.mouse.move(box['x']+140,box['y']+90);page.mouse.down()
    page.mouse.move(box['x']+box['width']-30,box['y']+box['height']-110,steps=12);page.mouse.up()
    expect(ghosts(editor)).to_have_count(65);expect(tags(editor)).to_have_count(0)
    page.wait_for_timeout(800);assert saved(h)==[]
    editor.evaluate('e=>{window.firstGhost=e.querySelector("[data-preview-reference]")}')
    editor.click();expect(tags(editor)).to_have_count(65);expect(ghosts(editor)).to_have_count(0)
    assert editor.evaluate('e=>e.querySelector("[data-prompt-reference]")===window.firstGhost')
    editor.evaluate('e=>window.firstTag=e.querySelector("[data-prompt-reference]")')
    durations=[]
    for char in '比较这些节点':
        start=page.evaluate('performance.now()');page.keyboard.insert_text(char);durations.append(page.evaluate('performance.now()')-start)
    assert editor.evaluate('e=>e.querySelector("[data-prompt-reference]")===window.firstTag')
    expect(tags(editor)).to_have_count(65);expect(panel.get_by_role('alert')).to_contain_text('草稿已保留',timeout=8000)
    assert saved(h)==[];panel.get_by_role('button',name='发送消息',exact=True).click();assert h['requests']==[]
    # Remove one tag using normal deletion: a 64-tag draft saves through the
    # unmodified backend; no extra input-time count validator is introduced.
    editor.press('Control+Home');editor.press('Delete');expect(tags(editor)).to_have_count(64)
    page.wait_for_timeout(1100);assert len([p for p in saved(h) if p['type']=='reference'])==64
    measurements={65:durations}
    for count in [64,32]:
        if count==32:
            editor.evaluate('e=>{const chips=e.querySelectorAll("[data-prompt-reference]"),r=document.createRange();r.setStartBefore(chips[0]);r.setEndBefore(chips[32]);let s=getSelection();s.removeAllRanges();s.addRange(r)}')
            editor.press('Delete');expect(tags(editor)).to_have_count(32)
        editor.press('End');samples=[]
        for char in '输入测试':
            start=page.evaluate('performance.now()');page.keyboard.insert_text(char);samples.append(page.evaluate('performance.now()')-start)
        measurements[count]=samples
    assert h['requests']==[] and h['errors']==[]
    out=Path('.local/assistant-selection-preview');out.mkdir(parents=True,exist_ok=True)
    profile='harmony' if 'runtime' in h else 'desktop'
    (out/f'{profile}-input-latency.json').write_text(json.dumps(dict(profile=profile,browser='Linux Chromium',references=65,canvasNodes=65,perCharacterRoundTripMs=measurements,deviceMeasurement=False)))


@pytest.mark.parametrize('scenario',[
    'test_inline_reference_caret_enter_delete_and_saved_draft',
    'test_skill_picker_atomic_replacement_version_choice_and_run_evidence',
    'test_switching_sessions_keeps_separate_drafts_and_editor_undo',
    'test_reference_picker_keyboard_categories_and_actual_image_payload',
])
def test_original_assistant_reference_and_skill_regressions(app,scenario):
    from tests.e2e import test_agent_web
    getattr(test_agent_web,scenario)(app)


@pytest.mark.parametrize('scenario',[
    'test_real_newlines_remain_editable_and_tag_deletion_does_not_remove_reference',
    'test_undo_and_redo_keep_the_reference_after_prefix_deletion',
    'test_unicode_cut_multiline_paste_and_composition_next_to_reference',
])
def test_other_shared_prompt_editors_keep_existing_behavior(app,scenario):
    from tests.e2e import test_prompt_deletion
    h=app;getattr(test_prompt_deletion,scenario)((h['client'],h['pid'],h['page'],h['errors']))


def test_loading_does_not_consume_candidates_and_engine_readiness_does_not_gate_confirmation(app):
    h=app;page=h['page'];held=[]
    page.route('**/api/v1/agent/readiness',lambda route:route.fulfill(status=503,json=dict(contractVersion=1,code='AGENT_ENGINE_UNAVAILABLE',message='隔离测试：助手未就绪。',path='/',capability=None)))
    panel,editor,ids=setup(h,1);pick(h,ids[0]);expect(ghosts(editor)).to_have_count(1)
    sid=query(h,'agent.session.list',after=0,limit=100)['items'][-1]['sessionId']
    def delay(route):
        if route.request.post_data_json.get('query')=='agent.session.get':held.append(route)
        else:route.continue_()
    page.route('**/api/v1/agent/query',delay)
    panel.get_by_role('button',name='会话历史',exact=True).click();panel.locator('[data-agent-session="'+sid+'"]').click()
    expect(editor).to_have_attribute('aria-readonly','true');editor.dispatch_event('pointerdown',dict(button=0));expect(tags(editor)).to_have_count(0)
    page.wait_for_function('()=>document.querySelector(".assistant-conversation").textContent.includes("正在读取会话")')
    assert len(held)==1;held[0].continue_();expect(editor).to_have_attribute('aria-readonly','false')
    expect(ghosts(editor)).to_have_count(1);editor.click();expect(tags(editor)).to_have_count(1)
    expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_disabled();assert h['requests']==[] and h['errors']==[]


def test_project_roundtrip_and_refresh_do_not_restore_old_candidates(app):
    from tests.e2e.test_project_start import new_project,start
    h=app;page=h['page'];panel,editor,ids=setup(h,1);pick(h,ids[0]);expect(ghosts(editor)).to_have_count(1)
    original=h['client'].snapshot(h['pid'])['project']['name']
    panel.get_by_role('button',name='关闭AI 助手',exact=True).click()
    new_project(page);start(page).get_by_role('button',name='从画布开始').click()
    page.get_by_role('button',name='画布菜单',exact=True).click();page.get_by_role('menuitemradio',name=original,exact=True).click();settle(page)
    if not panel.is_visible():page.get_by_role('button',name='与 AI 对话',exact=True).click()
    expect(editor).to_have_attribute('aria-readonly','false');expect(ghosts(editor)).to_have_count(0);expect(tags(editor)).to_have_count(0)
    pick(h,ids[0]);expect(ghosts(editor)).to_have_count(1)
    page.reload();expect(page.get_by_role('textbox',name='创作想法')).to_have_attribute('aria-readonly','false',timeout=20000)
    expect(ghosts(page.get_by_role('textbox',name='创作想法'))).to_have_count(0);assert h['requests']==[] and h['errors']==[]


def test_image_preview_reuses_thumbnail_and_submits_via_the_original_reference_path(app):
    import base64
    from uuid import uuid4
    from tests.e2e.test_node_toolbar import imported
    from tests.e2e.test_node_content import png
    from tests.e2e.test_agent_web import sse
    h=app;page=h['page'];c=h['client'];raw=png(120,80)
    nid=imported(c,h['pid'],'image',raw,'selection.png',200,100)
    other=command(c,h['pid'],'node.create',dict(kind='text',title='补充节点',position=dict(x=600,y=100)))['location']['nodeId']
    catalog=c.model_list();model=catalog['models'][0]
    c.model_action(dict(contractVersion=1,action='save',operationId=str(uuid4()),expectedRevision=catalog['revision'],config=dict(kind='text',id=model['id'],providerId='deepseek',modelName='deepseek-flash',keyAction='keep'),testToken=None))
    settle(page);panel,editor=assistant(h);pick(h,nid);expect(ghosts(editor)).to_have_count(1)
    image=ghosts(editor).locator('img');expect(image).to_have_js_property('complete',True)
    image.evaluate('img=>window.candidateImage=img');pick(h,other);expect(ghosts(editor)).to_have_count(2)
    output=Path('.local/assistant-selection-preview');profile='harmony' if 'runtime' in h else 'desktop'
    page.screenshot(path=str(output/f'{profile}-pending.png'))
    assert image.evaluate('img=>img===window.candidateImage')
    # Programmatic focus still cannot confirm, and a newer real draft rebases
    # pending tags without discarding their thumbnail DOM or overwriting text.
    editor.evaluate('e=>e.focus()');page.keyboard.insert_text('先写文字')
    expect(ghosts(editor)).to_have_count(2);assert image.evaluate('img=>img===window.candidateImage')
    editor.click();expect(tags(editor)).to_have_count(2);expect(editor).to_contain_text('先写文字')
    assert tags(editor).locator('img').evaluate('img=>img===window.candidateImage')
    page.keyboard.insert_text('分析');assert tags(editor).locator('img').evaluate('img=>img===window.candidateImage')
    page.screenshot(path=str(output/f'{profile}-confirmed.png'))
    h['state']['respond']=lambda body:sse('分析真实图片。')
    panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=25000)
    blocks=h['requests'][0]['messages'][1]['content']
    assert base64.b64decode(next(b['image_url']['url'] for b in blocks if b['type']=='image_url').split(',',1)[1])==raw
    expect(ghosts(editor)).to_have_count(0)
    # Sending clears the draft, while the unchanged selection stays consumed.
    # A new selection then produces the complete current set A+B minus draft refs.
    pick(h,other);expect(ghosts(editor)).to_have_count(1);expect(ghosts(editor)).to_have_attribute('data-preview-reference','node:'+nid)
    pick(h,other);expect(ghosts(editor)).to_have_count(2)
    assert len(h['requests'])==1 and h['errors']==[]
