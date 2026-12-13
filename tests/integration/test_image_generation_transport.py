"""Production Host/CLI image generation, formal files and no-regeneration recovery."""
import json
from uuid import uuid4

from .test_task_closure import TaskHost,cli,envelope,query,eventually,version
from .test_text_generation_transport import submission
from opendirector_backend.modules.models.image_generation import DEFAULTS,SCHEMA_KEY


def configure(client,name='MiniMax-H3-Image'):
    return client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
        'expectedRevision':client.model_list()['revision'],'config':{'id':None,'kind':'image','providerId':'minimax',
        'modelName':name,'keyAction':'replace','apiKey':'isolated-image-key'},'testToken':None})['catalog']['models'][-1]


def target(client,pid,model,prompt='生成一个简单图标',**params):
    nid=client.submit(envelope(pid,'node.create',{'kind':'image','position':{'x':450,'y':80}}))['location']['nodeId']
    save(client,pid,nid,model,prompt,**params);return nid


def save(client,pid,nid,model,prompt,**params):
    base=query(client,pid,'generation.get',nodeId=nid)
    receipt=client.submit(envelope(pid,'generation.save',{'nodeId':nid,'specId':base['spec']['id'] if base['spec'] else None,
        'promptParts':[{'type':'text','text':prompt}],'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'minimax.image'},
        'parameterSchemaKey':SCHEMA_KEY,'parameters':{**DEFAULTS,**params}},base['expectedVersions']))
    assert receipt['outcome']=='applied',receipt


def test_cli_image_generation_edit_history_download_and_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];model=configure(client)
        nid=target(client,pid,model);command=submission(client,pid,nid);path=tmp_path/'submit.json';path.write_text(json.dumps(command))
        receipt=cli('command','submit','--file',str(path));jid=receipt['jobIds'][0]
        final=eventually(lambda:cli('job','get',jid,'--project',pid),lambda v:v['task']['job']['status']=='succeeded')
        assert final['adoptions'][0]['outcome']=='adopted'
        aid=final['task']['job']['outputs'][0]['asset']['assetId'];out=tmp_path/'generated.png'
        cli('asset','download','--project',pid,'--asset',aid,'--output',str(out));assert out.read_bytes().startswith(b'\x89PNG')
        rid=final['task']['job']['outputs'][0]['resultVersionId']
        assert query(client,pid,'node.result_detail',nodeId=nid,resultVersionId=rid)['snapshot']['configuration']['spec']['parameters']['area']=='1K'
        assert cli('command','submit','--file',str(path))==receipt
        base=query(client,pid,'generation.get',nodeId=nid)
        assert client.submit(envelope(pid,'reference.add',{'sourceNodeId':nid,'targetNodeId':nid,'role':'reference'},base['expectedVersions']))['outcome']=='applied'
        save(client,pid,nid,model,'基于参考更换背景颜色',mode='image_edit',area='2K',aspect_ratio='16:9')
        jid2=client.submit(submission(client,pid,nid))['jobIds'][0]
        eventually(lambda:query(client,pid,'job.get',jobId=jid2),lambda v:v['task']['job']['status']=='succeeded')
        assert len(client.snapshot(pid)['resultVersions'])==2
        host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start()
        assert query(client,pid,'job.get',jobId=jid)['task']['job']['status']=='succeeded'
        assert len((host.directory/'requests.jsonl').read_text().splitlines())==2
        assert 'isolated-image-key' not in json.dumps(client.snapshot(pid))
    finally:(host.directory/'release').touch();host.stop()


def test_host_download_resume_and_unknown_submission_never_repeat_generation(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.image_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];model=configure(client)
        (host.directory/'download-fail').touch();nid=target(client,pid,model)
        jid=client.submit(submission(client,pid,nid))['jobIds'][0]
        eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda v:v['task']['job']['status']=='interrupted')
        host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start()
        (host.directory/'download-fail').unlink();read=query(client,pid,'job.get',jobId=jid)['task']
        assert read['actions']['resume']['available']
        assert client.submit(envelope(pid,'job.resume',{'jobId':jid},[version(read['job'],'job')]))['outcome']=='applied'
        eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda v:v['task']['job']['status']=='succeeded')
        waiting=target(client,pid,model,'WAIT 不允许重发');wid=client.submit(submission(client,pid,waiting))['jobIds'][0]
        eventually(lambda:(host.directory/'waiting').exists(),bool);host.kill();host.log.close()
        host.log=(host.directory/'host.log').open('a');client=host.start()
        read=query(client,pid,'job.get',jobId=wid)['task'];assert read['job']['submission']['state']=='unknown'
        assert not read['actions']['resume']['available'] and len((host.directory/'requests.jsonl').read_text().splitlines())==2
    finally:(host.directory/'release').touch();host.stop()
