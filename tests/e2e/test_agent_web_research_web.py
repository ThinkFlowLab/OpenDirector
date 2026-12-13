import json
import pytest
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,sse
@pytest.fixture(autouse=True)
def web_network(monkeypatch,tmp_path):
 counter=tmp_path/'search-count';monkeypatch.setenv('OPENDIRECTOR_TEST_WEB_RESEARCH',str(counter));return counter

def test_fixed_network_has_no_settings_entry_and_search_read_sources_survive_refresh(agent_web,web_network):
 h=agent_web;page=h['page'];before=h['client'].snapshot(h['pid']);page.get_by_role('button',name='设置',exact=True).click()
 expect(page.get_by_role('menuitem',name='联网设置',exact=True)).to_have_count(0)
 expect(page.get_by_role('menuitem',name='模型设置',exact=True)).to_be_visible();page.keyboard.press('Escape')
 panel,editor=assistant(h)
 def respond(body):
  last=body['messages'][-1]
  if last['role']!='tool':return sse(tool='web_search',args=dict(query='构图'))
  out=json.loads(last['content'])
  if out['tool']=='web_search':return sse(tool='web_read',args=dict(url=out['data']['sources'][0]['url']))
  return sse('# 构图建议\n\n主体应清楚。[来源](https://example.com/guide)\n\n| 项目 | 说明 |\n| --- | --- |\n| 景别 | 帮助叙事 |')
 h['state']['respond']=respond;editor.fill('联网查阅构图资料，只讨论。');panel.get_by_role('button',name='发送消息',exact=True).click()
 expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000);expect(panel.locator('.chat-markdown h1')).to_have_text('构图建议');expect(panel.locator('.chat-markdown table')).to_have_count(1)
 sources=panel.locator('.agent-web-sources');sources.locator('summary').click();expect(sources.get_by_role('link',name='构图指南',exact=True)).to_have_attribute('href','https://example.com/guide');expect(sources).to_contain_text('已读取正文');assert web_network.read_text()=='1'
 page.reload();expect(page.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000);assert web_network.read_text()=='1' and len(h['requests'])==3
 assert h['client'].snapshot(h['pid'])==before and not h['errors']
