"""Actual waveform pixels follow source trims, not just the clip's display width."""
from io import BytesIO
import math
import struct
import wave

from playwright.sync_api import expect,sync_playwright
from tests.e2e.test_audio_preview_completion import composition,launch,production_entry
from tests.e2e import test_local_media_edit as media
from tests.e2e.test_node_content import opened,command,png
from tests.e2e.test_node_toolbar import imported
from tests.e2e.test_timeline_editor import read,edit
from tests.e2e.test_timeline_editor_six import editor
from tests.e2e.test_timeline_playback import TICKS
from tests.integration.test_task_closure import eventually


def segmented_audio():
    body=BytesIO();rate=16000;levels=[.9,.05,.5,.9]
    with wave.open(body,'wb') as f:
        f.setparams((1,2,rate,0,'NONE','not compressed'))
        f.writeframes(b''.join(struct.pack('<h',round(32767*levels[i//rate]*math.sin(math.tau*400*i/rate))) for i in range(4*rate)))
    return body.getvalue()


def shape(waveform):
    expect(waveform).to_have_attribute('data-waveform-state','ready')
    return waveform.locator('canvas').evaluate('''c=>{
      const w=c.width,h=c.height,p=c.getContext('2d').getImageData(0,0,w,h).data;
      function median(lo,hi){const heights=[];
        for(let x=Math.floor(w*lo);x<Math.floor(w*hi);x++){
          let pixels=0;for(let y=0;y<h;y++)if(p[(y*w+x)*4+3])pixels++;
          if(pixels)heights.push(pixels/h);
        }
        heights.sort((a,b)=>a-b);return heights.length?heights[Math.floor(heights.length/2)]:0;
      }
      return {first:median(.05,.2),left:median(.1,.4),right:median(.6,.9)};
    }''')


def quiet_then_medium(waveform):
    return eventually(lambda:shape(waveform),lambda p:0<p['left']<.2 and .25<p['right']<.6)


def quiet(waveform):
    return eventually(lambda:shape(waveform),lambda p:0<p['left']<.2 and 0<p['right']<.2)


def test_trim_split_undo_redo_waveform_pixels_and_playhead_scope(composition,tmp_path):
    host=media.TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId']
        source=imported(c,pid,'audio',segmented_audio(),'levels.wav',40,300)
        image=imported(c,pid,'image',png(160,90),'picture.png',40,40)
        nid=command(c,pid,'timeline.create',{'position':{'x':600,'y':250}},[])['location']['nodeId']
        for sid in [image,source]:edit(c,pid,nid,{'key':'add','sourceNodeId':sid})
        clip=read(c,pid,nid)['document']['data']['audioTracks'][0]['clips'][0]
        edit(c,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':TICKS,'sourceOut':3*TICKS})
        with sync_playwright() as pw:
            b=launch(pw)
            try:
                page=opened(b);errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                card=page.get_by_test_id('canvas-node-'+nid)
                overview=card.locator('.timeline-overview-row.is-audio .audio-waveform')
                quiet_then_medium(overview)
                expect(overview.locator('.waveform-cursor')).to_be_hidden()
                # Full-asset previews still show the original peaks and cursor.
                ordinary=page.get_by_test_id('canvas-node-'+source).locator('.audio-waveform')
                eventually(lambda:shape(ordinary),lambda p:p['first']>.5)
                expect(ordinary.locator('.waveform-cursor')).to_be_visible()
                for zoom in ['50','100','200','100']:
                    page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option(zoom)
                    assert overview.evaluate('e=>{const s=getComputedStyle(e);return [s.top,s.right,s.bottom,s.left].every(v=>v==="0px")&&s.pointerEvents==="none"}')
                    expect(overview.locator('.waveform-cursor')).to_be_hidden()
                e=editor(page,nid)
                clips=e.locator('.timeline-edit-track.is-audio .timeline-edit-clip')
                waveform=clips.locator('.audio-waveform');quiet_then_medium(waveform)
                expect(waveform.locator('.waveform-cursor')).to_be_hidden()
                # Live document changes repaint the existing canvas, including undo and redo.
                edit(c,pid,nid,{'key':'trim','clipId':clip['id'],'sourceIn':TICKS,'sourceOut':2*TICKS})
                quiet(waveform);quiet(overview)
                edit(c,pid,nid,{'key':'undo'});quiet_then_medium(waveform);quiet_then_medium(overview)
                edit(c,pid,nid,{'key':'redo'});quiet(waveform);quiet(overview)
                edit(c,pid,nid,{'key':'undo'});quiet_then_medium(waveform)
                edit(c,pid,nid,{'key':'split','clipId':clip['id'],'position':TICKS})
                expect(clips).to_have_count(2);expect(overview).to_have_count(2)
                quiet(clips.nth(0).locator('.audio-waveform'));quiet(overview.nth(0))
                for w in [clips.nth(1).locator('.audio-waveform'),overview.nth(1)]:
                    eventually(lambda:shape(w),lambda p:.25<p['left']<.6 and .25<p['right']<.6)
                # Zoom affects raster resolution, never which source interval is drawn.
                e.get_by_role('slider',name='时间线视图缩放',exact=True).fill('150')
                quiet(clips.nth(0).locator('.audio-waveform'))
                expected=c.snapshot(pid)
                playhead=e.get_by_label('时间线播放头',exact=True);expect(playhead).to_be_visible()
                assert playhead.evaluate('e=>getComputedStyle(e).backgroundColor')=='rgb(238, 238, 238)'
                e.get_by_role('button',name='播放时间线',exact=True).click()
                page.wait_for_function('Number(document.querySelector("[aria-label=时间线播放进度]").value)>3528000')
                e.get_by_role('button',name='暂停时间线',exact=True).click()
                assert playhead.evaluate('e=>parseFloat(e.style.left)')>180
                clips.nth(0).click();preview=e.get_by_label('片段预览',exact=True)
                expect(preview).to_have_attribute('data-ready','true')
                expect(preview.locator('.waveform-cursor')).to_be_visible()
                quiet(preview.locator('.audio-waveform'))
                preview.get_by_role('button',name='播放片段',exact=True).click()
                expect(preview).to_have_attribute('data-playing','true')
                expect(preview.get_by_role('slider',name='片段播放进度')).to_have_value('0')
                expect(preview.locator('audio')).to_have_js_property('paused',True)
                expect(preview.locator('audio')).to_have_js_property('currentTime',1)
                e.get_by_role('button',name='关闭时间线编辑器').click();quiet(overview.nth(0))
                assert not errors,errors
                assert c.snapshot(pid)==expected
            finally:b.close()
    finally:host.stop()
