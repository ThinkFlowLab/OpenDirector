"""Formal canvas scenarios against the actual Harmony production host entry.

Only the test launcher/discovery paths change. Original HTTP, commands, streams,
UI assertions and filesystem checks remain in use; no product test switch exists.
"""
import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from playwright.sync_api import expect, sync_playwright
import opendirector_cli.client as cli_module
import opendirector_connection.control as control_module
import opendirector_connection.discovery as discovery_module
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_local.harmony_connection import project_link

from tests.integration.test_harmony_workbench_5a import running
from tests.e2e import test_canvas_history as history
from tests.e2e import test_file_imports as imports
from tests.e2e import test_asset_deletion as deletion
from tests.e2e import test_basic_node_canvas as canvas
from tests.e2e import test_canvas_viewport as views
from tests.e2e import test_canvas_context_menu as menus
from tests.e2e import test_inline_node_titles as titles
from tests.e2e import test_node_sizing as sizing
from tests.e2e.test_canvas_action_boundaries import test_connected_creation_is_one_undo_and_redo as connected_creation
from tests.e2e.test_node_content import create, node, settle

ROOT=Path(__file__).resolve().parents[2]


@pytest.fixture
def harmony_host(tmp_path,monkeypatch):
    with running(tmp_path) as (client,record,paths,lines):
        # Parent-side legacy helpers discover the real production host. Refuse
        # any accidental Linux fallback instead of silently testing another host.
        for module in [discovery_module,control_module,cli_module]:
            monkeypatch.setattr(module,'application_paths',lambda:paths)
        def refuse_spawn(*args,**kwargs):raise AssertionError('Unexpected fallback to a development/Linux host')
        monkeypatch.setattr(HostControl,'_spawn',refuse_spawn)
        original_run=subprocess.run
        def run(command,*args,**kwargs):
            if isinstance(command,list) and command[1:3]==['-m','opendirector_cli']:
                command=[command[0],str(ROOT/'tests/fixtures/harmony/workbench_cli.py'),*command[3:]]
                kwargs['env']=dict(kwargs.get('env',os.environ),OPENDIRECTOR_TEST_FILES_DIR=str(tmp_path/'files'),
                    OPENDIRECTOR_TEST_CACHE_DIR=str(tmp_path/'cache'))
            return original_run(command,*args,**kwargs)
        monkeypatch.setattr(subprocess,'run',run)
        yield tmp_path,record,paths


@pytest.fixture
def product_workbench(harmony_host):
    root,record,paths=harmony_host
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        page=browser.new_page(viewport=dict(width=1600,height=1000));errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.goto(project_link(root/'files',root/'cache')['url'])
        expect(page.locator('.project-sync-status')).to_have_text('已同步',timeout=20000)
        mode=page.get_by_role('button',name='从画布开始',exact=False)
        if mode.count():mode.click()
        c=LocalClient(record['url'],token=record['token']);pid=c.workspace()['projectId']
        try:yield c,pid,page,errors
        finally:browser.close()


SCENARIOS=[
 history.test_canvas_history_text_recovery_reopen_without_history_panel,
 history.test_history_drag_request_keeps_later_gestures_and_cancels_unsent,
 history.test_waiting_for_sent_undo_keeps_later_drag_visible,
 history.test_unknown_layout_is_reconciled_before_undo,
 history.test_local_and_formal_redo_keep_the_original_order,
 history.test_new_cli_edit_clears_a_local_redo_branch,
 imports.test_picker_mixed_files_create_owned_nodes_and_library_content,
 imports.test_unsupported_and_corrupt_batch_creates_nothing_and_cleans_staging,
 imports.test_staging_locks_switching_and_duplicate_input_does_not_start_second_batch,
 imports.test_file_disappears_before_commit_rejects_whole_batch_and_original_receipt_is_stable,
 deletion.test_shared_asset_location_deletion_and_retained_history,
 deletion.test_locked_preview_stale_batch_and_foreign_delete_do_not_switch_workspace,
 deletion.test_deleted_text_base_preserves_draft_until_explicit_new_version,
]


