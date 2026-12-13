"""Real generation editor, reference/graph synchronization and device draft recovery."""
import json
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from .test_node_content import ROOT, opened, settle, command, version, node, png, upload
from .test_canvas_references import create, begin, center
from .test_reference_content_handoff import cli, envelope, query


WEB_DIRECTORY = Path(os.environ.get('OPENDIRECTOR_TEST_GENERATION_WEB_DIR', ROOT/'apps/web/dist'))


def configuration(client, pid, nid):
    return client.query({'contractVersion': 1, 'projectId': pid, 'query': 'generation.get', 'payload': {'nodeId': nid}})


def panel(page, nid=None):
    locator = page.get_by_role('dialog', name='节点生成配置', exact=True)
    if nid:
        locator = locator.locator(f':scope[data-generation-node="{nid}"]')
    return locator


def click_content(page, nid, button='left'):
    card = page.get_by_test_id('canvas-node-' + nid)
    content = card.locator('.node-content')
    expect(content).to_be_visible()
    bounds = content.bounding_box()
    # A narrow generated result can place its history button over the upper
    # corner. Click the content below that overlay with normal hit testing.
    content.click(button=button,position={'x': min(40, bounds['width'] / 2), 'y': min(60, bounds['height'] * .75)})


def open_panel(page, nid):
    dialog = panel(page)
    if not dialog.count() or dialog.get_attribute('data-generation-node')!=nid:
        # Connection completion deliberately guards the next canvas click for 180ms.
        page.wait_for_timeout(200)
        click_content(page,nid)
    expect(dialog).to_have_attribute('data-generation-node', nid)
    expect(dialog.get_by_role('textbox', name='生成提示词')).to_be_visible()
    expect(dialog).to_have_attribute('aria-busy', 'false')
    editor=dialog.get_by_role('textbox', name='生成提示词')
    editor.focus()
    return dialog, editor


def save_outside(page, expected_command='generation.save'):
    if expected_command=='generation.save' and panel(page).get_attribute('data-status') not in {'dirty','error'}:
        expected_command=None
    if expected_command:
        with page.expect_response(lambda response: response.url.endswith('/api/v1/commands') and
                                  response.request.post_data_json.get('command') == expected_command):
            page.mouse.click(1450, 870)
    else:
        page.mouse.click(1450, 870)
    expect(panel(page)).to_have_count(0)
    settle(page)


