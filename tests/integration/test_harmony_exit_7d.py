"""Native owner loss must stop the real host via stdin EOF, without exit callbacks."""

from tests.support.artifacts import artifact_directory
from contextlib import contextmanager
import ctypes
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import subprocess

from PIL import Image
from tests.integration.test_harmony_workbench_5e import native_host, command, descendants
from tests.e2e.test_node_toolbar import imported
from tests.e2e.test_timeline_editor import edit, read
from tests.integration.test_task_closure import eventually

ROOT=Path(__file__).resolve().parents[2]
OUT=artifact_directory('harmony-7cdef')


@contextmanager
def reap_orphaned_child():
    # Linux test containment only: do not leave a killed owner's orphan as a zombie.
    libc=ctypes.CDLL(None,use_errno=True); old=ctypes.c_int()
    assert libc.prctl(37,ctypes.byref(old),0,0,0)==0
    assert libc.prctl(36,1,0,0,0)==0
    try: yield
    finally: assert libc.prctl(36,old.value,0,0,0)==0


def test_native_owner_sigkill_stops_owned_render_and_preserves_original_job(tmp_path):
    OUT.mkdir(parents=True,exist_ok=True); source=ROOT/'apps/harmony/entry/src/main/cpp'; binary=tmp_path/'owner'
    subprocess.run(['g++','-std=c++17','-pthread','-I',str(source),str(ROOT/'tests/fixtures/harmony/native-tests/host_liveness_integration.cpp'),str(source/'host_supervisor.cpp'),str(source/'probe_runner.cpp'),'-o',str(binary)],check=True)
    with reap_orphaned_child():
        with native_host(tmp_path,binary,expected_owner_exit=-signal.SIGKILL) as (c,first,owner,state):
            pid=c.enter_workspace()['workspace']['projectId']
            body=BytesIO(); Image.new('RGB',(320,180),(40,70,90)).save(body,format='PNG')
            image=imported(c,pid,'image',body.getvalue(),'异常退出原件.png',0,0)
            nid=command(c,pid,'timeline.create',dict(position=dict(x=500,y=0)))['location']['nodeId']
            edit(c,pid,nid,dict(key='add',sourceNodeId=image))
            clip=read(c,pid,nid)['document']['data']['visualTrack']['clips'][0]['id']
            edit(c,pid,nid,dict(key='duration',clipId=clip,duration=120*35280000))
            document=read(c,pid,nid)['document']
            snap=c.snapshot(pid); node=next(n for n in snap['nodes'] if n['id']==nid)
            versions=[dict(objectType='node',id=nid,revision=node['revision'])]+[dict(objectType='editor_document',id=d['id'],revision=d['revision']) for d in snap['editorDocuments'] if d['ownerNodeId']==nid]
            receipt=command(c,pid,'timeline.render',dict(delivery='video_node',nodeId=nid),versions); jid=receipt['jobIds'][0]
            def ffmpeg():
                found=[]
                for child in descendants(first['pid']):
                    try:
                        if (Path('/proc')/str(child)/'comm').read_text().strip()=='ffmpeg':found.append(child)
                    except OSError:pass
                return found
            children=eventually(ffmpeg,bool,timeout=30)
            owner.kill(); owner.wait(timeout=5)
        def reaped():
            child,status=os.waitpid(first['pid'],os.WNOHANG)
            if child: assert os.waitstatus_to_exitcode(status)==0
            return child==first['pid']
        try:
            eventually(reaped,bool,timeout=25)
            assert not any((Path('/proc')/str(child)).exists() for child in children)
        finally:
            if (Path('/proc')/str(first['pid'])).exists():
                os.kill(first['pid'],signal.SIGKILL); os.waitpid(first['pid'],0)
            for child in children:
                if (Path('/proc')/str(child)).exists():
                    os.kill(child,signal.SIGKILL)
                    try:os.waitpid(child,0)
                    except ChildProcessError:pass
        assert not any((Path('/proc')/str(child)).exists() for child in children)
    with native_host(tmp_path,binary) as (c,second,owner,state):
        assert second['instanceId']!=first['instanceId']; c.enter_workspace(pid)
        job=eventually(lambda:c.query(dict(contractVersion=1,projectId=pid,query='job.get',payload=dict(jobId=jid)))['task']['job'],lambda j:j['status']=='interrupted',timeout=20)
        assert job['checkpoint']['recovery']['mode']=='restart_local'
        assert len(c.snapshot(pid)['jobs'])==1 and c.operation(pid,receipt['operationId'])['receipt']==receipt
        assert read(c,pid,nid)['document']==document
    (OUT/'owner-loss.json').write_text(json.dumps(dict(passed=True,deviceExecuted=False,ownerSignal='SIGKILL',stdinEofStop=True,hostReaped=True,ownedChildrenReaped=True,originalJobPreserved=True,duplicateJobs=0,jobId=jid,projectId=pid),indent=2)+'\n')
