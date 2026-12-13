"""Enter confirms the reference picker without inserting a prompt newline."""
import pytest
from playwright.sync_api import expect

from .test_prompt_mentions import workbench, create
from .test_generation_panel import open_panel, save_outside, configuration
from .test_node_content import settle


def test_enter_from_editor_confirms_highlighted_new_and_existing_reference(workbench):
    client, pid, page, errors = workbench
    source = create(client, pid, 'image', '参考图片', 1100, 100)
    target = create(client, pid, 'text', '目标文本', 450, 100)
    settle(page)
    dialog, editor = open_panel(page, target)
    editor.fill('test')
    picker = page.get_by_role('dialog', name='选择生成参考')
    for count in [1, 2]:
        editor.press('@')
        option = picker.get_by_role('option', name='参考图片')
        option.hover()
        expect(option).to_have_attribute('aria-selected', 'true')
        expect(editor).to_be_focused()
        # IME confirmation must stay with the input method, including keyCode 229.
        for extra in [{'isComposing': True}, {'keyCode': 229}]:
            prevented = editor.evaluate('''(el,extra)=>{const event=new KeyboardEvent('keydown',
              {key:'Enter',bubbles:true,cancelable:true,...extra});el.dispatchEvent(event);return event.defaultPrevented}''', extra)
            assert not prevented
            expect(picker).to_be_visible()
        editor.press('Enter')
        expect(picker).to_have_count(0)
        expect(editor.locator('.prompt-reference')).to_have_count(count)
        expect(editor).to_have_text('test' + '参考图片' * count)
        expect(editor).to_be_focused()
        refs = client.snapshot(pid)['references']
        assert len(refs) == 1 and refs[0]['sourceNodeId'] == source
    # With no picker, Enter still inserts a real newline, which survives saving.
    editor.press('Enter')
    editor.press_sequentially('下一行')
    assert editor.text_content() == 'test参考图片参考图片\n下一行'
    save_outside(page)
    value = configuration(client, pid, target)
    ref = {'type': 'reference', 'referenceId': value['references'][0]['id']}
    assert value['spec']['promptParts'] == [
        {'type': 'text', 'text': 'test'}, ref, ref, {'type': 'text', 'text': '\n下一行'}]
    assert errors == []


@pytest.mark.parametrize('status', ['loading', 'empty', 'error'])
def test_enter_does_not_insert_newline_when_candidates_are_unavailable(workbench, status):
    client, pid, page, errors = workbench
    target = create(client, pid, 'text', '目标文本', 450, 100)
    settle(page)
    dialog, editor = open_panel(page, target)
    editor.fill('test')
    held = []

    def intercept(route):
        if route.request.post_data_json.get('query') != 'reference.candidates':
            route.continue_()
        elif status == 'loading':
            held.append(route)
        elif status == 'empty':
            response = route.fetch()
            value = response.json()
            value['nodeCandidates'] = []
            route.fulfill(response=response, json=value)
        else:
            route.abort('failed')

    page.route('**/api/v1/query', intercept)
    editor.press('@')
    picker = page.get_by_role('dialog', name='选择生成参考')
    expect(picker).to_be_visible()
    if status == 'loading':
        expect(picker.get_by_text('正在读取…', exact=True)).to_be_visible()
        assert held
    elif status == 'empty':
        expect(picker.get_by_text('暂无可用参考节点', exact=True)).to_be_visible()
    else:
        expect(picker.get_by_role('status')).to_be_visible()
    editor.press('Enter')
    expect(picker).to_be_visible()
    assert editor.text_content() == 'test@'
    expect(editor).to_be_focused()
    expect(editor.locator('.prompt-reference')).to_have_count(0)
    if status == 'loading':
        for route in held:
            route.continue_()
        expect(picker.get_by_role('option')).to_have_count(1)
    page.keyboard.press('Escape')
    editor.press('Enter')
    editor.press_sequentially('下一行')
    assert editor.text_content() == 'test@\n下一行'
    assert client.snapshot(pid)['references'] == [] and errors == []
