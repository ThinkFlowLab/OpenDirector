"""Full-height focused chat, anchored sessions and retained workspace controls."""
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant
from .test_workbench_layout import settle_layout

def box(page,selector):return page.locator(selector).bounding_box()

def column(page,full_height):
 settle_layout(page)
 panel=box(page,'.assistant-panel');header=box(page,'.assistant-header');composer=box(page,'.assistant-composer-area')
 assert abs(header['x']-composer['x'])<1 and abs(header['width']-composer['width'])<1
 assert abs(header['x']*2+header['width']-page.viewport_size['width'])<1
 assert abs(panel['y']+panel['height']-page.viewport_size['height'])<1
 heading=box(page,'.workspace-heading');tools=box(page,'.workspace-actions')
 if full_height:
  assert abs(panel['y'])<1
  assert heading['x']+heading['width']+15<=header['x']
  # The expanded toolbar may use the available side gutter; controls must stay
  # outside the chat column and remain hit-testable at every supported width.
  assert tools['x']>=header['x']+header['width']
  for button in page.locator('.workspace-actions button').all():
   assert button.evaluate('el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)?.closest("button")===el}')
 else:assert panel['y']>=max(heading['y']+heading['height'],tools['y']+tools['height'])+7
 return header

def history_bounds(page,header):
 history=box(page,'.assistant-sessions');actions=box(page,'.assistant-header-actions')
 assert history['x']>=header['x']-1 and abs(history['x']+history['width']-actions['x']-actions['width'])<1
 assert history['y']>=header['y']+header['height'] and history['y']+history['height']<=page.viewport_size['height']

def test_fullscreen_column_history_controls_background_and_narrow_fallback(agent_web,tmp_path):
 h=agent_web;page=h['page'];before=h['client'].snapshot(h['pid']);panel,editor=assistant(h)
 editor.fill('第一份草稿');page.wait_for_timeout(900);panel.get_by_role('button',name='新建会话',exact=True).click()
 expect(editor).to_have_attribute('aria-readonly','false');editor.fill('第二份草稿');page.wait_for_timeout(900)
 page.set_viewport_size(dict(width=1900,height=1000));panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(panel).to_have_attribute('data-display-mode','fullscreen')
 header=column(page,True);expect(panel).to_have_css('background-color','rgb(16, 17, 19)')
 assert 'rgb(25, 25, 25)' in panel.evaluate('(e)=>getComputedStyle(e).backgroundImage')
 panel.get_by_role('button',name='会话历史',exact=True).click();expect(panel.get_by_role('dialog',name='会话历史')).to_be_visible();history_bounds(page,header)
 for viewport,full in [(dict(width=1707,height=900),True),(dict(width=1640,height=900),True),(dict(width=1280,height=800),False),(dict(width=390,height=800),False)]:
  page.set_viewport_size(viewport);header=column(page,full);history_bounds(page,header)
  assert page.evaluate('document.documentElement.scrollWidth===innerWidth')
 page.set_viewport_size(dict(width=1707,height=1000));header=column(page,True)
 original=page.locator('.project-name-button').inner_text();original_status=page.locator('.project-sync-status').inner_text()
 page.locator('.project-name-button').evaluate('(e)=>e.textContent="很长的项目名称用于验证全屏助手不会遮挡顶部状态和会话标题"')
 for status in ['已同步','正在保存','节点与连线待保存','正在导入 123/456']:
  page.locator('.project-sync-status').evaluate('(e,text)=>e.textContent=text',status)
  assert box(page,'.project-sync-status')['x']+box(page,'.project-sync-status')['width']<=header['x']-15
  assert box(page,'.project-name-button')['width']<=140
 page.locator('.project-name-button').evaluate('(e,text)=>e.textContent=text',original);page.locator('.project-sync-status').evaluate('(e,text)=>e.textContent=text',original_status)
 page.screenshot(path=str(tmp_path/'focused-chat-history.png'))
 panel.locator('.assistant-sessions>button[aria-current=false]').first.click();expect(editor).to_have_text('第一份草稿')
 page.get_by_role('button',name='重命名画布',exact=True).click();expect(page.get_by_role('textbox',name='画布名称')).to_be_visible()
 assert box(page,'.project-name-input')['x']+box(page,'.project-name-input')['width']<header['x'];page.get_by_role('textbox',name='画布名称').press('Enter')
 panel.get_by_role('button',name='会话历史',exact=True).click();page.keyboard.press('Escape');expect(panel.locator('.assistant-sessions')).to_have_count(0)
 panel.get_by_role('button',name='会话历史',exact=True).click();panel.get_by_role('button',name='恢复最小宽度',exact=True).click();expect(panel).to_have_attribute('data-display-mode','sidebar');settle_layout(page)
 bounds=panel.bounding_box();history=box(page,'.assistant-sessions');assert history['x']>=bounds['x'] and history['x']+history['width']<=bounds['x']+bounds['width']
 assert h['client'].snapshot(h['pid'])==before and not h['requests'] and not h['errors']