def test_prompt_position_zoom_assistant_escape_and_text_body_separation():
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        nid = create(client, pid, 'text', 550, 150)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                initial = client.snapshot(pid)
                dialog, editor = open_panel(page, nid)
                expect(dialog.get_by_role('button', name='生成', exact=True)).to_be_disabled()
                assert client.snapshot(pid) == initial
                editor.fill('镜头意图\n第二行 @普通文字')
                expect(dialog).to_have_attribute('data-status', 'dirty')
                # UI zoom changes preserve input and use canvas scale in both modes.
                zoom = page.get_by_role('combobox', name='当前缩放比例', exact=True)
                zoom.select_option('50')
                expect(dialog).to_have_attribute('data-canvas-zoom', '0.5')
                assert abs(dialog.bounding_box()['width']-360) < 1
                zoom.select_option('100')
                page.get_by_role('button', name='与 AI 对话', exact=True).click()
                # Opening the assistant is an outside action and saves the current edit.
                expect(dialog).to_have_count(0)
                settle(page)
                dialog, editor = open_panel(page, nid)
                expect(editor).to_have_text('镜头意图\n第二行 @普通文字')
                dialog.get_by_role('button', name='放大生成面板').click()
                expect(dialog).to_have_class('generation-panel is-expanded')
                assistant = page.locator('.assistant-panel.is-open')
                expect(assistant).to_be_visible()
                page.wait_for_function('()=>Number(getComputedStyle(document.querySelector(".assistant-panel.is-open")).opacity)>.99')
                for percent in ['50', '100', '200', '100']:
                    zoom.select_option(percent)
                    expect(dialog).to_have_attribute('data-canvas-zoom', str(int(percent)/100).removesuffix('.0'))
                    box = dialog.bounding_box()
                    canvas = page.get_by_test_id('workspace-canvas').bounding_box()
                    assert abs(box['x']+box['width']/2-(canvas['x']+assistant.bounding_box()['x'])/2) < 1
                    assert abs(box['y']+box['height']/2-canvas['y']-canvas['height']/2) < 1
                output = ROOT/'.local/generation-panel'
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output/'expanded-assistant.png'))
                dialog.get_by_role('button', name='添加生成参考').click()
                expect(page.get_by_role('dialog', name='选择生成参考', exact=True)).to_be_visible()
                page.keyboard.press('Escape')
                expect(page.get_by_role('dialog', name='选择生成参考', exact=True)).to_have_count(0)
                expect(dialog).to_have_class('generation-panel is-expanded')
                editor.focus()
                editor.dispatch_event('keydown', {'key': 'Escape', 'code': 'Escape', 'isComposing': True})
                expect(dialog).to_have_class('generation-panel is-expanded')
                page.keyboard.press('Escape')
                expect(dialog).to_have_class('generation-panel')
                page.keyboard.press('Escape')
                expect(dialog).to_have_count(0)
                dialog, editor = open_panel(page, nid)
                editor.fill('正文前的新提示词')
                card = page.get_by_test_id('canvas-node-'+nid)
                card.locator('.node-content').dblclick(position={'x': 40, 'y': 40})
                body = card.get_by_role('textbox', name='正文编辑')
                expect(body).to_be_visible()
                expect(dialog).to_have_count(0)
                body.fill('独立的正式正文')
                save_outside(page, 'node.save_text')
                expect(body).to_have_count(0)
                value = configuration(client, pid, nid)
                assert value['spec']['promptParts'] == [{'type': 'text', 'text': '正文前的新提示词'}]
                assert len(client.snapshot(pid)['resultVersions']) == 1
                page.reload()
                settle(page)
                dialog, editor = open_panel(page, nid)
                expect(editor).to_have_text('正文前的新提示词')
                if assistant.count():
                    page.get_by_role('button',name='关闭AI 助手',exact=True).click()
                    expect(dialog).to_have_count(0)
                    dialog,editor=open_panel(page,nid)
                dialog.get_by_role('button', name='放大生成面板').click()
                zoom.select_option('400')
                # Narrow-window expanded sizing remains bounded with the assistant closed.
                page.set_viewport_size({'width':640,'height':480})
                expect(dialog).to_have_attribute('data-canvas-zoom', '4')
                page.wait_for_function('''()=>{const box=document.querySelector('.generation-panel')?.getBoundingClientRect();
                    return box&&box.right<=innerWidth-15&&box.bottom<=innerHeight-15}''')
                box = dialog.bounding_box()
                assert box['x'] >= 15 and box['y'] >= 15 and box['x']+box['width'] <= 625 and box['y']+box['height'] <= 465
                assert dialog.evaluate('el=>el.scrollHeight>el.clientHeight')
                dialog.evaluate('el=>el.scrollTop=el.scrollHeight')
                send = dialog.get_by_role('button', name='生成', exact=True).bounding_box()
                assert send['y']+send['height'] <= 465
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_conflicted_draft_survives_project_switch_and_confirmed_save_survives_host_restart():
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        name = client.snapshot(pid)['project']['name']
        nid = create(client, pid, 'image', 550, 150)
        other = command(client, None, 'project.create', {'name':'另一个画布'})['projectId']
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                dialog, editor = open_panel(page, nid)
                editor.fill('跨画布保留的提示词')
                base = configuration(client, pid, nid)
                assert command(client, pid, 'generation.save', {'nodeId':nid,'specId':None,
                    'promptParts':[{'type':'text','text':'外部的配置'}],'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},
                    base['expectedVersions'])['outcome'] == 'applied'
                expect(dialog).to_have_attribute('data-status', 'conflict')
                page.get_by_role('button', name='画布菜单', exact=True).click()
                page.get_by_role('menuitemradio', name='另一个画布', exact=True).click()
                expect(page.get_by_test_id('canvas-node-'+nid)).to_have_count(0)
                settle(page)
                assert configuration(client, pid, nid)['spec']['promptParts'] == [{'type':'text','text':'外部的配置'}]
                page.get_by_role('button', name='画布菜单', exact=True).click()
                page.get_by_role('menuitemradio', name=name, exact=True).click()
                settle(page)
                dialog, editor = open_panel(page, nid)
                expect(editor).to_have_text('跨画布保留的提示词')
                expect(dialog).to_have_attribute('data-status', 'conflict')
                dialog.get_by_role('button', name='保留草稿并更新基线').click()
                expect(dialog).to_have_attribute('data-status', 'dirty')
                save_outside(page)
                saved = client.snapshot(pid)
                assert saved['nodes'][0]['binding']['role'] == 'empty'
                host.stop(timeout=20)
                host.start(web_directory=WEB_DIRECTORY, timeout=30)
                client = LocalClient()
                from opendirector_connection.discovery import discover, request_json
                page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion':1})['url'])
                settle(page)
                dialog, editor = open_panel(page, nid)
                expect(editor).to_have_text('跨画布保留的提示词')
                expect(dialog).to_have_attribute('data-status', 'saved')
                assert client.snapshot(pid) == saved
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_picker_at_reuse_chip_deletion_graph_add_remove_automatic_order_and_self():
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        source = create(client, pid, 'text', 150, 150)
        target = create(client, pid, 'image', 850, 150)
        video = create(client, pid, 'video', 120, 600)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                dialog, editor = open_panel(page, target)
                editor.fill('前后')
                editor.press('Home')
                editor.press('ArrowRight')
                editor.press('@')
                picker = page.get_by_role('dialog', name='选择生成参考', exact=True)
                expect(picker.get_by_role('option')).to_have_count(3)  # All participants, including video -> image and empty self.
                expect(picker.get_by_role('button', name='视频', exact=True)).to_be_enabled()
                expect(picker.get_by_role('button', name='音频', exact=True)).to_be_enabled()
                picker.press('ArrowRight')
                expect(picker.get_by_role('button', name='图片', exact=True)).to_have_attribute('aria-pressed', 'true')
                expect(picker.get_by_role('option', name='image（自身）')).to_be_visible()  # Empty content is still legal.
                picker.get_by_role('button', name='视频', exact=True).click()
                expect(picker.get_by_role('option', name='video')).to_be_visible()
                picker.press('ArrowRight')
                expect(picker.get_by_role('button', name='音频', exact=True)).to_have_attribute('aria-pressed', 'true')
                expect(picker.get_by_role('option')).to_have_count(0)
                picker.press('ArrowRight')
                expect(picker.get_by_role('button', name='文本', exact=True)).to_have_attribute('aria-pressed', 'true')
                picker.press('ArrowRight')
                expect(picker.get_by_role('button', name='动效', exact=True)).to_have_attribute('aria-pressed', 'true')
                expect(picker.get_by_role('option')).to_have_count(0)
                picker.press('ArrowRight')
                expect(picker.get_by_role('button', name='全部', exact=True)).to_have_attribute('aria-pressed', 'true')
                picker.press('ArrowLeft')
                expect(picker.get_by_role('button', name='动效', exact=True)).to_have_attribute('aria-pressed', 'true')
                picker.press('ArrowLeft')
                expect(picker.get_by_role('button', name='文本', exact=True)).to_have_attribute('aria-pressed', 'true')
                picker.get_by_role('button', name='图片', exact=True).focus()
                page.keyboard.press('Tab')
                expect(picker.get_by_role('button', name='视频', exact=True)).to_be_focused()
                page.keyboard.press('Shift+Tab')
                expect(picker.get_by_role('button', name='图片', exact=True)).to_be_focused()
                picker.get_by_role('button', name='文本', exact=True).click()
                picker.get_by_role('option', name='text').click()
                expect(dialog.locator('.prompt-reference')).to_have_count(1)
                expect(editor).to_have_text('前text后')
                assert len(client.snapshot(pid)['references']) == 1
                dialog.get_by_role('button', name='添加生成参考').click()
                picker.get_by_role('option', name='text').click()
                expect(dialog.locator('.prompt-reference')).to_have_count(2)
                assert len(client.snapshot(pid)['references']) == 1
                expect(dialog.locator('.generation-reference')).to_have_count(1)
                # Chip-only deletion retains the reference strip and graph edge.
                editor.press('Backspace')
                expect(dialog.locator('.prompt-reference')).to_have_count(1)
                assert len(client.snapshot(pid)['references']) == 1
                dialog.get_by_role('button', name='添加生成参考').click()
                picker.get_by_role('option', name='image（自身）').click()
                expect(dialog.locator('.generation-reference')).to_have_count(2)
                refs = client.snapshot(pid)['references']
                self_ref = next(r for r in refs if r['sourceNodeId'] == target)
                expect(page.get_by_test_id('reference-edge-'+self_ref['id'])).to_be_visible()
                # Thumbnail removal removes all its chips, never the source node.
                thumb = dialog.locator('.generation-reference').filter(has=page.get_by_role('button', name='引用 text', exact=True))
                thumb.hover()
                thumb.get_by_role('button', name='移除参考 text', exact=True).click()
                expect(dialog.locator('.generation-reference')).to_have_count(1)
                expect(editor).not_to_contain_text('text')
                assert len(client.snapshot(pid)['nodes']) == 3
                # A canvas connection into an already-dirty target appends at its remembered caret.
                begin(page, source, 'out')
                page.mouse.move(*center(page.get_by_test_id('canvas-node-'+target).locator('.node-content')), steps=12)
                page.mouse.up()
                expect(dialog.locator('.generation-reference')).to_have_count(2)
                expect(editor).to_contain_text('text')
                assert editor.text_content().startswith('前') and editor.text_content().endswith('后')
                # References keep addition order; removing and re-adding appends without movement controls.
                thumb = dialog.locator('.generation-reference').filter(has=page.get_by_role('button', name='引用 text', exact=True))
                thumb.hover()
                expect(dialog.get_by_role('button', name=re.compile('前移参考|后移参考'))).to_have_count(0)
                ordered = sorted(client.snapshot(pid)['references'], key=lambda r:r['order'])
                assert [ref['sourceNodeId'] for ref in ordered] == [target, source]
                assert [ref['order'] for ref in ordered] == [1, 2]
                expect(dialog.locator('.generation-reference').first).to_have_attribute('data-reference', self_ref['id'])
                expect(thumb.get_by_role('button', name='禁用', exact=True)).to_have_count(0)
                expect(thumb.get_by_role('button', name='启用', exact=True)).to_have_count(0)
                thumb.get_by_role('button', name='移除参考 text', exact=True).click()
                expect(thumb).to_have_count(0)
                expect(editor).not_to_contain_text('text')
                dialog.get_by_role('button', name='添加生成参考').click()
                picker.get_by_role('option', name='text').click()
                expect(thumb).to_have_class('generation-reference')
                expect(editor).to_contain_text('text')
                save_outside(page)
                value = configuration(client, pid, target)
                assert value['spec']['promptParts'][0]['text'] == '前'
                assert len(value['references']) == 2 and len([p for p in value['spec']['promptParts'] if p['type']=='reference']) == 2
                assert [ref['sourceNodeId'] for ref in value['references']] == [target, source]
                before_refs = value['references']
                page.reload()
                settle(page)
                # CLI removal cleans the open local dirty draft but requires explicit baseline resolution.
                dialog, editor = open_panel(page, target)
                assert configuration(client, pid, target)['references'] == before_refs
                assert dialog.locator('.generation-reference').evaluate_all('items=>items.map(item=>item.dataset.reference)') == [ref['id'] for ref in before_refs]
                editor.press('End')
                editor.press('!')
                expect(editor).to_contain_text('!')
                ref = next(r for r in value['references'] if r['sourceNodeId'] == source)
                cli('command', 'submit', '--file', '-', payload=envelope(pid, 'reference.remove', {'referenceId':ref['id']},
                    [*value['expectedVersions'], {'objectType':'reference','id':ref['id'],'revision':ref['revision']}]))
                expect(dialog.locator('.generation-reference')).to_have_count(1)
                expect(editor).not_to_contain_text('text')
                expect(dialog).to_have_attribute('data-status', 'conflict')
                expect(editor).to_contain_text('!')
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_conflict_draft_reload_explicit_rebase_unknown_receipt_and_real_cli_handoff(tmp_path):
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        nid = create(client, pid, 'text', 550, 150)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                dialog, editor = open_panel(page, nid)
                editor.fill('本机未保存草稿')
                base = configuration(client, pid, nid)
                external = envelope(pid, 'generation.save', {'nodeId':nid,'specId':None,'promptParts':[{'type':'text','text':'CLI 的新配置'}],
                    'modelBinding':None,'parameterSchemaKey':None,'parameters':{}}, base['expectedVersions'])
                assert cli('command', 'submit', '--file', '-', payload=external)['outcome'] == 'applied'
                expect(dialog).to_have_attribute('data-status', 'conflict')
                expect(editor).to_have_text('本机未保存草稿')
                save_outside(page, None)
                page.reload()
                settle(page)
                dialog, editor = open_panel(page, nid)
                expect(editor).to_have_text('本机未保存草稿')
                expect(dialog).to_have_attribute('data-status', 'conflict')
                dialog.get_by_role('button', name='保留草稿并更新基线').click()
                expect(dialog).to_have_attribute('data-status', 'dirty')
                save_outside(page)
                assert query(pid, 'generation.get', {'nodeId':nid})['spec']['promptParts'] == [{'type':'text','text':'本机未保存草稿'}]
                dialog, editor = open_panel(page, nid)
                editor.fill('丢失响应仍只保存一次')
                originals = []
                def lose(route):
                    data = route.request.post_data_json
                    if data['command'] == 'generation.save':
                        originals.append(data)
                        route.fetch()
                        route.abort('failed')
                    else:
                        route.continue_()
                page.route('**/api/v1/commands', lose)
                page.mouse.click(1450, 870)
                expect(dialog).to_have_count(0)
                expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
                page.unroute('**/api/v1/commands', lose)
                assert len(originals) == 1
                page.reload()
                page.wait_for_function('()=>!!document.querySelector(".canvas-surface")')
                dialog, editor = open_panel(page, nid)
                expect(dialog).to_have_attribute('data-status', 'unknown')
                expect(editor).to_have_text('丢失响应仍只保存一次')
                dialog.get_by_role('button', name='核对原操作', exact=True).click()
                expect(dialog).to_have_attribute('data-status', 'saved')
                original = originals[0]
                path = tmp_path/'original-generation-panel-request.json'
                path.write_text(json.dumps(original, ensure_ascii=False), encoding='utf-8')
                found = cli('operation', 'get', original['operationId'], '--project', pid)['receipt']
                assert cli('command', 'retry', '--file', str(path)) == found
                assert configuration(client, pid, nid)['spec']['promptParts'] == original['payload']['promptParts']
                assert client.snapshot(pid)['resultVersions'] == client.snapshot(pid)['assets'] == []
                # Node and material guards are reflected in the editor without losing config.
                latest = node(client, pid, nid)
                assert command(client, pid, 'node.set_lock', {'nodeId':nid,'locked':True}, [version(latest)])['outcome'] == 'applied'
                expect(editor).to_have_attribute('contenteditable', 'false')
                expect(dialog.get_by_role('button', name='添加生成参考')).to_be_disabled()
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_closed_target_connection_atomic_chip_drag_plain_paste_and_model_popover():
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        source = create(client, pid, 'text', 150, 150)
        target = create(client, pid, 'video', 850, 150)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                with page.expect_response(lambda response: response.url.endswith('/api/v1/commands') and
                                          response.request.post_data_json['command'] == 'reference.add'):
                    begin(page, source, 'out')
                    page.mouse.move(*center(page.get_by_test_id('canvas-node-'+target).locator('.node-content')), steps=12)
                    page.mouse.up()
                settle(page)
                expect(panel(page)).to_have_count(0)
                assert configuration(client, pid, target)['spec']['promptParts'][0]['type'] == 'reference'
                dialog, editor = open_panel(page, target)
                editor.press('End')
                editor.press_sequentially(' 后缀')
                chip = editor.locator('.prompt-reference')
                expect(chip).to_have_count(1)
                chip.drag_to(editor, target_position={'x':260,'y':12})
                expect(editor).to_have_text(' 后缀text')
                editor.press('End')
                editor.evaluate('''el=>{const data=new DataTransfer();data.setData('text/plain',' @text <img src=x>');
                    el.dispatchEvent(new ClipboardEvent('paste',{bubbles:true,cancelable:true,clipboardData:data}))}''')
                expect(editor).to_have_text(' 后缀text @text <img src=x>')
                expect(chip).to_have_count(1)
                expect(editor.locator('img')).to_have_count(0)
                assert len(client.snapshot(pid)['references']) == 1
                before = client.snapshot(pid)
                dialog.get_by_role('button', name='生成模型', exact=True).click()
                expect(dialog.locator('.generation-model-popover')).to_contain_text('尚未配置模型')
                assert client.snapshot(pid) == before
                page.keyboard.press('Escape')
                expect(dialog.locator('.generation-model-popover')).to_have_count(0)
                save_outside(page)
                value = configuration(client, pid, target)
                assert len([part for part in value['spec']['promptParts'] if part['type']=='reference']) == 1
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_picker_legal_empty_categories_remain_selectable_for_text_video_and_audio():
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        # The wider 16:9 empty video must not cover the audio target's click area.
        positions=[(150,150),(650,150),(150,650)]
        targets = [create(client, pid, kind, *position) for kind,position in zip(['text', 'video', 'audio'],positions)]
        initial = client.snapshot(pid)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                for target in targets:
                    dialog, editor = open_panel(page, target)
                    dialog.get_by_role('button', name='添加生成参考').click()
                    picker = page.get_by_role('dialog', name='选择生成参考', exact=True)
                    expect(picker.get_by_role('option')).to_have_count(3)
                    for label in ['全部', '图片', '视频', '音频', '文本']:
                        expect(picker.get_by_role('button', name=label, exact=True)).to_be_enabled()
                    picker.press('ArrowRight')
                    expect(picker.get_by_role('button', name='图片', exact=True)).to_have_attribute('aria-pressed', 'true')
                    expect(picker.get_by_text('暂无此类型节点', exact=True)).to_be_visible()
                    expect(picker.get_by_role('option')).to_have_count(0)
                    picker.press('ArrowRight')
                    expect(picker.get_by_role('button', name='视频', exact=True)).to_have_attribute('aria-pressed', 'true')
                    expect(picker.get_by_role('option')).to_have_count(1)
                    page.keyboard.press('Escape')
                    expect(picker).to_have_count(0)
                    page.keyboard.press('Escape')
                    expect(dialog).to_have_count(0)
                assert client.snapshot(pid) == initial
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def test_material_click_and_external_picker_layout_keyboard_zoom_and_outside_save():
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        material = create(client, pid, 'image', 150, 150)
        target = create(client, pid, 'text', 900, 150)
        for index, kind in enumerate(['video', 'audio', 'text']):
            create(client, pid, kind, 1750+index*350, 150)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors, requests = [], []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.on('request', lambda request: requests.append(request.post_data_json)
                    if request.url.endswith(('/api/v1/query', '/api/v1/commands')) else None)
            try:
                card = page.get_by_test_id('canvas-node-'+material)
                upload(page, card, {'name':'reference.png','mimeType':'image/png','buffer':png(600,400)})
                expect(card.locator('img.node-media')).to_be_visible()
                settle(page)
                assert node(client, pid, material)['binding']['role'] == 'material'
                # Selecting the still-empty node to access Upload may read generation config.
                # From this point the node is material and must not read it again.
                requests.clear()
                card.locator('.node-content').click(position={'x':30,'y':30})
                expect(card).to_have_class(re.compile('.*is-selected.*'))
                expect(panel(page)).to_have_count(0)
                assert not any(item.get('query') == 'generation.get' and item['payload']['nodeId'] == material for item in requests)

                dialog, editor = open_panel(page, target)
                expect(dialog.get_by_role('button', name='关闭生成面板', exact=True)).to_have_count(0)
                editor.fill('左右')
                editor.press('Home')
                editor.press('ArrowRight')
                dialog.get_by_role('button', name='添加生成参考').click()
                picker = page.get_by_role('dialog', name='选择生成参考', exact=True)
                expect(picker).to_be_visible()
                expect(picker.locator('input')).to_have_count(0)
                expect(picker.get_by_role('option')).to_have_count(5)
                assert not dialog.evaluate('(element,selector)=>element.contains(document.querySelector(selector))', '.generation-picker')
                box, parent = picker.bounding_box(), dialog.bounding_box()
                assert abs(box['width']-460) < 1 and abs(box['height']-420) < 1
                assert abs(box['x']-parent['x']) < 1 and box['y']+box['height'] <= parent['y']-11
                assert picker.locator('.generation-picker-list').evaluate('element=>element.scrollHeight>element.clientHeight')
                assert not any(item.get('command') == 'generation.save' for item in requests)
                zoom = page.get_by_role('combobox', name='当前缩放比例', exact=True)
                zoom.select_option('50')
                expect(picker).to_have_attribute('data-canvas-zoom', '0.5')
                assert abs(picker.bounding_box()['width']-230) < 1
                zoom.select_option('100')
                expect(picker).to_have_attribute('data-canvas-zoom', '1')
                picker.get_by_role('button', name='全部', exact=True).focus()
                page.keyboard.press('ArrowLeft')
                expect(picker.get_by_role('button', name='动效', exact=True)).to_have_attribute('aria-pressed', 'true')
                expect(picker.get_by_role('option')).to_have_count(0)
                page.keyboard.press('ArrowLeft')
                expect(picker.get_by_role('button', name='文本', exact=True)).to_have_attribute('aria-pressed', 'true')
                expect(picker.get_by_role('option')).to_have_count(2)
                page.keyboard.press('ArrowRight')
                expect(picker.get_by_role('button', name='动效', exact=True)).to_have_attribute('aria-pressed', 'true')
                page.keyboard.press('ArrowRight')
                expect(picker.get_by_role('button', name='全部', exact=True)).to_have_attribute('aria-pressed', 'true')
                expect(picker.get_by_role('option')).to_have_count(5)
                page.keyboard.press('ArrowRight')
                expect(picker.get_by_role('button', name='图片', exact=True)).to_have_attribute('aria-pressed', 'true')
                expect(picker.get_by_role('option')).to_have_count(1)
                expect(picker).to_be_focused()
                expect(editor).to_have_text('左右')
                expect(dialog).to_have_attribute('data-status', 'dirty')
                assert not any(item.get('command') == 'generation.save' for item in requests)
                picker.press('ArrowDown')
                page.keyboard.press('Enter')
                expect(picker).to_have_count(0)
                expect(editor).to_have_text('左image右')
                expect(editor).to_have_attribute('contenteditable', 'true')
                expect(editor).to_be_focused()
                expect(dialog).to_be_visible()
                assert len(client.snapshot(pid)['references']) == 1
                # Both remaining triggers share the external popup; cancelling preserves the literal @.
                editor.press('@')
                expect(picker).to_be_visible()
                expect(editor).to_be_focused()
                expect(editor).to_have_text('左image@右')
                page.keyboard.press('Escape')
                expect(picker).to_have_count(0)
                expect(dialog).to_be_visible()
                expect(dialog.get_by_role('button', name='插入参考', exact=True)).to_have_count(0)
                dialog.get_by_role('button', name='添加生成参考', exact=True).click()
                expect(picker).to_be_visible()
                expect(picker.get_by_role('option')).to_have_count(5)
                output = ROOT/'.local/generation-panel'
                output.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(output/'external-reference-picker.png'))
                picker.get_by_role('button', name='关闭参考选择', exact=True).click()
                with page.expect_response(lambda response: response.url.endswith('/api/v1/commands') and
                                          response.request.post_data_json['command'] == 'generation.save'):
                    card.locator('.node-content').click(position={'x':30,'y':30})
                expect(dialog).to_have_count(0)
                settle(page)
                saved = configuration(client, pid, target)
                assert saved['spec']['promptParts'][0] == {'type':'text','text':'左'}
                assert saved['spec']['promptParts'][-1] == {'type':'text','text':'@右'}
                card.locator('.node-content').click(position={'x':30,'y':30})
                expect(panel(page)).to_have_count(0)
                assert not any(item.get('query') == 'generation.get' and item['payload']['nodeId'] == material for item in requests)
                assert errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)
