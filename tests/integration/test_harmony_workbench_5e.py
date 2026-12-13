"""Normal interactions and native-owned real render shutdown, without stage routes."""

from tests.support.artifacts import artifact_directory
from contextlib import contextmanager
from io import BytesIO
import json,os,shutil,subprocess,sys,time
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from playwright.sync_api import expect
from opendirector_cli.client import LocalClient
from opendirector_connection.discovery import discovery_path,read_private_json
from opendirector_local.harmony_paths import HarmonyApplicationPaths
from tests.integration.test_harmony_canvas_5b import harmony_host,product_workbench,test_body_ime_clipboard_keys_versions_and_project_recycle
from tests.integration.test_harmony_agent_5c import agent_web
from tests.e2e.test_agent_web import assistant
from tests.e2e.test_timeline_editor import edit,read
from tests.e2e.test_node_toolbar import imported
from tests.integration.test_task_closure import eventually

ROOT=Path(__file__).resolve().parents[2]
OUT=artifact_directory('harmony-5e')


def test_normal_window_dialog_focus_and_assistant_ime(agent_web):
    h=agent_web;page=h['page'];panel,editor=assistant(h)
    editor.fill('中文输入与换行')
    editor.dispatch_event('compositionstart',dict(data='候选'))
    editor.dispatch_event('keydown',dict(key='Enter',code='Enter',keyCode=229,isComposing=True))
    editor.dispatch_event('compositionend',dict(data='候选'))
    assert h['requests']==[]
    editor.press('Shift+Enter');page.keyboard.insert_text('第二行 😀')
    expect(editor).to_have_text('中文输入与换行\n第二行 😀')
    observations=[]
    for width,height in [(1600,1000),(800,600),(360,640),(1920,1080)]:
        page.set_viewport_size(dict(width=width,height=height));page.wait_for_timeout(250)
        assert page.evaluate('document.documentElement.scrollWidth===innerWidth')
        box=panel.bounding_box();assert box['x']>=-1 and box['x']+box['width']<=width+1
        expect(panel.get_by_role('button',name='发送消息',exact=True)).to_be_visible()
        observations.append(dict(width=width,height=height,assistantWithinViewport=True))
    page.set_viewport_size(dict(width=1600,height=1000))
    for name in ['素材库','技能库']:
        button=page.get_by_role('button',name=name,exact=True);button.click()
        dialog=page.get_by_role('dialog',name=name,exact=True);expect(dialog).to_be_visible()
        dialog.get_by_role('button',name='关闭'+name,exact=True).click()
        expect(dialog).to_have_count(0);expect(button).to_be_focused()
    expect(editor).to_have_text('中文输入与换行\n第二行 😀');assert h['requests']==[] and h['errors']==[]
    (OUT/'window-ime.json').write_text(json.dumps(dict(passed=True,viewports=observations,syntheticCompositionEvents=True,deviceExecuted=False),indent=2)+'\n')


def command(c,pid,name,payload,versions=()):
    result=c.submit(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command=name,payload=payload,expectedVersions=list(versions)))
    assert result['outcome'] in {'applied','accepted'},result
    return result


def descendants(pid):
    result=set();pending=[pid]
    while pending:
        parent=pending.pop()
        for task in (Path('/proc')/str(parent)/'task').glob('*'):
            try:children=[int(p) for p in (task/'children').read_text().split()]
            except (OSError,ValueError):continue
            for child in children:
                if child not in result:result.add(child);pending.append(child)
    return result


@contextmanager
def native_host(root,binary,*,expected_owner_exit=0,entry_wrapper=None):
    files=root/'files';cache=root/'cache';app=root/'app'
    files.mkdir(exist_ok=True);cache.mkdir(exist_ok=True);app.mkdir(exist_ok=True)
    shutil.copyfile(ROOT/'apps/harmony/python/runtime_host.py',app/'runtime_host.py')
    if not (app/'workbench').exists():shutil.copytree(ROOT/'apps/web/dist',app/'workbench')
    (app/'media/bin').mkdir(parents=True,exist_ok=True);(app/'media/fonts').mkdir(exist_ok=True)
    for name in ['ffmpeg','ffprobe']:
        path=app/'media/bin'/name
        if not path.exists():path.symlink_to(shutil.which(name))
    font=app/'media/fonts/NotoSansCJKsc-Regular.otf'
    if not font.exists():font.symlink_to(ROOT/'apps/harmony/media/payload/fonts/NotoSansCJKsc-Regular.otf')
    status=root/'native-status.json';stop=root/'native-stop';stop.unlink(missing_ok=True);status.unlink(missing_ok=True)
    environment=dict(os.environ,PYTHONPATH=':'.join(str(ROOT/p) for p in ['apps/local/src','packages/backend/src','packages/connection/src','packages/contracts/src']))
    log=(root/'native.log').open('a')
    entry=app/'runtime_host.py'
    if entry_wrapper is not None:
        entry=app/'test-entry.py';entry.write_text(entry_wrapper)
    process=subprocess.Popen([str(binary),sys.executable,str(entry),str(files),json.dumps(dict(cacheDir=str(cache),sdkApiVersion=26)),str(status),str(stop)],env=environment,stdout=log,stderr=log)
    def state():
        try:return json.loads(status.read_text())
        except (OSError,ValueError):return {}
    try:
        eventually(state,lambda s:s.get('state')=='ready' and s.get('liveness',{}).get('state')=='ready',timeout=50)
        paths=HarmonyApplicationPaths(files,cache).application_paths();record=read_private_json(discovery_path(paths))
        yield LocalClient(record['url'],token=record['token']),record,process,state
    finally:
        stop.touch()
        try:process.wait(timeout=25)
        except subprocess.TimeoutExpired:process.kill();process.wait();raise AssertionError((root/'native.log').read_text())
        log.close()
        assert process.returncode==expected_owner_exit,(root/'native.log').read_text()
        if expected_owner_exit==0:
            final=state();assert final['state']=='stopped' and not final['running'] and final['signal']==0,final


