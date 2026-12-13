"""Visible mention input and atomic thumbnail tokens through the real workbench."""
import re
import struct
import zlib

import pytest
from playwright.sync_api import expect, sync_playwright

from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from .test_generation_panel import configuration, open_panel, save_outside, WEB_DIRECTORY
from .test_node_content import ROOT, command, node, opened, png, settle, upload, version
from .test_reference_content_handoff import cli, envelope, query


@pytest.fixture
def workbench():
    host = HostControl()
    host.start(web_directory=WEB_DIRECTORY, timeout=30)
    try:
        client = LocalClient()
        pid = client.enter_workspace()['workspace']['projectId']
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='chromium', chromium_sandbox=True)
            page = opened(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            try:
                yield client, pid, page, errors
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)


def create(client, pid, kind, title, x, y=150):
    out = command(client, pid, 'node.create', {'kind':kind, 'title':title, 'position':{'x':x,'y':y}})
    assert out['outcome'] == 'applied'
    return out['location']['nodeId']


def choose(page, dialog, name):
    dialog.get_by_role('button', name='添加生成参考', exact=True).click()
    page.get_by_role('dialog', name='选择生成参考').get_by_role('option', name=name).click()
    editor = dialog.get_by_role('textbox', name='生成提示词')
    expect(editor).to_have_attribute('contenteditable', 'true')
    expect(editor).to_be_focused()


def transparent_png(width=24, height=24):
    def chunk(kind, data):
        value = kind+data
        return struct.pack('!I', len(data))+value+struct.pack('!I', zlib.crc32(value))
    # Real RGBA pixels: the left half is transparent, the right half is opaque.
    row = b'\0'+b'\x70\x50\xa0\0'*(width//2)+b'\x70\x50\xa0\xff'*(width-width//2)
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR', struct.pack('!2I5B', width,height,8,6,0,0,0))
            +chunk(b'IDAT', zlib.compress(row*height))+chunk(b'IEND', b''))


