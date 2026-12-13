"""Newly assembled original local tools over the actual production services."""

from tests.support.artifacts import artifact_directory
import hashlib
import json
from pathlib import Path
import subprocess

from tests.integration.test_harmony_agent_5c import product_host
from packages.backend.tests.test_agent_tools import start,invoke,records
from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET
from packages.backend.tests.test_text_generation import imported
from tests.e2e.test_node_content import png

ROOT=Path(__file__).resolve().parents[2]


def test_local_tools_create_edit_history_plan_and_render_real_output(tmp_path,monkeypatch):
    monkeypatch.setenv('OPENDIRECTOR_SUBTITLE_FONT',str(ROOT/'apps/harmony/media/payload/fonts/NotoSansCJKsc-Regular.otf'))
    def deny_model(_):raise AssertionError('Local media workflow must not request a cloud model')
    with product_host(tmp_path,deny_model) as (r,c,_):
        pid=c.enter_workspace()['workspace']['projectId']
        t=dict(r=r,pid=pid,s=r.assistant,session=r.assistant.create_session(pid),bridge=r.agent_tools)
        # This manual bridge script records a synthetic model step per call;
        # allow its full finite sequence without changing production budgets.
        start(t,budget={**DEFAULT_BUDGET,'modelRequests':48})
        def ok(name,args):
            out=invoke(t,name,args);assert out['status']=='succeeded',out;return out
        from opendirector_backend.modules.assistant.tools import ToolRegistry
        assert r.agent_tools.registry.describe()==ToolRegistry(r.nodes.catalog).describe()
        made={kind:ok('node_create',dict(kind=kind,title='已开放的'+kind)) for kind in ['text','image','video','audio']}
        source=imported(r,pid,'image',png(960,640),'原始图片.png')
        current=ok('media_edit_context',dict(nodeId=source['id']))
        changed=ok('media_edit',dict(nodeId=source['id'],basisRef=current['basisRef'],operation=dict(key='image.transform',rotation=90,flipHorizontal=True,aspectRatio='1:1')))
        assert changed['data']['waitResult']['outcome']=='completed'
        timeline=ok('timeline_create',dict(title='原版工具生成的编排'));nid=timeline['data']['nodeId']
        status=ok('history_status',{})
        ok('history_undo',dict(basisRef=status['basisRef'],actionId=status['data']['undo']['actionId']))
        assert not any(n['id']==nid for n in r.projects.read(pid)['nodes'])
        status=ok('history_status',{});ok('history_redo',dict(basisRef=status['basisRef'],actionId=status['data']['redo']['actionId']))
        def change(operation):
            basis=ok('timeline_get',dict(nodeId=nid))
            return ok('timeline_edit',dict(nodeId=nid,basisRef=basis['basisRef'],operation=operation))
        source_basis=ok('node_read',dict(nodeId=source['id']))
        change(dict(key='add',sourceNodeId=source['id'],sourceBasisRef=source_basis['basisRef']))
        row=ok('timeline_get',dict(nodeId=nid))['data']['items'][0]
        change(dict(key='duration',clipId=row['clipId'],durationSeconds=1))
        text=made['text'];tid=text['location']['nodeId']
        ok('text_save',dict(nodeId=tid,basisRef=text['basisRef'],text='中文成片验收'))
        basis=ok('node_read',dict(nodeId=tid));change(dict(key='add',sourceNodeId=tid,sourceBasisRef=basis['basisRef']))
        textrow=next(i for i in ok('timeline_get',dict(nodeId=nid))['data']['items'] if i['kind']=='text')
        change(dict(key='duration',clipId=textrow['clipId'],durationSeconds=1))
        plan=ok('timeline_plan',dict(nodeId=nid));assert plan['data']['canRender']
        rendered=ok('timeline_render',dict(nodeId=nid,basisRef=plan['basisRef']))
        assert rendered['data']['waitResult']['outcome']=='completed'
        links=records(t,'job_link');assert len(links)==2
        state=c.snapshot(pid);assert len(state['jobs'])==2 and all(j['status']=='succeeded' for j in state['jobs'])
        render_job=next(j for j in state['jobs'] if j['kind']=='timeline_render');asset=next(a for a in state['assets'] if a['id']==render_job['outputs'][0]['asset']['assetId'])
        path=r.projects.store.directory(pid)/asset['storageKey']
        assert 'sha256:'+hashlib.sha256(path.read_bytes()).hexdigest()==asset['fingerprint']
        probe=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,check=True).stdout)
        video=next(s for s in probe['streams'] if s['codec_type']=='video');audio=next(s for s in probe['streams'] if s['codec_type']=='audio')
        assert video['codec_name']=='h264' and audio['codec_name']=='aac' and video['avg_frame_rate']=='30/1'
        assert abs(float(probe['format']['duration'])-1)<.05
        # Preserve a development artifact, never put it in the application payload.
        evidence=artifact_directory('harmony-5d');(evidence/'local-tools-output.mp4').write_bytes(path.read_bytes())
        (evidence/'local-tools-output.json').write_text(json.dumps(dict(projectId=pid,nodeId=nid,jobId=render_job['id'],asset=asset,probe=probe),ensure_ascii=False,indent=2)+'\n')
        last=records(t,'tool_call')[-1]
        assert r.agent_tools.execute(pid,t['run']['runId'],last['id'])==rendered
        assert c.snapshot(pid)==state
