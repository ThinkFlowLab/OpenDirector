"""Public commands/queries, actual CLI download and no-retry host restart."""
import json
from uuid import uuid4

from .test_task_closure import TaskHost,cli,envelope,query,eventually


def configure(client,provider='deepseek',name='deepseek-flash'):
    return client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
        'expectedRevision':client.model_list()['revision'],
        'config':{'kind':'text','id':None,'providerId':provider,
            'modelName':name,'keyAction':'replace','apiKey':'isolated-generation-secret'},'testToken':None})['catalog']['models'][-1]


def target(client,pid,model,prompt):
    nid=client.submit(envelope(pid,'node.create',{'kind':'text','position':{'x':450,'y':80}}))['location']['nodeId']
    config=query(client,pid,'generation.get',nodeId=nid)
    saved=client.submit(envelope(pid,'generation.save',{'nodeId':nid,'specId':None,'promptParts':[{'type':'text','text':prompt}],
        'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'openai.text.'+model['providerId']},
        'parameterSchemaKey':None,'parameters':{}},config['expectedVersions']))
    assert saved['outcome']=='applied'
    return nid


def submission(client,pid,nid):
    value=query(client,pid,'generation.get',nodeId=nid)
    return envelope(pid,'creation.submit',{'nodeId':nid,'specId':value['spec']['id'],'source':'generation'},value['expectedVersions'])


def test_production_executor_cli_output_reopen_and_unknown_request_not_retried(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.text_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];model=configure(client)
        nid=target(client,pid,model,'CLI 输入')
        path=tmp_path/'submit.json';command=submission(client,pid,nid);path.write_text(json.dumps(command))
        receipt=cli('command','submit','--file',str(path));jid=receipt['jobIds'][0]
        final=eventually(lambda:cli('job','get',jid,'--project',pid),lambda v:v['task']['job']['status']=='succeeded')
        assert final['adoptions'][0]['outcome']=='adopted'
        output=tmp_path/'output.txt';aid=final['task']['job']['outputs'][0]['asset']['assetId']
        cli('asset','download','--project',pid,'--asset',aid,'--output',str(output));assert output.read_text()=='隔离生成：CLI 输入'
        assert cli('command','submit','--file',str(path))==receipt
        waiting=target(client,pid,model,'WAIT 中断不重发');accepted=client.submit(submission(client,pid,waiting));wid=accepted['jobIds'][0]
        eventually(lambda:(host.directory/'waiting').exists(),bool)
        host.kill();host.log.close()
        # Restart with the same production executor, not a replacement test task profile.
        host.log=(host.directory/'host.log').open('a');client=host.start()
        unknown=query(client,pid,'job.get',jobId=wid)['task']
        assert unknown['job']['status']=='interrupted' and unknown['job']['submission']['state']=='unknown'
        assert not unknown['actions']['resume']['available']
        assert len((host.directory/'requests.jsonl').read_text().splitlines())==2
        assert query(client,pid,'job.get',jobId=jid)['task']['job']['status']=='succeeded'
        assert cli('command','submit','--file',str(path))==receipt
        assert 'isolated-generation-secret' not in json.dumps(client.snapshot(pid))
    finally:
        (host.directory/'release').touch();host.stop()