def test_native_owner_closes_real_render_reaps_ffmpeg_and_resumes_original_job(tmp_path):
    binary=OUT/'native-owner';source=ROOT/'apps/harmony/entry/src/main/cpp'
    subprocess.run(['g++','-std=c++17','-pthread','-I',str(source),str(ROOT/'tests/fixtures/harmony/native-tests/host_liveness_integration.cpp'),str(source/'host_supervisor.cpp'),str(source/'probe_runner.cpp'),'-o',str(binary)],check=True)
    with native_host(tmp_path,binary) as (c,first,owner,state):
        pid=c.enter_workspace()['workspace']['projectId']
        body=BytesIO();Image.new('RGB',(320,180),(60,110,160)).save(body,format='PNG')
        image=imported(c,pid,'image',body.getvalue(),'原件.png',0,0)
        nid=command(c,pid,'timeline.create',dict(position=dict(x=500,y=0)))['location']['nodeId']
        edit(c,pid,nid,dict(key='add',sourceNodeId=image))
        doc=read(c,pid,nid);clip=doc['document']['data']['visualTrack']['clips'][0]['id']
        edit(c,pid,nid,dict(key='duration',clipId=clip,duration=120*35280000))
        document=read(c,pid,nid)['document']
        snap=c.snapshot(pid);node=next(n for n in snap['nodes'] if n['id']==nid)
        versions=[dict(objectType='node',id=nid,revision=node['revision'])]+[dict(objectType='editor_document',id=d['id'],revision=d['revision']) for d in snap['editorDocuments'] if d['ownerNodeId']==nid]
        receipt=command(c,pid,'timeline.render',dict(delivery='video_node',nodeId=nid),versions);jid=receipt['jobIds'][0]
        def running_ffmpeg():
            result=[]
            for child in descendants(first['pid']):
                try:
                    if (Path('/proc')/str(child)/'comm').read_text().strip()=='ffmpeg':result.append(child)
                except OSError:pass
            return result
        children=eventually(running_ffmpeg,bool,timeout=30)
        # Context exit calls the real C++ HostSupervisor::Stop, then waits/reaps.
    assert not (Path('/proc')/str(first['pid'])).exists()
    assert not any((Path('/proc')/str(child)).exists() for child in children)
    with native_host(tmp_path,binary) as (c,second,owner,state):
        assert second['instanceId']!=first['instanceId']
        c.enter_workspace(pid);get=lambda:c.query(dict(contractVersion=1,projectId=pid,query='job.get',payload=dict(jobId=jid)))['task']['job']
        job=eventually(get,lambda j:j['status']=='interrupted',timeout=20)
        assert len(c.snapshot(pid)['jobs'])==1
        assert read(c,pid,nid)['document']==document
        assert job['checkpoint']['recovery']['mode']=='restart_local'
        command(c,pid,'job.resume',dict(jobId=jid),[dict(objectType='job',id=jid,revision=job['revision'])])
        job=eventually(get,lambda j:j['status'] in {'succeeded','failed'},timeout=90);assert job['status']=='succeeded',job
        assert len(c.snapshot(pid)['jobs'])==1 and len(c.snapshot(pid)['assets'])==2
        final_state=c.snapshot(pid)
    with native_host(tmp_path,binary) as (c,third,owner,state):
        c.enter_workspace(pid);assert c.snapshot(pid)==final_state
    (OUT/'native-render-stop.json').write_text(json.dumps(dict(passed=True,deviceExecuted=False,realNativeSupervisor=True,productionEntry=True,formalRenderJob=jid,projectId=pid,hostPid=first['pid'],ownedFfmpegPids=children,childrenReaped=True,resumedSameJob=True,reopenPreserved=True),indent=2)+'\n')
