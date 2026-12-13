"""Direct asset intake, exclusive inspector navigation and content-driven timeline geometry."""
from playwright.sync_api import sync_playwright,expect
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened
from .test_timeline_editor import read,edit
from .test_timeline_editor_refresh import setup
from .test_timeline_ui import text_source
from .test_timeline_playback import TICKS


def editor(page,nid):
    choice=page.get_by_role('region',name='选择创作起点',exact=True)
    if choice.count():choice.get_by_role('button',name='从画布开始').click()
    page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
    e=page.get_by_role('dialog',name='时间线编辑器');expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_enabled();return e


def test_single_click_keyboard_drag_and_playback_are_separate(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=setup(c,pid,tmp_path);text_source(c,pid)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);e=editor(page,nid);e.get_by_role('button',name='画布节点',exact=True).click();cards=e.locator('.timeline-source-card');expect(cards).to_have_count(4)
                state=c.snapshot(pid);nodes={n['id']:n for n in state['nodes']}
                for kind in ['image','video','audio','text']:
                    source=next(n for n in nodes.values() if n['kind']==kind)
                    card=e.locator(f'.timeline-source-card[data-source-id="{source["id"]}"]');before=read(c,pid,nid)
                    card.click(position={'x':12,'y':12})
                    after=eventually(lambda:read(c,pid,nid),lambda q:q['document']['revision']==before['document']['revision']+1)
                    page.wait_for_timeout(100);assert read(c,pid,nid)['document']['revision']==after['document']['revision']
                    expect(e.locator('.timeline-source-detail,.timeline-clip-inspector')).to_have_count(0)
                # Use asset identity, not a hard-coded node title, for keyboard additions.
                source=next(n for n in nodes.values() if n['kind']=='image');image=e.locator(f'.timeline-source-card[data-source-id="{source["id"]}"]')
                for key in ['Enter','Space']:
                    before=read(c,pid,nid);image.locator('.timeline-source-select').focus();image.locator('.timeline-source-select').press(key)
                    eventually(lambda:read(c,pid,nid),lambda q:q['document']['revision']==before['document']['revision']+1)
                before=read(c,pid,nid);image.drag_to(e.get_by_role('button',name='全部',exact=True));page.wait_for_timeout(150);assert read(c,pid,nid)['document']==before['document']
                image.drag_to(e.locator('.timeline-edit-track.is-visual .timeline-track-lane'),target_position={'x':700,'y':12})
                eventually(lambda:read(c,pid,nid),lambda q:q['document']['revision']==before['document']['revision']+1)
                before=read(c,pid,nid);video=e.locator(f'.timeline-source-card[data-asset-id="{aid}"]');video.hover();expect(video.get_by_role('button',name='暂停',exact=True)).to_be_visible()
                video.get_by_role('button',name='暂停',exact=True).click();video.get_by_role('slider',name='播放进度').fill('1');video.get_by_role('button',name='取消静音',exact=True).click()
                slider=video.get_by_role('slider',name='播放进度');box=slider.bounding_box();page.mouse.move(box['x']+5,box['y']+box['height']/2);page.mouse.down();page.mouse.move(box['x']+box['width']-5,box['y']+box['height']/2,steps=8);page.mouse.up()
                page.wait_for_timeout(150);assert read(c,pid,nid)['document']==before['document']
                video.drag_to(e.locator('.timeline-edit-track.is-visual .timeline-track-lane'),source_position={'x':15,'y':15},target_position={'x':700,'y':12})
                eventually(lambda:read(c,pid,nid),lambda q:q['document']['revision']==before['document']['revision']+1)
            finally:b.close()
    finally:host.stop()


