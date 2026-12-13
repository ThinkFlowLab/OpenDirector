"""Real keyboard input from the trigger onward; never focus a picker to make keys work."""
import pytest
import time
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,import_skill
from .test_generation_panel import open_panel
from .test_node_content import command,settle


def create(h,kind,title,x,y):
    return command(h['client'],h['pid'],'node.create',dict(kind=kind,title=title,position=dict(x=x,y=y)))['location']['nodeId']


@pytest.mark.parametrize('surface',['generation','chat'])
def test_at_immediately_routes_arrows_without_moving_text_caret(agent_web,surface):
    h=agent_web;page=h['page'];target=create(h,'text','生成目标',550,150)
    create(h,'image','参考图甲',100,100);create(h,'image','参考图乙',100,600);settle(page)
    if surface=='generation':panel,editor=open_panel(page,target);label='选择生成参考'
    else:panel,editor=assistant(h);label='引用画布节点'
    editor.fill('前后');editor.press('Home');page.keyboard.press('ArrowRight');page.keyboard.press('@')
    picker=page.get_by_role('dialog',name=label,exact=True);expect(picker.get_by_role('option')).to_have_count(3)
    # No ArrowDown handoff, locator.press on the picker or manual focus.
    page.keyboard.press('ArrowRight');expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
    expect(picker.get_by_role('option')).to_have_count(2);expect(editor).to_be_focused();expect(editor).to_have_text('前@后')
    first=picker.locator('[aria-selected=true] strong').inner_text();page.keyboard.press('ArrowDown')
    expect(picker.locator('[aria-selected=true] strong')).not_to_have_text(first)
    page.keyboard.press('ArrowUp');expect(picker.locator('[aria-selected=true] strong')).to_have_text(first)
    page.keyboard.press('ArrowLeft');expect(picker.get_by_role('button',name='全部',exact=True)).to_have_attribute('aria-pressed','true')
    page.keyboard.press('ArrowRight');expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
    # IME navigation keys are never treated as picker navigation.
    editor.dispatch_event('keydown',{'key':'ArrowRight','code':'ArrowRight','isComposing':True})
    editor.dispatch_event('keydown',{'key':'Enter','code':'Enter','keyCode':229})
    expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
    expect(editor.locator('.prompt-reference')).to_have_count(0)
    # Escape restores ordinary caret movement; returning to the trigger reopens.
    page.keyboard.press('Escape');expect(picker).to_have_count(0);page.keyboard.press('ArrowLeft');expect(picker).to_have_count(0)
    page.keyboard.press('ArrowRight');expect(picker).to_be_visible()
    page.keyboard.press('ArrowRight');expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
    page.keyboard.press('Enter');expect(picker).to_have_count(0);expect(editor).to_be_focused()
    expect(editor.locator('.prompt-reference')).to_have_count(1)
    # Insert ordinary text at the restored caret, not at the end of the prompt.
    page.keyboard.insert_text('续');expect(editor).to_have_text('前'+first+'续后')
    if surface=='chat':assert h['client'].snapshot(h['pid'])['references']==[]
    else:assert len(h['client'].snapshot(h['pid'])['references'])==1
    assert not h['requests'] and not h['errors']


