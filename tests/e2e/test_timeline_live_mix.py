"""Saved desktop track controls update mixing without a transport reset."""
import json,subprocess,wave
from io import BytesIO
from pathlib import Path
from playwright.sync_api import sync_playwright,expect
from ..integration.test_task_closure import TaskHost,eventually
from ..integration.test_harmony_playback_4d_mix_browser import GAIN_PROBE
from .test_node_content import opened,command
from .test_node_toolbar import imported
from .test_timeline_editor import edit,read
TICKS=35280000
ROOT=Path(__file__).resolve().parents[2]


def test_saved_mute_and_zero_volume_preserve_video_and_audio_elements(tmp_path):
 host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
 try:
  c=host.start();pid=c.enter_workspace()['workspace']['projectId'];movie=tmp_path/'movie.mp4'
  subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=160x90:r=30:d=12','-c:v','libx264','-threads','1','-pix_fmt','yuv420p',str(movie)],check=True,timeout=30)
  vid=imported(c,pid,'video',movie.read_bytes(),'movie.mp4',200,0)
  def audio(name,x):
   body=BytesIO()
   with wave.open(body,'wb') as f:f.setparams((1,2,16000,0,'NONE','not compressed'));f.writeframes(b'\x10\x00'*16000*12)
   return imported(c,pid,'audio',body.getvalue(),name,x,300)
  bgm=audio('bgm.wav',0);voice=audio('voice.wav',300)
  nid=command(c,pid,'timeline.create',dict(position=dict(x=650,y=450)),[])['location']['nodeId']
  for source in [vid,bgm]:edit(c,pid,nid,dict(key='add',sourceNodeId=source))
  edit(c,pid,nid,dict(key='track.add'));track=read(c,pid,nid)['document']['data']['audioTracks'][1]['id'];edit(c,pid,nid,dict(key='add',sourceNodeId=voice,trackId=track))
  before=c.query(dict(contractVersion=1,projectId=pid,query='timeline.plan',payload=dict(nodeId=nid)))['plan'];source_state=c.snapshot(pid)
  with sync_playwright() as pw:
   browser=pw.chromium.launch(channel='chromium',chromium_sandbox=True);context=browser.new_context(viewport=dict(width=1600,height=1000));context.add_init_script(GAIN_PROBE);page=context.new_page()
   from opendirector_connection.discovery import discover,request_json
   page.goto(request_json(discover(),'/api/v1/host/bootstrap',dict(contractVersion=1))['url']);expect(page.locator('.project-sync-status')).to_have_text('已同步')
   choice=page.get_by_role('region',name='选择创作起点',exact=True)
   if choice.count():choice.get_by_role('button',name='从画布开始').click()
   page.get_by_test_id('canvas-node-'+nid).get_by_role('button',name='进入时间线编辑器',exact=True).click();editor=page.get_by_role('dialog',name='时间线编辑器');player=editor.get_by_test_id('timeline-player')
   player.get_by_role('slider',name='时间线监听音量',exact=True).fill('0.5')
   player.get_by_role('button',name='播放时间线',exact=True).click();page.wait_for_function('Number(document.querySelector("[aria-label=时间线播放进度]").value)/35280000>1.2')
   page.evaluate('''()=>{window.savedMixEvents=[];window.savedVideo=document.querySelector('.timeline-player video');for(const name of ['pause','seeking'])savedVideo.addEventListener(name,()=>savedMixEvents.push(name));window.savedAudio=[...document.querySelectorAll('.timeline-player audio')];window.mixTick=Number(document.querySelector('[aria-label=时间线播放进度]').value)}''')
   tracks=read(c,pid,nid)['document']['data']['audioTracks']
   for index,t in enumerate(tracks):
    control=editor.get_by_role('button',name=f'音频{index+1}静音',exact=True);control.click();eventually(lambda:read(c,pid,nid),lambda q:next(a for a in q['document']['data']['audioTracks'] if a['id']==t['id'])['muted'])
    control.click();eventually(lambda:read(c,pid,nid),lambda q:not next(a for a in q['document']['data']['audioTracks'] if a['id']==t['id'])['muted'])
    slider=editor.get_by_role('slider',name=f'音频{index+1}音量',exact=True)
    for volume in [0,.2]:
     slider.fill(str(volume));slider.dispatch_event('keyup',dict(key='ArrowRight'))
     eventually(lambda:read(c,pid,nid),lambda q:abs(next(a for a in q['document']['data']['audioTracks'] if a['id']==t['id'])['volume']-volume)<.00001)
   player.get_by_role('button',name='时间线静音',exact=True).click();page.wait_for_timeout(60)
   player.get_by_role('button',name='取消时间线静音',exact=True).click();page.wait_for_timeout(60)
   for volume in ['0','0.5']:
    player.get_by_role('slider',name='时间线监听音量',exact=True).fill(volume);page.wait_for_timeout(60)
   expect(editor.get_by_text('已保存',exact=True)).to_be_visible(timeout=15000)
   assert page.evaluate('savedMixEvents')==[]
   assert page.evaluate('savedVideo===document.querySelector(".timeline-player video")&&savedAudio.every(a=>a.isConnected)')
   assert page.evaluate('Number(document.querySelector("[aria-label=时间线播放进度]").value)>mixTick')
   expect(player.get_by_role('button',name='暂停时间线',exact=True)).to_be_visible();expect(player.locator('.timeline-buffering')).to_have_count(0)
   after=c.query(dict(contractVersion=1,projectId=pid,query='timeline.plan',payload=dict(nodeId=nid)))['plan'];assert before['fingerprint']!=after['fingerprint'];assert all(a['volume']==.2 and not a['muted'] for a in after['audio'])
   preserved=c.snapshot(pid);assert preserved['assets']==source_state['assets'] and preserved['resultVersions']==source_state['resultVersions']
   first=read(c,pid,nid)['document']['data']['visualTrack']['clips'][0]['id'];edit(c,pid,nid,dict(key='trim',clipId=first,sourceIn=0,sourceOut=10*TICKS));expect(player.get_by_role('button',name='播放时间线',exact=True)).to_be_visible(timeout=15000)
   (ROOT/'.local/harmony-4d-mix-fix/desktop-mix-observation.json').write_text(json.dumps(dict(scope='desktop-editor-real-saved-mixing',passed=True,deviceExecuted=False,formalFingerprintChanged=True,mixTransportEvents=[],masterMixChecked=True,sourcesAndResultsPreserved=True,structuralEditPaused=True),indent=2)+'\n');browser.close()
 finally:host.stop()