@pytest.mark.parametrize('scenario',SCENARIOS,ids=lambda f:f.__name__)
def test_existing_canvas_scenario_on_product_host(scenario,product_workbench,harmony_host):
    import inspect
    kwargs=dict(workbench=product_workbench)
    if 'tmp_path' in inspect.signature(scenario).parameters:kwargs['tmp_path']=harmony_host[2].data
    scenario(**kwargs)


@pytest.mark.parametrize('scenario',[
 canvas.test_four_node_cards_create_layout_groups_delete_and_reload,
 views.test_real_pan_zoom_anchor_limits_and_overlays_do_not_write_project,
 menus.test_canvas_menu_pointer_selection_and_keyboard_focus,
 titles.test_inline_title_commit_cancel_ime_blur_and_group,
 titles.test_inline_title_unknown_receipt_and_external_deletion,
 sizing.test_square_creation_title_geometry_and_text_resize_only,
],ids=lambda f:f.__name__)
def test_original_pointer_and_title_scenario_on_product_host(scenario,harmony_host):
    scenario()


@pytest.mark.parametrize('kind,label',[('text','文本'),('image','图片'),('video','视频'),('audio','音频')])
@pytest.mark.parametrize('side',['in','out'])
def test_connected_creation_atomic_history_on_product_host(product_workbench,kind,label,side):
    connected_creation(product_workbench,kind,label,side)


def test_body_ime_clipboard_keys_versions_and_project_recycle(product_workbench):
    c,pid,page,errors=product_workbench
    record,card=create(page,c,pid,'文本','text')
    card.locator('.node-content').dblclick()
    editor=page.get_by_role('textbox',name='正文编辑',exact=True)
    expect(editor).to_be_focused()
    text='中文第一行\n第二行 😀 与标点，。'
    editor.fill(text)
    editor.dispatch_event('compositionstart',dict(data='候选'))
    editor.dispatch_event('keydown',dict(key='Enter',code='Enter',ctrlKey=True,isComposing=True,keyCode=229))
    editor.dispatch_event('compositionend',dict(data='候选'))
    expect(editor).to_have_value(text)
    assert node(c,pid,record['id'])['currentResultVersionId'] is None
    # Browser clipboard shortcuts use the actual selected text; no graph-level
    # undo/delete command may run while the textarea owns keyboard focus.
    editor.press('Control+a');editor.press('Control+c');editor.press('End');editor.press('Enter');editor.press('Control+v')
    expected=text+'\n'+text
    expect(editor).to_have_value(expected)
    before=c.snapshot(pid);editor.press('Control+z');assert c.snapshot(pid)==before
    editor.fill(expected);editor.press('Control+Enter');expect(editor).to_have_count(0);settle(page)
    first=node(c,pid,record['id'])['currentResultVersionId']
    card.locator('.node-content').dblclick();editor.fill('第二版正文');editor.press('Escape');settle(page)
    assert len(c.snapshot(pid)['resultVersions'])==2
    card.locator('.node-history-trigger').click()
    page.locator('.history-entry[data-result-id="'+first+'"]').click();settle(page)
    expect(card.locator('.node-content')).to_contain_text('中文第一行')
    page.keyboard.press('Escape');page.reload();settle(page)
    assert node(c,pid,record['id'])['currentResultVersionId']==first
    # Recycle only this temporary project; restore keeps the real saved content.
    project=c.snapshot(pid)['project']
    page.get_by_role('button',name='画布菜单',exact=True).click()
    page.get_by_role('menuitem',name='删除画布“'+project['name']+'”',exact=True).click()
    page.get_by_role('dialog',name='删除画布',exact=True).get_by_role('button',name='移入回收区',exact=True).click()
    expect(page.get_by_role('dialog',name='删除画布',exact=True)).to_have_count(0)
    page.get_by_role('button',name='设置',exact=True).click();page.get_by_role('menuitem',name='回收区',exact=True).click()
    dialog=page.get_by_role('dialog',name='回收区',exact=True);expect(dialog.get_by_text(project['name'],exact=True)).to_be_visible()
    dialog.get_by_role('button',name='恢复画布“'+project['name']+'”',exact=True).click()
    expect(dialog.get_by_text(project['name'],exact=True)).to_have_count(0)
    assert c.snapshot(pid)['nodes'][0]['currentResultVersionId']==first
    assert errors==[]


