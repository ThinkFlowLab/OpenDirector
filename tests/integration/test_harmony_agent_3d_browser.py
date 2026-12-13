"""3D real browser through actual HTTP and SDK; provider streams are scripted."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from playwright.sync_api import sync_playwright,expect
from packages.backend.tests.test_agent_loop import frames,call
from tests.integration.test_harmony_agent_3c_browser import application
from tests.integration.test_harmony_agent_3c import model
from tests.integration.test_harmony_agent_3d import text_node,CONSTRAINT


def test_browser_skills_reference_draft_zip_context_and_readonly_reopen(tmp_path):
    with application(tmp_path) as (r,pid,link,unused),sync_playwright() as pw:
        with ThreadPoolExecutor(max_workers=1) as executor:m=executor.submit(model,r).result()
        nid=text_node(r,pid);wire=[]
        def respond(req):
            body=json.loads(req.content);wire.append(body)
            if 'OPENDIRECTOR_CONTEXT_SUMMARY' in body['messages'][0]['content']:
                assert not body.get('tools');return frames({'content':CONSTRAINT})
            current=body['messages'][-1]
            if '压缩后' in current.get('content',''):return frames({'content':'压缩后继续：只保留小猫与孩子，不增加新角色。'})
            assert '3D-SHOT' in body['messages'][0]['content']
            if current['role']!='tool':return call('node_create',dict(kind='text',title='3D 分镜成果'))
            result=json.loads(current['content'])
            if result['tool']=='node_create':return call('text_save',dict(nodeId=result['location']['nodeId'],basisRef=result['basisRef'],text='镜头编号：01\n画面：小猫和孩子\n景别：中景\n时长：5秒\n旁白：雨停了\n验收标记：3D-SHOT'))
            return frames({'content':'分镜已正式保存，验收标记：3D-SHOT。'})
        import httpx
        r.models.adapter.transport=httpx.MockTransport(respond)
        browser=pw.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],args=['--no-sandbox']);page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(link);expect(page.locator('#chat-new-session')).to_be_enabled(timeout=20000)
        page.locator('summary').filter(has_text='应用级共享技能库').click()
        page.click('#skill-zip-fixture');expect(page.locator('#skill-fixture-result')).to_contain_text('3D分镜资源验收',timeout=10000)
        page.click('#skill-fixture-import');expect(page.locator('#skill-list')).to_contain_text('3D分镜资源验收',timeout=10000)
        page.click('#skill-export');expect(page.locator('#skill-export-result')).to_be_visible()
        page.click('#skill-export-check');expect(page.locator('#skill-preview-result')).to_contain_text('ZIP 回读通过',timeout=10000)
        page.fill('#chat-session-title','3D 浏览器技能引用');page.click('#chat-new-session');expect(page.locator('#chat-body')).to_be_enabled(timeout=20000)
        page.locator('#skill-list button').filter(has_text='本轮使用').click();page.click('#chat-reference-refresh');page.select_option('#chat-reference-node',nid);page.click('#chat-reference-add')
        page.fill('#chat-body','按规范参考剧本生成分镜并保存。');page.click('#chat-draft-save');expect(page.locator('#chat-status')).to_contain_text('草稿已保存')
        page.reload();expect(page.locator('#chat-body')).to_have_value('按规范参考剧本生成分镜并保存。',timeout=20000)
        expect(page.locator('#chat-selected-inputs')).to_contain_text('3D分镜资源验收');expect(page.locator('#chat-selected-inputs')).to_contain_text('3D 正式参考')
        assert not wire
        page.click('#chat-send');expect(page.locator('#chat-thread')).to_contain_text('分镜已正式保存',timeout=40000)
        expect(page.locator('#chat-body')).to_have_value('',timeout=15000);expect(page.locator('#chat-selected-inputs')).to_be_empty()
        assert len(r.projects.read(pid)['nodes'])==2
        page.locator('summary').filter(has_text='上下文压缩专项验收').click();page.click('#chat-context-session')
        expect(page.locator('#chat-context-profile')).to_contain_text('32768 token',timeout=20000)
        seeded=len(wire);page.fill('#chat-body','压缩后继续讨论，复述关键约束，不新增节点。');page.click('#chat-send')
        expect(page.locator('#chat-thread')).to_contain_text('压缩后继续：',timeout=40000)
        expect(page.locator('#chat-body')).to_have_value('',timeout=15000)
        assert any('OPENDIRECTOR_CONTEXT_SUMMARY' in b['messages'][0]['content'] for b in wire[seeded:])
        page.click('#chat-copy');expect(page.locator('#chat-report')).to_be_visible(timeout=10000)
        report=json.loads(page.locator('#chat-report').input_value());assert report['stage']=='3EF' and report['contextProfile']['controlledHistory']
        assert any(s['purpose']=='context_summary' for s in report['modelSteps']) and '3c-fixture-secret' not in json.dumps(report)
        count=len(wire);page.reload();expect(page.locator('#chat-thread')).to_contain_text('压缩后继续：',timeout=20000);page.wait_for_timeout(1200)
        assert len(wire)==count and len(r.projects.read(pid)['nodes'])==2 and not errors,errors
        browser.close()
