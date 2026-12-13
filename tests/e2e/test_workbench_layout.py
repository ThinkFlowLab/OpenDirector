"""Real built UI: empty canvas, layout boundaries, menus, panels and lifecycle affordances."""
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from opendirector_connection.control import HostControl
from .test_node_content import settle
from opendirector_connection.discovery import discover, request_json

ROOT = Path(__file__).resolve().parents[2]


def settle_layout(page):
    page.wait_for_function('''() => ['.workspace-actions','.assistant-panel','.chat-trigger'].every(
selector => document.querySelector(selector).getAnimations().every(animation => animation.playState !== 'running'))''')


def test_workbench_visual_shell_and_panel_interactions():
    output = ROOT / '.local/m1-07'
    output.mkdir(parents=True, exist_ok=True)
    host = HostControl()
    host.start(web_directory=ROOT / 'apps/web/dist', timeout=30)
    errors, mutations = [], []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel='chromium', chromium_sandbox=True)
            try:
                page = browser.new_page(viewport={'width': 1440, 'height': 900})
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('request', lambda request: mutations.append(request.url) if '/api/v1/commands' in request.url else None)
                page.goto(request_json(discover(), '/api/v1/host/bootstrap', {'contractVersion': 1})['url'])
                page.get_by_role('status').filter(has_text='本机已连接').wait_for()
                settle(page)
                choice=page.get_by_role('region',name='选择创作起点',exact=True)
                if choice.count():choice.get_by_role('button',name='从画布开始').click()
                assert page.get_by_alt_text('OpenDirector', exact=True).evaluate('(img) => img.complete && img.naturalWidth > 0')
                expect(page.get_by_test_id('node-type')).to_have_count(6)
                assert page.get_by_test_id('node-type').get_by_role('button').evaluate_all('(buttons) => buttons.map(button => button.getAttribute("aria-label"))') == ['文本', '图片', '视频', '音频', '动效', '时间线']
                assert page.get_by_role('button', name='导演台', exact=True).count() == 0
                assert page.get_by_role('button', name='导演工具箱', exact=True).count() == 0
                assert page.get_by_test_id('workspace-canvas').locator('.react-flow__node').count() == 0
                assert page.get_by_test_id('workspace-canvas').get_by_role('heading').count() == 0
                assert page.get_by_role('button', name='配置模型', exact=True).count() == 0

                for width, height in [(1440, 900), (1920, 1080), (800, 600), (360, 640)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    settle_layout(page)
                    assert page.evaluate('document.documentElement.scrollWidth === innerWidth && document.documentElement.scrollHeight === innerHeight')
                    assert page.evaluate('''() => {
const elements = ['.workspace-heading','.workspace-actions','.creation-rail','.viewport-controls','.chat-trigger'];
return elements.every(selector => {const r=document.querySelector(selector).getBoundingClientRect();
return r.left>=0 && r.top>=0 && r.right<=innerWidth && r.bottom<=innerHeight})}''')
                    assert page.evaluate('''() => !!document.elementFromPoint(innerWidth/2,innerHeight/2).closest('[data-testid="workspace-canvas"]') ''')
                    page.screenshot(path=str(output / f'layout-{width}.png'))

                page.set_viewport_size({'width': 1440, 'height': 900})
                page.get_by_role('button', name='画布菜单', exact=True).click()
                assert page.get_by_role('menu', name='画布操作').is_visible()
                assert page.get_by_test_id('create-project').is_enabled()
                page.keyboard.press('Escape')
                assert page.get_by_role('button', name='画布菜单', exact=True).evaluate('(element) => element === document.activeElement')
                page.get_by_role('button', name='设置', exact=True).click()
                assert page.get_by_role('menuitem', name='重新连接', exact=True).evaluate('(element) => element === document.activeElement')
                page.keyboard.press('End')
                assert page.get_by_role('menuitem', name='退出工作台', exact=True).evaluate('(element) => element === document.activeElement')
                page.mouse.click(700, 450)
                assert page.get_by_role('menu', name='工作台设置').count() == 0
                page.get_by_role('button', name='设置', exact=True).click()
                page.get_by_role('menuitem', name='模型设置', exact=True).click()
                expect(page.get_by_role('dialog', name='模型接入', exact=True)).to_be_visible()
                page.keyboard.press('Escape')
                expect(page.get_by_role('dialog')).to_have_count(0)

                page.get_by_role('button', name='素材库', exact=True).click()
                assert page.get_by_role('dialog', name='素材库', exact=True).is_visible()
                expect(page.get_by_role('textbox', name='搜索画布', exact=True)).to_be_focused()
                page.keyboard.press('Escape')
                expect(page.get_by_role('dialog')).to_have_count(0)
                expect(page.get_by_role('button', name='素材库', exact=True)).to_be_focused()
                actions_before = page.get_by_role('navigation', name='工程工具').bounding_box()
                assert page.locator('.workspace-actions').evaluate('(element) => parseFloat(getComputedStyle(element).transitionDuration) > 0')
                page.get_by_role('button', name='与 AI 对话', exact=True).click()
                assert page.get_by_role('complementary', name='AI 助手', exact=True).is_visible()
                expect(page.locator('.chat-trigger')).to_be_hidden()
                settle_layout(page)
                assistant = page.get_by_role('complementary', name='AI 助手', exact=True)
                actions_after = page.get_by_role('navigation', name='工程工具').bounding_box()
                panel_bounds = assistant.bounding_box()
                assert actions_after['x'] < actions_before['x'] - 300
                assert actions_after['x'] + actions_after['width'] + 12 <= panel_bounds['x']
                assert actions_after['x'] > page.locator('.workspace-heading').bounding_box()['width'] + 22
                assert page.get_by_role('dialog', name='素材库', exact=True).count() == 0
                assert assistant.get_by_role('heading', name='新会话', exact=True).is_visible()
                assert assistant.get_by_role('heading', name='从一个想法开始', exact=True).is_visible()
                expect(assistant.get_by_role('textbox', name='创作想法', exact=True)).to_be_enabled()
                assert assistant.get_by_role('button', name='发送消息', exact=True).is_disabled()
                expect(assistant.get_by_role('button', name='新建会话', exact=True)).to_be_enabled()
                page.screenshot(path=str(output / 'panels-1440.png'))
                page.screenshot(path=str(output / 'assistant-1440.png'))
                page.get_by_role('button', name='任务', exact=True).click()
                assert page.get_by_role('complementary', name='任务', exact=True).is_visible()
                expect(page.get_by_role('complementary', name='AI 助手', exact=True)).to_be_visible()
                page.keyboard.press('Escape')
                assert page.get_by_role('complementary', name='任务', exact=True).count() == 0
                expect(page.get_by_role('button', name='任务', exact=True)).to_be_focused()
                expect(page.get_by_role('complementary', name='AI 助手', exact=True)).to_be_visible()
                page.keyboard.press('Escape')
                expect(page.get_by_role('button', name='与 AI 对话', exact=True)).to_be_visible()

                page.set_viewport_size({'width': 360, 'height': 640})
                page.get_by_role('button', name='素材库', exact=True).click()
                expect(page.get_by_role('textbox', name='搜索画布', exact=True)).to_be_focused()
                page.keyboard.press('Escape')
                page.get_by_role('button', name='与 AI 对话', exact=True).click()
                assert page.get_by_role('complementary', name='AI 助手', exact=True).is_visible()
                assert page.get_by_role('dialog', name='素材库', exact=True).count() == 0
                settle_layout(page)
                assert page.evaluate('''() => {const p=document.querySelector('.assistant-panel').getBoundingClientRect();
const tools=document.querySelector('.workspace-actions').getBoundingClientRect();
return p.left>=0 && p.right<=innerWidth && p.bottom<=innerHeight && tools.bottom<p.top}''')
                page.screenshot(path=str(output / 'assistant-360.png'))
                page.get_by_role('button', name='关闭AI 助手', exact=True).click()
                expect(page.get_by_role('button', name='与 AI 对话', exact=True)).to_be_focused()
                settle_layout(page)
                for width, height in [(1920, 1080), (800, 600)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    page.get_by_role('button', name='与 AI 对话', exact=True).click()
                    settle_layout(page)
                    expect(page.locator('.chat-trigger')).to_be_hidden()
                    assert page.evaluate('''() => {const p=document.querySelector('.assistant-panel').getBoundingClientRect();
const tools=document.querySelector('.workspace-actions').getBoundingClientRect();
return p.left>=0 && p.right<=innerWidth && p.bottom<=innerHeight &&
(innerWidth>1200 ? tools.right+12<=p.left : tools.bottom<p.top)}''')
                    page.screenshot(path=str(output / f'assistant-{width}.png'))
                    page.get_by_role('button', name='关闭AI 助手', exact=True).click()
                    settle_layout(page)
                    expect(page.get_by_role('button', name='与 AI 对话', exact=True)).to_be_visible()
                    expect(page.get_by_role('button', name='与 AI 对话', exact=True)).to_be_focused()
                page.set_viewport_size({'width': 1440, 'height': 900})
                settle_layout(page)
                actions_restored = page.get_by_role('navigation', name='工程工具').bounding_box()
                assert abs(actions_restored['x'] - actions_before['x']) < 1
                page.get_by_test_id('node-type').first.hover()
                tooltip = page.get_by_role('tooltip').filter(has_text='文本')
                assert tooltip.count() == 1 and tooltip.is_visible()
                page.mouse.move(700, 450)
                page.get_by_role('button', name='设置', exact=True).click()
                page.get_by_role('menuitem', name='帮助', exact=True).click()
                assert '关闭浏览器页面后' in page.get_by_role('complementary', name='帮助', exact=True).inner_text()
                page.get_by_role('button', name='关闭帮助', exact=True).click()
                expect(page.get_by_role('button', name='设置', exact=True)).to_be_focused()
                assert mutations == [] and errors == []
            finally:
                browser.close()
    finally:
        host.stop(timeout=20)
    (output / 'layout-report.json').write_text(json.dumps({'status': 'passed', 'sandbox': True,
        'emptyCanvas': True, 'viewportWidths': [1440, 1920, 800, 360], 'logoLoaded': True,
        'menusAndFocus': True, 'panels': True, 'assistantLayout': True, 'animatedToolbarOffset': True,
        'disabledChatControls': True, 'noCreationCommands': True, 'pageErrors': errors}, indent=2) + '\n')