def test_inspector_returns_to_browser_preserves_selection_and_invalid_drafts(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=setup(c,pid,tmp_path)
        text=text_source(c,pid);edit(c,pid,nid,{'key':'add','sourceNodeId':text})
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);page.set_viewport_size({'width':1100,'height':520});e=editor(page,nid);e.get_by_role('button',name='画布节点',exact=True).click()
                grid=e.locator('.timeline-source-grid');grid.evaluate('el=>el.scrollTop=40');scroll_top=grid.evaluate('el=>el.scrollTop');assert scroll_top>0
                side=e.locator('.timeline-source-panel');side.evaluate('el=>el.scrollTop=15');panel_top=side.evaluate('el=>el.scrollTop')
                player=e.get_by_test_id('timeline-player');player.evaluate('el=>el.dataset.retained="player"');queries=[]
                page.on('request',lambda req:queries.append(req.post_data_json.get('query')) if req.method=='POST' and req.url.endswith('/api/v1/query') else None)
                clip=e.locator('.timeline-edit-clip').first;clip.click();expect(grid).to_have_count(0);back=e.get_by_role('button',name='返回素材区');expect(back).to_be_visible();assert side.evaluate('el=>el.scrollTop')==0
                query_count=queries.count('timeline.plan');back.click();e.get_by_role('slider',name='时间线播放进度').fill(str(TICKS));page.wait_for_timeout(150)
                expect(back).to_have_count(0);assert queries.count('timeline.plan')==query_count
                clip.click();expect(back).to_be_visible()
                value=e.get_by_role('spinbutton',name='片段持续时间');before=read(c,pid,nid);value.fill('0');back.click()
                expect(back).to_be_visible();expect(value).to_have_attribute('aria-invalid','true');assert read(c,pid,nid)['document']==before['document']
                value.fill('1.2');back.click();eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['visualTrack']['clips'][0]['durationFrames']==36)
                expect(grid).to_be_visible();expect(clip).to_have_attribute('aria-pressed','true');expect(e.get_by_role('button',name='画布节点',exact=True)).to_have_attribute('aria-pressed','true')
                assert abs(side.evaluate('el=>el.scrollTop')-panel_top)<1;assert abs(grid.evaluate('el=>el.scrollTop')-scroll_top)<1;expect(player).to_have_attribute('data-retained','player')
                e.get_by_role('slider',name='时间线播放进度').fill(str(TICKS));page.wait_for_timeout(150)
                expect(back).to_have_count(0)
                clip.click();expect(back).to_be_visible()
                def fail(route):route.abort('failed')
                page.route('**/api/v1/commands',fail);value.fill('1.6');back.click()
                expect(e.get_by_role('button',name='重试保存')).to_be_visible(timeout=15000);expect(back).to_be_visible();expect(value).to_have_value('1.6')
                page.unroute('**/api/v1/commands',fail);e.get_by_role('button',name='重试保存').click();eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['visualTrack']['clips'][0]['durationFrames']==48)
                back.click();expect(grid).to_be_visible();expect(e.get_by_role('button',name='删除',exact=True)).to_be_enabled();e.get_by_role('button',name='删除',exact=True).click()
                eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['visualTrack']['clips'])==3);expect(back).to_have_count(0)
                e.get_by_role('button',name='撤销',exact=True).click();eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['visualTrack']['clips'])==4);expect(back).to_have_count(0)
                e.locator('.timeline-edit-track.is-text .timeline-edit-clip').click();text=e.get_by_role('textbox',name='字幕正文');before=read(c,pid,nid);text.fill('');back.click();expect(text).to_have_attribute('aria-invalid','true')
                text.press('Escape');expect(text).to_have_value('尾部字幕');assert read(c,pid,nid)['document']==before['document']
                page.keyboard.press('Escape');expect(e).to_have_count(0)
            finally:b.close()
    finally:host.stop()


def test_scroll_is_driven_by_content_and_controls_stay_aligned(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,_=setup(c,pid,tmp_path)
        edit(c,pid,nid,{'key':'track.add'});before=c.snapshot(pid)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);e=editor(page,nid)
                controls=e.locator('.timeline-track-controls');x=controls.evaluate_all('els=>els.map(e=>[e.children[0].getBoundingClientRect().x,e.children[1].getBoundingClientRect().x])')
                assert all(abs(row[i]-x[0][i])<1 for row in x for i in [0,1]),x
                assert e.locator('.timeline-edit-track.is-audio .timeline-track-controls').first.evaluate('e=>[...e.querySelectorAll("button")].map(b=>b.ariaLabel)')==['音频1静音','上移音频1','下移音频1','删除音频1']
                header=e.locator(':scope > header');assert header.locator('button').evaluate_all('els=>els.every(e=>e.textContent==="")')
                for width in [1100,1280,1400,1600]:
                    page.set_viewport_size({'width':width,'height':1000})
                    for zoom in ['50','70','100','180']:
                        e.get_by_role('slider',name='时间线视图缩放').fill(zoom);page.wait_for_timeout(70)
                        m=e.locator('.timeline-track-scroll').evaluate('e=>({client:e.clientWidth,scroll:e.scrollWidth})')
                        if 5.5*int(zoom)+16<=m['client']-180:assert m['scroll']<=m['client']+1,(width,zoom,m)
                        else:assert m['scroll']>m['client'],(width,zoom,m)
                page.set_viewport_size({'width':1100,'height':1000});e.get_by_role('slider',name='时间线视图缩放').fill('180');e.locator('.timeline-track-scroll').evaluate('el=>el.scrollLeft=10000');e.get_by_role('button',name='适配全部',exact=True).click()
                assert e.locator('.timeline-track-scroll').evaluate('el=>el.scrollLeft===0&&el.scrollWidth<=el.clientWidth+1')
                e.get_by_role('slider',name='时间线播放进度').fill(str(int(5.5*TICKS)))
                assert e.locator('.timeline-track-scroll').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
                assistant=page.get_by_role('button',name='AI 助手',exact=True);assistant.click();expect(assistant).to_have_count(0);page.get_by_role('button',name='关闭AI 助手',exact=True).click();expect(assistant).to_be_visible();expect(assistant).to_be_focused()
                assert c.snapshot(pid)==before
            finally:b.close()
    finally:host.stop()
