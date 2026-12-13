import json
from time import monotonic
import pytest
from playwright.sync_api import expect
from .test_assistant_selection_preview import app,desktop_agent_web,harmony_agent_web
from .test_motion_editor import setup,open_editor,work,count
from .test_agent_web import sse
from tests.support.spatial_samples import sample
from packages.backend.tests.motion_author_fixtures import author,canonical


@pytest.mark.parametrize('kind',['parallax','shader'])
def test_generated_spatial_content_uses_existing_editor_preview_tracks_and_history(app,kind,tmp_path):
    h=app;page=h['page'];good=canonical(sample(kind))
    if 'runtime' in h:
        from packages.backend.tests.test_motion_stage4_frames import desktop
        h['runtime'].jobs.output_consumer.motion_generation.frames=desktop(h['runtime'])
    h['state']['respond']=lambda _:sse(json.dumps(author(good),ensure_ascii=False))
    nid=setup(h);editor=open_editor(h,nid)
    editor.get_by_role('textbox',name='动效生成提示词',exact=True).fill('重新设计为'+kind+'动效，保持可编辑。')
    send=editor.get_by_role('button',name='生成动效',exact=True)
    expect(send).to_be_enabled(timeout=20000);send.click()
    until=monotonic()+90
    while monotonic()<until:
        state=work(h,nid)
        if state['bundle']==good and not state['working']['dirty']:break
        page.wait_for_timeout(150)
    assert state['bundle']==good and not state['working']['dirty'],state
    assert count(h,nid)==2 and len(h['requests'])==1
    expect(editor.get_by_role('button',name='选择图层 透视场景',exact=True)).to_be_visible()
    canvas=editor.get_by_label('动效画面',exact=True)
    expect(canvas).to_have_attribute('data-motion-frame','0')
    before=canvas.evaluate('c=>c.toDataURL()')
    editor.get_by_role('button',name='播放动效',exact=True).click();page.wait_for_timeout(800)
    after=canvas.evaluate('c=>c.toDataURL()');assert before!=after
    page.screenshot(path=str(tmp_path/f'motion-{kind}-editor.png'))
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    expect(editor).to_have_count(0,timeout=20000)
    assert count(h,nid)==2 and not h['errors'],h['errors']


def test_spatial_capture_filmstrip_keeps_editor_and_capture_within_two_contexts(app):
    from tests.support.motion_acceptance import save_motion
    h=app;page=h['page'];nid=setup(h,content=False)
    if 'runtime' in h:
        from packages.backend.tests.test_motion_stage4_frames import desktop
        from opendirector_backend.modules.motion.execution import MotionExecution
        r=h['runtime'];r.jobs.executors._profiles['local.motion']=MotionExecution(r.projects,r.assets,desktop(r),r.processes).profile()
    page.evaluate('''()=>{
      window.spatialContexts=[];const original=HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext=function(type,...args){
        const value=original.call(this,type,...args);
        if(type==='webgl2'&&value&&!spatialContexts.includes(value))spatialContexts.push(value);
        return value;
      };
    }''')
    save_motion(h['client'],h['pid'],nid,sample('shader'))
    page.wait_for_timeout(300);editor=open_editor(h,nid)
    expect(editor.get_by_role('slider',name='动效播放进度',exact=True)).to_be_enabled(timeout=20000)
    editor.get_by_role('button',name='取帧',exact=True).click()
    dialog=page.get_by_role('dialog',name='动效取帧',exact=True)
    expect(dialog.get_by_role('button',name='当前帧',exact=True)).to_be_enabled(timeout=20000)
    expect(dialog.locator('.media-time-filmstrip img')).to_have_count(12,timeout=20000)
    assert page.evaluate('spatialContexts.filter(c=>!c.isContextLost()).length')<=2
    dialog.get_by_role('button',name='关闭动效取帧',exact=True).click();expect(dialog).to_have_count(0)
    editor.get_by_role('button',name='关闭动效编辑器',exact=True).click()
    assert not h['errors'],h['errors']