def test_visible_at_caret_reentry_escape_keyboard_reuse_and_button_insertion(workbench):
    client, pid, page, errors = workbench
    source = create(client, pid, 'text', '参考文本', 150)
    target = create(client, pid, 'image', '目标图片', 850)
    settle(page)
    dialog, editor = open_panel(page, target)
    expect(dialog.get_by_role('button', name='插入参考', exact=True)).to_have_count(0)
    editor.fill('前后')
    editor.press('Home')
    editor.press('ArrowRight')
    editor.press('@')
    picker = page.get_by_role('dialog', name='选择生成参考')
    expect(picker).to_be_visible()
    expect(editor).to_have_text('前@后')
    expect(editor).to_be_focused()
    page.keyboard.press('Escape')
    editor.press('ArrowLeft')
    expect(picker).to_have_count(0)
    editor.press('ArrowRight')
    expect(picker).to_be_visible()
    page.keyboard.press('Escape')
    expect(picker).to_have_count(0)
    expect(editor).to_be_focused()
    editor.dispatch_event('pointerup')  # A repeated caret notification must not undo explicit dismissal.
    expect(picker).to_have_count(0)
    editor.press('Home')
    box = editor.evaluate('''el=>{const range=document.createRange();range.setStart(el.firstChild,1);range.setEnd(el.firstChild,2);
        const r=range.getBoundingClientRect();return {x:r.right-.2,y:r.top+r.height/2}}''')
    page.mouse.click(box['x'],box['y'])
    expect(picker).to_be_visible()
    expect(editor).to_be_focused()
    page.keyboard.press('Escape')
    editor.press('ArrowLeft')
    editor.press('ArrowRight')
    expect(picker).to_be_visible()
    page.keyboard.press('ArrowDown')
    expect(editor).to_be_focused()
    expect(picker.get_by_role('option')).to_have_count(2)
    page.keyboard.press('ArrowRight')
    page.keyboard.press('ArrowRight')  # All four categories participate, including empty ones.
    page.keyboard.press('ArrowRight')
    page.keyboard.press('ArrowRight')
    expect(picker.get_by_role('button', name='文本', exact=True)).to_have_attribute('aria-pressed', 'true')
    page.keyboard.press('Enter')
    expect(editor).to_have_text('前参考文本后')
    expect(editor).to_have_attribute('contenteditable', 'true')
    expect(editor).to_be_focused()
    assert len(configuration(client, pid, target)['references']) == 1
    editor.press('@')
    expect(editor).to_have_text('前参考文本@后')
    picker.get_by_role('option', name='参考文本').click()
    expect(editor.locator('.prompt-reference')).to_have_count(2)
    expect(editor).to_have_text('前参考文本参考文本后')
    assert len(client.snapshot(pid)['references']) == 1
    expect(editor).to_be_focused()
    editor.press('@')
    expect(editor).to_have_text('前参考文本参考文本@后')
    choose(page, dialog, '参考文本')  # Explicit + inserts normally, leaving this literal @ intact.
    expect(editor).to_have_text('前参考文本参考文本@参考文本后')
    assert len(client.snapshot(pid)['references']) == 1
    save_outside(page)
    saved = configuration(client, pid, target)['spec']['promptParts']
    assert [part['text'] for part in saved if part['type'] == 'text'] == ['前', '@', '后']
    page.reload()
    settle(page)
    dialog, editor = open_panel(page, target)
    expect(editor.locator('.prompt-reference')).to_have_count(3)
    expect(editor).to_have_text('前参考文本参考文本@参考文本后')
    editor.fill('')
    editor.dispatch_event('compositionstart', {'data':''})
    editor.press('@')
    expect(editor).to_have_text('@')
    expect(picker).to_have_count(0)
    editor.dispatch_event('compositionend', {'data':'@'})
    expect(picker).to_be_visible()
    editor.press('Backspace')
    expect(editor).to_have_text('')
    expect(picker).to_have_count(0)
    editor.press('@')
    editor.press_sequentially('普通文字')
    expect(picker).to_have_count(0)
    expect(editor).to_have_text('@普通文字')
    for _ in range(4):
        editor.press('ArrowLeft')
    expect(picker).to_be_visible()  # Backwards from ordinary text to the existing @.
    page.keyboard.press('Escape')
    save_outside(page)
    assert configuration(client, pid, target)['spec']['promptParts'] == [{'type':'text','text':'@普通文字'}]
    assert configuration(client, pid, target)['references'][0]['sourceNodeId'] == source
    assert errors == []


