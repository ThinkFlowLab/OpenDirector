"""Actual host termination after one frame handoff; resume the same immutable batch."""
import subprocess
from .test_task_closure import TaskHost,eventually,query,envelope,version
from ..e2e.test_node_toolbar import imported


def test_hard_restart_partial_frames_then_resume_without_partial_nodes_or_duplicate_assets(tmp_path):
    path=tmp_path/'source.mp4';subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=64x48:r=10:d=2','-c:v','libx264','-threads','1',str(path)],check=True,capture_output=True)
    host=TaskHost(tmp_path/'host',module='tests.local_media_host')
    try:
        c=host.start();pid=c.enter_workspace()['workspace']['projectId'];nid=imported(c,pid,'video',path.read_bytes(),'source.mp4',100,100)
        (host.directory/'pause-handoff').touch();base=query(c,pid,'media.edit_context',nodeId=nid)
        request=envelope(pid,'media.edit',{'nodeId':nid,'sourceResultVersionId':base['sourceResultVersionId'],'selectionRevision':base['selectionRevision'],
            'operation':{'key':'video.extract_frames','positions':[0,1000000,0],'ticksPerSecond':1000000}},base['expectedVersions'])
        receipt=c.submit(request);assert receipt['outcome']=='accepted';jid=receipt['jobIds'][0]
        eventually(lambda:(host.directory/'handoff-ready').exists(),bool);assert len(c.snapshot(pid)['nodes'])==1
        host.kill();(host.directory/'pause-handoff').unlink();c=host.start();c.enter_workspace(pid)
        d=eventually(lambda:query(c,pid,'job.get',jobId=jid),lambda d:d['task']['job']['status']=='interrupted')
        assert d['task']['job']['checkpoint']['recovery']['mode']=='restart_local' and len(c.snapshot(pid)['assets'])==1
        assert c.submit(request)==receipt
        job=d['task']['job'];assert c.submit(envelope(pid,'job.resume',{'jobId':jid},[version(job,'job')]))['outcome']=='applied'
        completed=eventually(lambda:query(c,pid,'job.get',jobId=jid),lambda d:d['task']['job']['status'] in {'succeeded','failed'},timeout=30)
        assert completed['task']['job']['status']=='succeeded',completed
        s=c.snapshot(pid);assert len(s['nodes'])==4 and len(s['assets'])==4 and len(s['jobs'])==1
        host.kill();c=host.start();c.enter_workspace(pid);assert c.snapshot(pid)==s
    finally:host.stop()
