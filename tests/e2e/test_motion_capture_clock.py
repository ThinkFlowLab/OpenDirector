"""Deterministic RAF clock boundaries in the shared capture UI over both hosts."""
from pathlib import Path

from playwright.sync_api import expect
from .test_assistant_selection_preview import app, desktop_agent_web, harmony_agent_web
from .test_node_content import settle
from tests.support.motion_acceptance import populate


# RAF timestamps describe frame start and may precede the effect's performance.now().
# Preserve normal scheduling (including GSAP's independent ticker), but supply an
# early frame-start or a long elapsed interval while the capture UI is playing.
CAPTURE_CLOCK = r'''() => {
  const request=window.requestAnimationFrame.bind(window);
  window.captureClock={mode:'early',positions:[]};
  window.requestAnimationFrame=callback=>{
    const scheduledAt=performance.now();
    return request(timestamp=>{
      const active=document.querySelector('[role="dialog"][aria-label="动效取帧"] button[aria-label="暂停编辑预览"]');
      callback(!active?timestamp:scheduledAt+(captureClock.mode==='early'?-8:100000));
    });
  };
  window.captureClock.observe=()=>{
    const track=document.querySelector('[role="dialog"][aria-label="动效取帧"] [role="slider"]');
    captureClock.positions=[Number(track.getAttribute('aria-valuenow'))];
    captureClock.observer=new MutationObserver(()=>captureClock.positions.push(Number(track.getAttribute('aria-valuenow'))));
    captureClock.observer.observe(track,{attributes:true,attributeFilter:['aria-valuenow']});
  };
}'''


def test_motion_capture_clock_start_resume_end_replay_and_seek(app):
    h=app;page=h['page'];c=h['client'];pid=h['pid']
    data=populate(c,pid);page.reload();settle(page)
    page.get_by_role('combobox',name='当前缩放比例',exact=True).select_option('100')
    if 'runtime' in h:
        # Linux browser validation uses the real common compositor with its desktop
        # frame port; this does not stand in for ArkWeb device validation.
        from opendirector_backend.infrastructure.motion_frames import DesktopMotionFrames
        from opendirector_backend.modules.motion.execution import MotionExecution
        r=h['runtime'];port=DesktopMotionFrames(r.assets);port.font=r.motion_frames.font
        port.configure(Path(__file__).resolve().parents[2]/'apps/web/dist')
        r.jobs.executors._profiles['local.motion']=MotionExecution(r.projects,r.assets,port,r.processes).profile()
    page.evaluate(CAPTURE_CLOCK);before=c.snapshot(pid)

    for kind in ('landscape','portrait','transparent'):
        card=page.get_by_test_id('canvas-node-'+data['nodes'][kind]);card.locator('.node-card-heading').click()
        take=page.get_by_role('toolbar',name='节点工具栏',exact=True).get_by_role('button',name='取帧',exact=True)
        expect(take).to_be_enabled(timeout=15000);take.click()
        dialog=page.get_by_role('dialog',name='动效取帧',exact=True)
        current=dialog.get_by_role('button',name='当前帧',exact=True);expect(current).to_be_enabled(timeout=15000)
        track=dialog.get_by_role('slider',name='取帧时间轴',exact=True)
        play=dialog.get_by_role('button',name='播放编辑预览',exact=True)
        pause=dialog.get_by_role('button',name='暂停编辑预览',exact=True)
        last=int(track.get_attribute('aria-valuemax'))

        # An early callback at frame zero must keep playback and capture available.
        track.focus();track.press('Home');play.click()
        page.wait_for_timeout(140)
        expect(dialog.get_by_role('alert')).to_have_count(0);current.click()
        assert int(dialog.locator('.media-frame-entry').get_attribute('data-frame'))>=0
        expect(play).to_be_enabled()

        # Resuming a nonzero frame must not briefly step backwards.
        track.focus();track.press('Home')
        for _ in range(12):track.press('ArrowRight')
        expect(track).to_have_attribute('aria-valuenow','12')
        page.evaluate('captureClock.observe()');play.click();page.wait_for_timeout(140)
        pause.click();positions=page.evaluate('()=>{captureClock.observer.disconnect();return captureClock.positions}')
        assert len(positions)>1 and min(positions)>=12,positions
        stopped=track.get_attribute('aria-valuenow');page.wait_for_timeout(100)
        expect(track).to_have_attribute('aria-valuenow',stopped)

        # Large elapsed times land on the last legal frame and pause. Replay from
        # there restarts at zero and tolerates an early callback again.
        page.evaluate("captureClock.mode='late'");play.click()
        expect(track).to_have_attribute('aria-valuenow',str(last));expect(play).to_be_enabled()
        page.evaluate("captureClock.mode='early';captureClock.observe()");play.click();page.wait_for_timeout(140)
        expect(pause).to_be_enabled();expect(dialog.get_by_role('alert')).to_have_count(0)
        positions=page.evaluate('()=>{captureClock.observer.disconnect();return captureClock.positions}')
        assert 0 in positions and all(0<=n<=last for n in positions),positions

        # Seeking while playing, hiding, and closing all stop its clock.
        track.focus();track.press('End');expect(play).to_be_enabled()
        page.wait_for_timeout(100);expect(track).to_have_attribute('aria-valuenow',str(last))
        play.click();page.wait_for_timeout(80)
        page.evaluate('''()=>{
          Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});
          document.dispatchEvent(new Event('visibilitychange'));delete document.hidden;
        }''')
        expect(play).to_be_enabled();stopped=track.get_attribute('aria-valuenow');page.wait_for_timeout(100)
        expect(track).to_have_attribute('aria-valuenow',stopped)
        play.click();expect(pause).to_be_enabled()
        dialog.get_by_role('button',name='关闭动效取帧',exact=True).click()
        expect(dialog).to_have_count(0)

    assert c.snapshot(pid)==before
    assert not h['requests'] and not h['errors'],h['errors']