def test_thumbnail_tokens_follow_current_content_rename_fallback_copy_and_readonly(workbench):
    client, pid, page, errors = workbench
    image = create(client, pid, 'image', '图片参考', 150)
    target = create(client, pid, 'text', '提示词目标', 900)
    video = create(client, pid, 'video', '视频参考', 150, 600)
    audio = create(client, pid, 'audio', '音频参考', 550, 600)
    settle(page)
    card = page.get_by_test_id('canvas-node-'+image)
    upload(page, card, {'name':'one.png','mimeType':'image/png','buffer':png(16,16)})
    expect(card.locator('img.node-media')).to_be_visible()
    settle(page)
    first = node(client, pid, image)['currentResultVersionId']
    first_asset = next(result['asset']['assetId'] for result in client.snapshot(pid)['resultVersions'] if result['id'] == first)
    upload(page, card, {'name':'two.png','mimeType':'image/png','buffer':transparent_png()})
    expect(card.locator('.node-history-trigger')).to_have_text('2')
    settle(page)
    second = node(client, pid, image)['currentResultVersionId']
    dialog, editor = open_panel(page, target)
    editor.fill('左右')
    editor.press('Home')
    editor.press('ArrowRight')
    choose(page, dialog, '图片参考')
    chip = editor.locator('.prompt-reference').first
    expect(chip).to_have_text('图片参考')
    expect(chip).to_have_attribute('contenteditable', 'false')
    expect(chip).to_have_attribute('draggable', 'true')
    expect(chip.locator('img')).to_have_attribute('draggable', 'false')
    page.wait_for_function('()=>document.querySelector(".prompt-reference img")?.naturalWidth>0')
    expect(chip.locator('.icon')).to_be_hidden()
    expect(chip.locator('img')).to_be_visible()
    editor.press('Backspace')
    expect(editor.locator('.prompt-reference')).to_have_count(0)
    expect(editor).to_have_text('左右')
    assert len(client.snapshot(pid)['references']) == 1
    choose(page, dialog, '图片参考')
    expect(editor).to_have_text('左图片参考右')
    editor.press('Control+A')
    plain = editor.evaluate('''el=>{const data=new DataTransfer();el.dispatchEvent(new ClipboardEvent('copy',
        {bubbles:true,cancelable:true,clipboardData:data}));return data.getData('text/plain')}''')
    assert plain == '左图片参考右'
    editor.press('End')
    before = configuration(client, pid, target)['spec']
    title = '已改名的图片参考'+'长名称'*10
    command(client, pid, 'node.rename', {'nodeId':image,'title':title}, [version(node(client,pid,image))])
    expect(chip).to_have_text(title)
    expect(chip).to_have_attribute('title', title)
    assert chip.locator('.prompt-reference-name').evaluate('el=>el.scrollWidth>el.clientWidth')
    assert configuration(client, pid, target)['spec'] == before

    # Only the image request is failed; the immutable asset and current result stay valid.
    pattern = '**/assets/'+first_asset+'/thumbnail'
    page.route(pattern, lambda route: route.fulfill(status=404, body='unavailable'))
    command(client, pid, 'node.select_result', {'nodeId':image,'resultVersionId':first}, [version(node(client,pid,image))])
    expect(chip.locator('img')).to_have_count(0)
    expect(chip.locator('.icon')).to_be_visible()
    expect(chip.locator('use')).to_have_attribute('href', re.compile('.*-image$'))
    assert configuration(client, pid, target)['spec'] == before
    page.unroute(pattern)
    second_asset = next(result['asset']['assetId'] for result in client.snapshot(pid)['resultVersions'] if result['id'] == second)
    pending = []
    second_pattern = '**/assets/'+second_asset+'/thumbnail'
    page.route(second_pattern, lambda route: pending.append(route))
    command(client, pid, 'node.select_result', {'nodeId':image,'resultVersionId':second}, [version(node(client,pid,image))])
    expect(chip.locator('img')).to_have_attribute('src', re.compile('/assets/'+second_asset+'/thumbnail$'))
    expect(chip.locator('.icon')).to_be_visible()
    expect(chip.locator('img')).to_be_hidden()
    assert pending
    for route in pending:
        route.fulfill(status=200, content_type='image/png', body=transparent_png())
    page.unroute(second_pattern)
    page.wait_for_function('()=>document.querySelector(".prompt-reference img")?.naturalWidth>0')
    expect(chip.locator('.icon')).to_be_hidden()
    expect(chip.locator('img')).to_be_visible()
    assert configuration(client, pid, target)['spec'] == before
    for name, kind in [('视频参考','video'),('音频参考','audio'),('提示词目标（自身）','text')]:
        choose(page, dialog, name)
        expect(editor.locator('.prompt-reference').last.locator('use')).to_have_attribute('href', re.compile('.*-'+kind+'$'))
        expect(editor.locator('.prompt-reference').last.locator('.icon')).to_be_visible()
    assert len(client.snapshot(pid)['references']) == 4
    image_reference = next(ref['id'] for ref in client.snapshot(pid)['references'] if ref['sourceNodeId'] == image)
    chip.drag_to(editor, target_position={'x':650,'y':14})
    expect(editor.locator('.prompt-reference')).to_have_count(4)
    expect(editor.locator('.prompt-reference').last).to_have_attribute('data-prompt-reference', image_reference)
    assert len(client.snapshot(pid)['references']) == 4
    save_outside(page)
    config = configuration(client, pid, target)
    for part in config['spec']['promptParts']:
        assert set(part) == ({'type','referenceId'} if part['type'] == 'reference' else {'type','text'})
    command(client, pid, 'node.set_lock', {'nodeId':target,'locked':True}, [version(node(client,pid,target))])
    dialog, editor = open_panel(page, target)
    expect(editor).to_have_attribute('contenteditable', 'false')
    for token in editor.locator('.prompt-reference').all():
        expect(token).to_have_attribute('draggable', 'false')
    previous = editor.text_content()
    editor.press('@')
    expect(editor).to_have_text(previous)
    expect(page.get_by_role('dialog', name='选择生成参考')).to_have_count(0)
    output = ROOT/'.local/generation-panel'
    output.mkdir(parents=True,exist_ok=True)
    page.screenshot(path=str(output/'inline-reference-thumbnails.png'))
    page.set_viewport_size({'width':640,'height':480})
    page.get_by_role('combobox',name='当前缩放比例').select_option('400')
    expect(dialog).to_have_attribute('data-canvas-zoom','4')
    for token in editor.locator('.prompt-reference').all():
        assert token.bounding_box()['width'] <= editor.bounding_box()['width']+1
    assert errors == []