def test_graph_content_and_device_view_survive_actual_product_host_restart(tmp_path):
    from tests.e2e.test_canvas_references import connect
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox'])
        errors=[]
        with running(tmp_path) as (_,record,paths,lines):
            c=LocalClient(record['url'],token=record['token'])
            context=browser.new_context(viewport=dict(width=1920,height=1100));page=context.new_page()
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url']);settle(page)
            choice=page.get_by_role('region',name='选择创作起点',exact=True)
            if choice.count():choice.get_by_role('button',name='从画布开始').click()
            pid=c.workspace()['projectId']
            source,source_card=create(page,c,pid,'文本','text')
            source_card.locator('.node-content').dblclick()
            body=page.get_by_role('textbox',name='正文编辑',exact=True);body.fill('重开后保留的中文正文 😀');body.press('Control+Enter');settle(page)
            target,target_card=create(page,c,pid,'文本','text')
            state=c.snapshot(pid)
            out=c.submit(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command='canvas.layout',
                expectedVersions=[dict(objectType='node',id=n['id'],revision=n['revision']) for n in state['nodes']],
                payload=dict(nodes=[dict(nodeId=source['id'],x=350,y=250),dict(nodeId=target['id'],x=1000,y=250)],groups=[])))
            assert out['outcome']=='applied';settle(page)
            connect(page,source['id'],'out',target['id'],'in');settle(page)
            assert len(c.snapshot(pid)['references'])==1
            source_card.locator('.node-card-heading').click();target_card.locator('.node-card-heading').click(modifiers=['Shift'])
            source_card.locator('.node-card-body').click(button='right')
            page.get_by_role('menuitem',name='将选中节点分组',exact=True).click();settle(page)
            assert len(c.snapshot(pid)['groups'])==1
            page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('150')
            page.get_by_role('button',name='平移工具',exact=True).click();views.drag(page);views.settled(page)
            viewport=views.viewport(page)
            page.wait_for_function('''async({pid,viewport})=>{
                const state=await(await fetch(`/api/v1/projects/${pid}/view`)).json();
                return JSON.stringify(state.viewport)===JSON.stringify(viewport);
            }''',arg=dict(pid=pid,viewport=viewport))
            before=c.snapshot(pid);first_instance=record['instanceId'];first_url=record['url'];context.close()
        with running(tmp_path) as (_,record,paths,lines):
            assert record['instanceId']!=first_instance
            c=LocalClient(record['url'],token=record['token'])
            context=browser.new_context(viewport=dict(width=1920,height=1100));page=context.new_page()
            page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(project_link(tmp_path/'files',tmp_path/'cache')['url']);settle(page)
            choice=page.get_by_role('region',name='选择创作起点',exact=True)
            if choice.count():choice.get_by_role('button',name='从画布开始').click()
            assert c.workspace()['projectId']==pid
            assert c.snapshot(pid)==before
            expect(page.get_by_test_id('workspace-canvas')).to_have_attribute('data-viewport-zoom',str(viewport['zoom']))
            assert views.viewport(page)==viewport
            expect(page.get_by_test_id('canvas-node-'+source['id']).locator('.node-content')).to_contain_text('重开后保留的中文正文')
            assert not errors,errors
            context.close()
        browser.close()
