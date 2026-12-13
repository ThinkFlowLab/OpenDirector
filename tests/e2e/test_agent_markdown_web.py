from playwright.sync_api import expect
from .test_agent_web import agent_web,assistant,sse


def test_markdown_reply_sources_refresh_and_no_remote_image_fetch(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h);requested=[]
    page.route('https://example.com/**',lambda route:(requested.append(route.request.url),route.abort()))
    markdown='# 联网参考\n\n**重点**和`代码`\n\n1. 第一项\n   - 子项\n\n| 类型 | 状态 |\n| --- | --- |\n| 网页 | 已读取 |\n\n[来源](https://example.com/article)\n\n![参考](https://example.com/image.png)\n\n```js\nconst x = "<tag>";\n```\n\n<script>window.markdownInjected=true</script>'
    h['state']['respond']=lambda _body:sse(markdown)
    before=h['client'].snapshot(h['pid']);editor.fill('展示 Markdown 排版。');panel.get_by_role('button',name='发送消息',exact=True).click()
    expect(panel.locator('[data-run-status="succeeded"]')).to_have_count(1,timeout=30000)
    reply=panel.locator('.chat-message--assistant .chat-markdown');expect(reply.locator('h1')).to_have_text('联网参考')
    expect(reply.locator('table')).to_have_count(1);expect(reply.locator('ol ul')).to_have_count(1)
    expect(reply.locator('pre code')).to_have_text('const x = "<tag>";')
    link=reply.get_by_role('link',name='来源',exact=True);expect(link).to_have_attribute('href','https://example.com/article');expect(link).to_have_attribute('rel','noopener noreferrer')
    assert reply.locator('script,img,iframe').count()==0 and not requested
    assert page.evaluate('window.markdownInjected') is None
    assert reply.evaluate('e=>getComputedStyle(e).whiteSpace')=='normal'
    assert h['client'].snapshot(h['pid'])==before
    panel.get_by_role('button',name='全屏展示 AI 助手',exact=True).click();expect(reply.locator('table')).to_be_visible()
    page.reload();panel=page.get_by_role('complementary',name='AI 助手');expect(panel.locator('.chat-markdown h1')).to_have_text('联网参考',timeout=15000)
    assert len(h['requests'])==1 and not requested and not h['errors']
