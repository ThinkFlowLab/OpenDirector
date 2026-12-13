"""Compact editor UI, asset-version counts, native previews and authoritative track controls."""
from io import BytesIO
import wave
from playwright.sync_api import sync_playwright,expect
from ..integration.test_task_closure import TaskHost,eventually
from .test_node_content import opened
from .test_node_toolbar import imported
from .test_timeline_editor import edit,read
from .test_timeline_playback import fixture,TICKS


def setup(c,pid,tmp_path):
    nid,aid=fixture(c,pid,tmp_path)
    body=BytesIO()
    with wave.open(body,'wb') as f:
        f.setnchannels(1);f.setsampwidth(2);f.setframerate(16000);f.writeframes(b'\0\0'*16000)
    audio=imported(c,pid,'audio',body.getvalue(),'audio.wav',30,500)
    edit(c,pid,nid,{'key':'add','sourceNodeId':audio})
    return nid,aid


def test_sources_counts_lazy_media_and_mutual_playback(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=setup(c,pid,tmp_path)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();e=page.get_by_role('dialog',name='时间线编辑器')
                cards=e.locator('.timeline-source-card');expect(cards).to_have_count(3)
                assert sorted(e.locator('.timeline-source-usage').all_text_contents())==['已使用1次','已使用2次','已使用2次']
                expect(cards.locator('strong,[title]')).to_have_count(0)
                assert all(t in {'波形加载中','波形暂不可用'} for t in cards.locator('small').all_text_contents())
                assert e.locator('.timeline-source-panel nav button[aria-pressed=true]').evaluate_all('els=>els.every(e=>getComputedStyle(e).borderBottomColor==="rgb(238, 238, 238)"&&getComputedStyle(e).backgroundColor==="rgba(0, 0, 0, 0)")')
                expect(cards.locator('video,audio')).to_have_count(0)
                e.get_by_role('button',name='画布节点',exact=True).click()
                assert sorted(e.locator('.timeline-source-usage').all_text_contents())==['已使用1次','已使用2次','已使用2次']
                video=e.locator(f'.timeline-source-card[data-asset-id="{aid}"]');video.hover()
                expect(video.locator('video')).to_be_visible()
                page.wait_for_function('()=>{const v=document.querySelector(".timeline-source-card video");return v&&!v.paused&&v.muted}')
                before=read(c,pid,nid)
                video.get_by_role('button',name='暂停',exact=True).click()
                assert read(c,pid,nid)==before
                e.get_by_role('button',name='播放时间线',exact=True).click()
                # Starting a source pauses the shared timeline, even in the editor.
                video.hover()
                page.wait_for_function('()=>!document.querySelector(".timeline-source-card video").paused')
                expect(e.get_by_role('button',name='播放时间线',exact=True)).to_be_visible()
                e.get_by_role('button',name='音频',exact=True).click();expect(cards).to_have_count(1);cards.hover()
                expect(cards.locator('audio')).to_have_count(1)
                assert cards.locator('audio').evaluate('a=>a.paused')
                cards.get_by_role('button',name='播放',exact=True).click();page.wait_for_function('()=>!document.querySelector(".timeline-source-card audio").paused')
                e.get_by_role('button',name='图片',exact=True).click();expect(cards.locator('audio,video')).to_have_count(0)
                cards.first.drag_to(e.locator('.timeline-edit-track.is-visual .timeline-track-lane'),target_position={'x':500,'y':10})
                eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['visualTrack']['clips'])==5)
                expect(cards.locator('.timeline-source-usage')).to_have_text('已使用3次')
            finally:b.close()
    finally:host.stop()


def test_track_controls_layout_default_limit_volume_and_responsive_assistant(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid,aid=setup(c,pid,tmp_path)
        with sync_playwright() as pw:
            b=pw.chromium.launch(channel='chromium',chromium_sandbox=True)
            try:
                page=opened(b);e=page.get_by_role('dialog',name='时间线编辑器');page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click()
                expect(e.get_by_role('button',name='自动吸附',exact=True)).to_have_attribute('aria-pressed','true')
                gain=e.get_by_role('slider',name='画面轨音量',exact=True);expect(gain).to_be_enabled();gain.fill('0.5');gain.press('Tab')
                eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['visualTrack'].get('volume')==.5)
                e.get_by_role('button',name='画面轨静音',exact=True).click()
                eventually(lambda:read(c,pid,nid),lambda q:q['document']['data']['visualTrack'].get('muted') is True)
                add=e.get_by_role('button',name='添加音轨',exact=True)
                for expected in [2,3]:
                    expect(add).to_be_enabled();add.click();eventually(lambda:read(c,pid,nid),lambda q:len(q['document']['data']['audioTracks'])==expected)
                expect(add).to_be_disabled();e.get_by_role('button',name='适配全部',exact=True).hover();add.locator('..').hover();expect(page.get_by_role('tooltip').filter(has_text='最多支持3条音轨')).to_be_visible()
                expect(e.locator('.timeline-edit-track')).to_have_count(4)
                current=read(c,pid,nid)
                assert not current['subtitle']['data']['cues'] and not current['document']['data']['motionTrack']['clips']
                assert e.locator('.timeline-track-scroll').evaluate('el=>el.scrollHeight<=el.clientHeight+1')
                assert e.locator('.timeline-track-name').evaluate_all('els=>els.every(e=>e.textContent==="")')
                assert e.locator('.timeline-track-controls').evaluate_all('els=>els.every(e=>{const c=[...e.children].map(c=>c.getBoundingClientRect());return Math.max(...c.map(b=>b.y+b.height/2))-Math.min(...c.map(b=>b.y+b.height/2))<2})')
                assert e.locator('.timeline-edit-tools button').evaluate_all('els=>els.every(e=>e.textContent===""&&getComputedStyle(e).borderWidth==="0px")')
                assert e.locator('.timeline-player-controls button').evaluate_all('els=>els.every(e=>getComputedStyle(e).borderWidth==="0px")')
                expect(e.get_by_role('button',name='下移音频3',exact=True)).to_be_disabled()
                e.get_by_role('button',name='删除音频3',exact=True).click();expect(add).to_be_enabled()
                assistant=page.get_by_role('button',name='AI 助手',exact=True);box=assistant.bounding_box();assert abs(box['width']-box['height'])<1
                assistant.click();expect(page.locator('.assistant-panel')).to_be_visible();expect(e).to_be_visible()
                page.set_viewport_size({'width':1100,'height':700});page.wait_for_timeout(150)
                tools=e.locator('.timeline-edit-tools');assert tools.bounding_box()['height']<40
                e.get_by_role('button',name='关闭时间线编辑器').click();expect(e).to_have_count(0)
                page.get_by_role('button',name='关闭AI 助手',exact=True).click()
                page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();expect(gain).to_have_value('0.5')
            finally:b.close()
    finally:host.stop()