def test_mention_unknown_receipt_reload_and_rejected_add_preserve_text(workbench):
    client, pid, page, errors = workbench
    source = create(client, pid, 'text', '空白来源', 150)
    other = create(client, pid, 'text', '新来源', 150, 600)
    target = create(client, pid, 'image', '目标图片', 850)
    settle(page)
    dialog, editor = open_panel(page, target)
    editor.fill('前后')
    editor.press('Home')
    editor.press('ArrowRight')
    editor.press('@')
    originals = []
    def lose(route):
        data = route.request.post_data_json
        if data['command'] == 'reference.add':
            originals.append(data)
            route.fetch()
            route.abort('failed')
        else:
            route.continue_()
    page.route('**/api/v1/commands', lose)
    page.get_by_role('dialog', name='选择生成参考').get_by_role('option', name='空白来源').click()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    expect(editor).to_have_text('前@后')
    expect(editor.locator('.prompt-reference')).to_have_count(0)
    page.unroute('**/api/v1/commands', lose)
    assert len(originals) == 1
    original = originals[0]
    receipt = cli('operation','get',original['operationId'],'--project',pid)['receipt']
    assert cli('command','retry','--file','-',payload=original) == receipt
    assert len(client.snapshot(pid)['references']) == 1
    page.reload()
    expect(page.locator('.project-sync-status')).to_have_text('结果待核对')
    page.get_by_role('button', name='核对结果', exact=True).click()
    settle(page)
    dialog, editor = open_panel(page, target)
    expect(editor).to_have_text('前空白来源后')
    expect(editor.locator('.prompt-reference')).to_have_count(1)
    saved = client.snapshot(pid)
    assert cli('command','retry','--file','-',payload=original) == receipt
    assert client.snapshot(pid) == saved
    assert query(pid,'generation.get',{'nodeId':target})['spec']['promptParts'] == [
        {'type':'text','text':'前'},{'type':'reference','referenceId':saved['references'][0]['id']},{'type':'text','text':'后'}]
    editor.press('End')
    editor.press('@')
    failures = []
    def reject_stale(route):
        data = route.request.post_data_json
        if data['command'] == 'reference.add':
            failures.append(data)
            command(client,pid,'node.rename',{'nodeId':target,'title':'标题已变化'},[version(node(client,pid,target))])
        route.continue_()
    page.route('**/api/v1/commands', reject_stale)
    with page.expect_response(lambda response: response.url.endswith('/api/v1/commands') and
                              response.request.post_data_json['command'] == 'reference.add') as response:
        page.get_by_role('dialog',name='选择生成参考').get_by_role('option',name='新来源').click()
    expect(dialog).to_have_attribute('data-status','conflict')
    expect(editor).to_have_text('前空白来源后@')
    expect(editor.locator('.prompt-reference')).to_have_count(1)
    page.unroute('**/api/v1/commands', reject_stale)
    assert len(failures) == 1 and len(client.snapshot(pid)['references']) == 1
    assert response.value.json()['error']['code'] == 'VERSION_CONFLICT'
    page.reload()
    settle(page)
    dialog, editor = open_panel(page,target)
    expect(editor).to_have_text('前空白来源后@')
    expect(dialog).to_have_attribute('data-status','conflict')
    assert client.snapshot(pid)['assets'] == client.snapshot(pid)['jobs'] == []
    assert errors == []