def test_chat_reference_search_and_skill_first_arrow_keep_editor_input(agent_web):
    h=agent_web;page=h['page'];create(h,'image','小猫',100,100);create(h,'image','小狗',600,100)
    import_skill(h,'技能甲');import_skill(h,'技能乙');settle(page);panel,editor=assistant(h)
    editor.fill('@');picker=page.get_by_role('dialog',name='引用画布节点',exact=True)
    expect(picker.get_by_role('option')).to_have_count(2);page.keyboard.press('ArrowRight')
    # Category buttons also return text input to the editor.
    picker.get_by_role('button',name='全部',exact=True).click();expect(editor).to_be_focused()
    page.keyboard.insert_text('小猫');expect(picker.get_by_role('option')).to_have_count(1)
    page.keyboard.press('Enter');expect(editor).to_have_text('小猫')
    page.keyboard.insert_text('$');picker=page.get_by_role('dialog',name='选择技能',exact=True)
    expect(picker.get_by_role('option')).to_have_count(2)
    initial=picker.locator('[aria-selected=true] strong').inner_text();page.keyboard.press('ArrowDown')
    expect(picker.locator('[aria-selected=true] strong')).not_to_have_text(initial);expect(editor).to_be_focused()
    page.keyboard.press('ArrowUp');expect(picker.locator('[aria-selected=true] strong')).to_have_text(initial)
    page.keyboard.insert_text('技能乙');expect(picker.get_by_role('option')).to_have_count(1)
    page.keyboard.press('Enter');expect(picker).to_have_count(0);expect(editor.locator('.prompt-reference')).to_have_count(2)
    expect(editor).to_have_text('小猫技能乙');page.keyboard.insert_text('继续');expect(editor).to_have_text('小猫技能乙继续')
    assert not h['requests'] and not h['errors']


@pytest.mark.parametrize('surface',['generation','chat'])
def test_empty_category_enter_preserves_input_and_ime_commits_at_trigger(agent_web,surface):
    h=agent_web;page=h['page'];target=create(h,'text','生成目标',550,150);settle(page)
    if surface=='generation':panel,editor=open_panel(page,target);label='选择生成参考'
    else:panel,editor=assistant(h);label='引用画布节点'
    editor.fill('@');picker=page.get_by_role('dialog',name=label,exact=True);expect(picker).to_be_visible()
    page.keyboard.press('ArrowRight');expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
    expect(picker.get_by_role('option')).to_have_count(0);page.keyboard.press('Enter')
    expect(editor).to_have_text('@');expect(editor.locator('.prompt-reference')).to_have_count(0);expect(picker).to_be_visible()
    editor.dispatch_event('compositionstart',{'data':''});expect(picker).to_have_count(0)
    page.keyboard.insert_text('猫');editor.dispatch_event('compositionend',{'data':'猫'})
    expect(editor).to_have_text('@猫');expect(editor).to_be_focused()
    if surface=='chat':expect(picker).to_be_visible()
    else:expect(picker).to_have_count(0)
    assert not h['requests'] and not h['errors']


@pytest.mark.parametrize('surface',['generation','skill'])
def test_navigation_during_candidate_loading_is_retained(agent_web,surface):
    h=agent_web;page=h['page'];held=[]
    target=create(h,'text','生成目标',550,150)
    create(h,'image','参考图甲',100,100);create(h,'image','参考图乙',100,600)
    import_skill(h,'技能甲');import_skill(h,'技能乙');settle(page)
    def delay(route):
        if surface=='skill' or route.request.post_data_json.get('query')=='reference.candidates':held.append(route)
        else:route.continue_()
    if surface=='generation':
        page.route('**/api/v1/query',delay);panel,editor=open_panel(page,target);label='选择生成参考'
        editor.fill('@')
    else:
        page.route('**/api/v1/skills/list',delay);panel,editor=assistant(h);label='选择技能';editor.fill('$')
    picker=page.get_by_role('dialog',name=label,exact=True);expect(picker).to_contain_text('正在读取')
    if surface=='generation':page.keyboard.press('ArrowRight')
    page.keyboard.press('ArrowDown');page.keyboard.press('Enter')
    expect(editor.locator('.prompt-reference')).to_have_count(0)
    deadline=time.monotonic()+5
    while not held and time.monotonic()<deadline:page.wait_for_timeout(10)
    assert len(held)==1;held.pop().continue_()
    expect(picker.get_by_role('option')).to_have_count(2)
    if surface=='generation':expect(picker.get_by_role('button',name='图片',exact=True)).to_have_attribute('aria-pressed','true')
    expect(picker.get_by_role('option').nth(1)).to_have_attribute('aria-selected','true')
    selected=picker.locator('[aria-selected=true] strong').inner_text();page.keyboard.press('Enter')
    expect(editor).to_have_text(selected);expect(editor).to_be_focused()
    assert not h['requests'] and not h['errors']
