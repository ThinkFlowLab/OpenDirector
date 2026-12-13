import json,pytest
from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,sse
@pytest.fixture(autouse=True)
def network_fixture(monkeypatch,tmp_path):
 counter=tmp_path/'downloads';monkeypatch.setenv('OPENDIRECTOR_TEST_NETWORK_IMPORT',str(counter));return counter

def test_assistant_download_creates_material_chip_task_and_fullscreen_preview(agent_web,network_fixture):
 h=agent_web;page=h['page'];panel,editor=assistant(h);url='https://example.com/reference.png'
 def respond(body):
  if body['messages'][-1]['role']!='tool':return sse(tool='asset_import_url',args=dict(url=url,title='网页参考图'))
  result=json.loads(body['messages'][-1]['content']);assert result['data']['outputs'][0]['created'];return sse('图片已下载为素材节点。')
 h['state']['respond']=respond;editor.fill('请下载到画布 '+url);panel.get_by_role('button',name='发送消息',exact=True).click();expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
 node=panel.locator('[data-agent-result-node]');expect(node).to_have_count(1);expect(node).to_contain_text('网页参考图');expect(panel.locator('[data-agent-task]')).to_have_count(1)
 state=h['client'].snapshot(h['pid']);assert state['nodes'][0]['binding']['role']=='material' and state['assets'][0]['provenance']['sourceKind']=='downloaded' and network_fixture.read_text()=='1'
 panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(panel.locator('.agent-artifact-content')).to_be_visible();expect(panel.locator('.agent-artifact-content img').first).to_be_visible()
 page.reload();expect(page.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=15000);assert network_fixture.read_text()=='1' and len(h['requests'])==2 and not h['errors']
