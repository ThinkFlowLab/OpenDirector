"""Cross-step acceptance, execution, publication and public recovery via a real host."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic,sleep
from uuid import uuid4

import pytest
from opendirector_cli.client import LocalClient
from opendirector_connection.control import HostControl
from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from ..job_support import CONFIG,MODEL


def envelope(pid,name,payload,versions=()):
    return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':name,
            'expectedVersions':list(versions),'payload':payload}


def version(value,kind='node'):return {'objectType':kind,'id':value['id'],'revision':value['revision']}
def node(client,pid,nid):return next(n for n in client.snapshot(pid)['nodes'] if n['id']==nid)
def query(client,pid,name,**payload):return client.query({'contractVersion':1,'projectId':pid,'query':name,'payload':payload})
def submit(client,pid,name,payload,versions=()):return client.submit(envelope(pid,name,payload,versions))


def cli(*args,code=0):
    value=subprocess.run([sys.executable,'-m','opendirector_cli',*args],capture_output=True,text=True,timeout=40)
    assert value.returncode==code,(value.stdout,value.stderr)
    return json.loads(value.stdout)


def eventually(read,predicate,timeout=20):
    deadline=monotonic()+timeout;latest=None
    while monotonic()<deadline:
        latest=read()
        if predicate(latest):return latest
        sleep(.04)
    raise AssertionError('Timed out: '+str(latest))


class TaskHost:
    def __init__(self,directory,module='tests.task_host'):
        self.directory=directory;self.module=module;directory.mkdir();self.process=None;self.log=(directory/'host.log').open('a')
    def start(self):
        self.process=subprocess.Popen([sys.executable,'-m',self.module,str(self.directory)],stdout=self.log,stderr=self.log)
        def ready():
            assert self.process.poll() is None,(self.directory/'host.log').read_text()
            try:return HostControl().status()
            except ContractError:return None
        eventually(ready,lambda v:v and v['state']=='ready')
        return LocalClient(timeout=10)
    def kill(self):
        self.process.kill();self.process.wait(timeout=5)
    def stop(self):
        (self.directory/'pause-publication').unlink(missing_ok=True)
        if self.process and self.process.poll() is None:
            try:HostControl().stop(timeout=20)
            finally:
                if self.process.poll() is None:self.process.wait(timeout=10)
        self.log.close()
    def release(self,jid):(self.directory/('release-'+jid)).touch()
    def entered(self,jid):
        path=self.directory/('entered-'+jid)
        eventually(lambda:path.exists(),bool)
        return json.loads(path.read_text())
    def calls(self):
        path=self.directory/'calls.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def seed(count=1,prompt='original'):
    """Only the test setup writes a model binding; all task operations use public APIs."""
    r=create_runtime()
    try:
        pid=r.projects.create('M3 综合验收')['id'];targets=[]
        out=r.commands.submit(envelope(pid,'node.create',{'kind':'text','title':'参考','position':{'x':10,'y':50}}))
        sid=out['location']['nodeId'];source=next(n for n in r.projects.read(pid)['nodes'] if n['id']==sid)
        assert r.commands.submit(envelope(pid,'node.save_text',{'nodeId':sid,'text':'original reference','format':'plain',
            'baseResultVersionId':None,'baseSelectionRevision':0,'importToken':None},[version(source)]))['outcome']=='applied'
        for index in range(count):
            out=r.commands.submit(envelope(pid,'node.create',{'kind':'text','title':'目标 '+str(index+1),'position':{'x':400+index*350,'y':50}}))
            nid=out['location']['nodeId'];target=next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)
            assert r.commands.submit(envelope(pid,'generation.save',{'nodeId':nid,'specId':None,'promptParts':[{'type':'text','text':prompt}],
                'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},[version(target)]))['outcome']=='applied'
            state=r.projects.read(pid);target=next(n for n in state['nodes'] if n['id']==nid)
            spec=next(s for s in state['generationSpecs'] if s['ownerNodeId']==nid)
            with r.projects.open(pid).transaction() as tx:
                spec={**spec,'revision':spec['revision']+1,'modelBinding':{
                    'modelConfigId':CONFIG,'modelId':MODEL['modelId'],'capabilityKey':MODEL['capabilityKey']}}
                tx.update('generationSpecs',spec,spec['revision']-1)
            assert r.commands.submit(envelope(pid,'reference.add',{'sourceNodeId':sid,'targetNodeId':nid,'role':'reference'},
                [version(target),version(spec,'generation_spec')]))['outcome']=='applied'
            targets.append(nid)
        return pid,sid,targets
    finally:r.archives.close();r.processes.shutdown();r.projects.close_all()


@pytest.fixture
def task_host(tmp_path):
    host=TaskHost(tmp_path/'controlled-host')
    yield host
    host.stop()


def generation(client,pid,nid):
    config=query(client,pid,'generation.get',nodeId=nid)
    return envelope(pid,'creation.submit',{'nodeId':nid,'source':'generation','specId':config['spec']['id']},config['expectedVersions'])


def control(client,pid,jid,action):
    current=query(client,pid,'job.get',jobId=jid)['task']['job']
    return envelope(pid,'job.'+action,{'jobId':jid},[version(current,'job')])


def finished(client,pid,jid):
    return eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda v:v['task']['job']['status'] in {'succeeded','failed','cancelled'})


def test_live_http_cli_concurrent_replay_freezes_inputs_and_releases_asset_only_after_completion(task_host,tmp_path):
    pid,sid,(nid,)=seed();client=task_host.start();client.enter_workspace(pid);command=generation(client,pid,nid)
    def duplicate(_):
        connection=LocalClient(timeout=10)
        try:return connection.submit(deepcopy(command))
        except ContractError as error:
            if error.code!='RECEIPT_UNKNOWN':raise
            # A competing live writer can make the HTTP reply uncertain; keep the original identity.
            def receipt():
                try:return connection.operation(pid,command['operationId'])['receipt']
                except ContractError as pending:
                    if pending.code not in {'OPERATION_NOT_FOUND','RECEIPT_UNKNOWN','HOST_RECOVERING'}:raise
            return eventually(receipt,lambda value:value is not None)
    with ThreadPoolExecutor(2) as pool:
        receipts=list(pool.map(duplicate,range(2)))
    assert receipts[0]==receipts[1] and receipts[0]['outcome']=='accepted'
    jid=receipts[0]['jobIds'][0];frozen=task_host.entered(jid);detail=query(client,pid,'job.get',jobId=jid)
    aid=detail['inputSnapshot']['resolvedInputs'][0]['asset']['assetId']
    impact=query(client,pid,'assets.delete_preview',assetIds=[aid])['impact']
    assert not impact['allowed'] and impact['items'][0]['activeJobIds']==[jid]
    assert submit(client,pid,'assets.delete',{'assetIds':[aid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])['error']['code']=='ASSET_DELETE_BLOCKED'
    current=node(client,pid,sid)
    assert submit(client,pid,'node.save_text',{'nodeId':sid,'text':'later reference','format':'plain',
        'baseResultVersionId':current['currentResultVersionId'],'baseSelectionRevision':current['selectionRevision'],'importToken':None},[version(current)])['outcome']=='applied'
    config=query(client,pid,'generation.get',nodeId=nid);spec=config['spec']
    assert submit(client,pid,'generation.save',{'nodeId':nid,'specId':spec['id'],'promptParts':[{'type':'text','text':'later prompt'}],
        'modelBinding':spec['modelBinding'],'parameterSchemaKey':spec['parameterSchemaKey'],'parameters':spec['parameters']},config['expectedVersions'])['outcome']=='applied'
    task_host.release(jid);detail=finished(client,pid,jid)
    assert detail['task']['job']['status']=='succeeded' and detail['inputSnapshot']==frozen['snapshot']
    assert detail['adoptions'][0]['outcome']=='retained' and 'CONFIGURATION_CHANGED' in detail['adoptions'][0]['reasons']
    output=detail['task']['job']['outputs'][0];destination=tmp_path/'actual.txt'
    cli('asset','download','--project',pid,'--asset',output['asset']['assetId'],'--output',str(destination))
    assert destination.read_text()=='frozen:original|original reference'
    impact=query(client,pid,'assets.delete_preview',assetIds=[aid])['impact'];assert impact['allowed']
    assert submit(client,pid,'assets.delete',{'assetIds':[aid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])['outcome']=='applied'
    saved=client.snapshot(pid)
    assert len(saved['jobs'])==len(saved['inputSnapshots'])==1
    task_host.kill();client=task_host.start()
    assert cli('job','get',jid,'--project',pid)==query(client,pid,'job.get',jobId=jid)
    assert client.submit(command)==receipts[0] and client.snapshot(pid)==saved
    assert [c['jobId'] for c in task_host.calls()]==[jid]


@pytest.mark.parametrize('change,reason',[('lock','TARGET_LOCKED'),('delete','TARGET_DELETED')])
def test_public_target_changes_preserve_outputs_and_never_overwrite_or_recreate(task_host,change,reason):
    pid,_sid,(nid,)=seed();client=task_host.start();command=generation(client,pid,nid)
    receipt=client.submit(command);jid=receipt['jobIds'][0];task_host.entered(jid)
    if change=='lock':assert submit(client,pid,'node.set_lock',{'nodeId':nid,'locked':True},[version(node(client,pid,nid))])['outcome']=='applied'
    else:
        preview=query(client,pid,'nodes.delete_preview',nodeIds=[nid])['impact']
        assert submit(client,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':preview['impactFingerprint']},preview['expectedVersions'])['outcome']=='applied'
    task_host.release(jid);detail=finished(client,pid,jid)
    assert detail['task']['job']['status']=='succeeded'
    assert detail['adoptions'][0]['outcome']=='retained' and reason in detail['adoptions'][0]['reasons']
    if change=='lock':assert node(client,pid,nid)['currentResultVersionId'] is None
    else:assert nid not in {n['id'] for n in client.snapshot(pid)['nodes']}
    assert len(detail['task']['job']['outputs'])==1 and client.submit(command)==receipt


def test_real_host_kill_holds_queue_public_resume_and_cancel_keep_original_jobs(task_host):
    pid,_sid,targets=seed(2);client=task_host.start();commands=[generation(client,pid,nid) for nid in targets]
    receipts=[client.submit(command) for command in commands];one,two=[r['jobIds'][0] for r in receipts]
    task_host.entered(one);task_host.kill();client=task_host.start()
    original=query(client,pid,'job.get',jobId=one);queued=query(client,pid,'job.get',jobId=two)
    assert original['task']['job']['status']=='interrupted' and queued['task']['job']['dispatch']['state']=='held'
    assert len(task_host.calls())==1
    for command,receipt in zip(commands,receipts):assert client.submit(command)==receipt
    cancel=control(client,pid,two,'cancel');assert client.submit(cancel)['outcome']=='applied'
    task_host.release(one);resume=control(client,pid,one,'resume');assert client.submit(resume)['outcome']=='applied'
    detail=finished(client,pid,one)
    assert detail['task']['job']['status']=='succeeded' and detail['task']['job']['checkpoint']['attempt']==2
    assert detail['inputSnapshot']==original['inputSnapshot'] and len(client.snapshot(pid)['jobs'])==2
    assert query(client,pid,'job.get',jobId=two)['task']['job']['status']=='cancelled'
    assert [c['jobId'] for c in task_host.calls()]==[one,one]


def test_unknown_submission_reconciles_and_polls_original_work_after_restart(task_host):
    pid,_sid,(nid,)=seed(prompt='remote');client=task_host.start();command=generation(client,pid,nid)
    jid=client.submit(command)['jobIds'][0]
    eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda v:v['task']['job']['submission']['state']=='unknown')
    task_host.kill();client=task_host.start();before=query(client,pid,'job.get',jobId=jid)
    assert not before['task']['actions']['resume']['available'] and len(task_host.calls())==1
    request=control(client,pid,jid,'reconcile');receipt=client.submit(request)
    eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda v:v['task']['job']['controlRequests'][-1]['state']=='completed')
    assert client.submit(request)==receipt
    task_host.release(jid);assert client.submit(control(client,pid,jid,'resume'))['outcome']=='applied'
    final=finished(client,pid,jid)
    assert final['task']['job']['status']=='succeeded' and final['inputSnapshot']==before['inputSnapshot']
    assert [c['mode'] for c in task_host.calls()]==[None,'poll_remote']
    assert (task_host.directory/'reconciles.jsonl').read_text().splitlines()==[jid]


def test_kill_after_real_file_publication_recovers_same_output_without_resubmission(task_host):
    pid,_sid,(nid,)=seed();client=task_host.start();(task_host.directory/'pause-publication').touch()
    command=generation(client,pid,nid);receipt=client.submit(command);jid=receipt['jobIds'][0]
    task_host.entered(jid);task_host.release(jid);marker=task_host.directory/('published-'+jid)
    eventually(lambda:marker.exists(),bool);asset_id=marker.read_text()
    assert (Path(os.environ['OPENDIRECTOR_PROJECTS_DIR'])/pid/'assets'/asset_id).read_text()=='frozen:original|original reference'
    assert not query(client,pid,'job.get',jobId=jid)['task']['job']['outputs']
    task_host.kill();(task_host.directory/'pause-publication').unlink();client=task_host.start()
    detail=finished(client,pid,jid);assert detail['task']['job']['status']=='succeeded'
    assert detail['task']['job']['outputs'][0]['asset']['assetId']==asset_id
    assert len(detail['adoptions'])==1 and client.submit(command)==receipt and len(task_host.calls())==1
    assert sum(r['jobId']==jid for r in client.snapshot(pid)['resultVersions'])==1
