"""Audio public HTTP/CLI, frozen configuration and restart/download recovery."""
import json
from uuid import uuid4
from .test_task_closure import TaskHost,cli,envelope,query,eventually,version
from .test_text_generation_transport import submission
from opendirector_backend.modules.models.audio_generation import DEFAULTS,SCHEMA_KEY
from opendirector_backend.modules.models.audio_voices import VOICES,DEFAULT_VOICE


def configure(client,name='speech-2.8-hd'):
    return client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),'expectedRevision':client.model_list()['revision'],
        'config':{'id':None,'kind':'audio','providerId':'minimax','modelName':name,'keyAction':'replace','apiKey':'isolated-audio-key'},'testToken':None})['catalog']['models'][-1]


def save(client,pid,nid,model,text='欢迎来到缪思秀。',voice=DEFAULT_VOICE):
    base=query(client,pid,'generation.get',nodeId=nid)
    result=client.submit(envelope(pid,'generation.save',{'nodeId':nid,'specId':base['spec']['id'] if base['spec'] else None,
        'promptParts':[{'type':'text','text':text}],'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':'minimax.audio'},
        'parameterSchemaKey':SCHEMA_KEY,'parameters':{**DEFAULTS,'voice_id':voice}},base['expectedVersions']))
    assert result['outcome']=='applied',result


def target(client,pid,model,text='欢迎来到缪思秀。'):
    nid=client.submit(envelope(pid,'node.create',{'kind':'audio','position':{'x':450,'y':80}}))['location']['nodeId']
    save(client,pid,nid,model,text);return nid


def test_cli_audio_voice_query_generation_download_history_and_reopen(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.audio_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];model=configure(client)
        path=tmp_path/'voices.json';path.write_text(json.dumps({'contractVersion':1,'action':'voices','id':model['id']}))
        voices=cli('model','action','--file',str(path));assert [v['id'] for v in voices['voices']]==[v[0] for v in VOICES]
        assert voices['defaultVoiceId']==DEFAULT_VOICE and not (host.directory/'requests.jsonl').exists()
        nid=target(client,pid,model);command=submission(client,pid,nid);path=tmp_path/'submit.json';path.write_text(json.dumps(command))
        receipt=cli('command','submit','--file',str(path));jid=receipt['jobIds'][0]
        detail=eventually(lambda:cli('job','get',jid,'--project',pid),lambda d:d['task']['job']['status']=='succeeded')
        assert detail['adoptions'][0]['outcome']=='adopted'
        output=detail['task']['job']['outputs'][0];out=tmp_path/'speech.mp3'
        cli('asset','download','--project',pid,'--asset',output['asset']['assetId'],'--output',str(out));assert out.stat().st_size>1000
        history=query(client,pid,'node.result_detail',nodeId=nid,resultVersionId=output['resultVersionId'])
        assert history['snapshot']['configuration']['spec']['parameters']['voice_id']==DEFAULT_VOICE
        assert cli('command','submit','--file',str(path))==receipt
        host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start()
        assert query(client,pid,'job.get',jobId=jid)['task']['job']['status']=='succeeded'
        records=(host.directory/'requests.jsonl').read_text().splitlines();assert len(records)==1
        assert 'isolated-audio-key' not in json.dumps(client.snapshot(pid)) and 'private-audio-signature' not in json.dumps(detail)
    finally:(host.directory/'release').touch();host.stop()


def test_audio_host_download_resume_and_unknown_submission_never_repeat(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.audio_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];model=configure(client,'speech-2.8-turbo')
        (host.directory/'download-fail').touch();nid=target(client,pid,model);jid=client.submit(submission(client,pid,nid))['jobIds'][0]
        eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda d:d['task']['job']['status']=='interrupted')
        host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start();(host.directory/'download-fail').unlink()
        task=query(client,pid,'job.get',jobId=jid)['task'];assert task['actions']['resume']['available']
        assert client.submit(envelope(pid,'job.resume',{'jobId':jid},[version(task['job'],'job')]))['outcome']=='applied'
        eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda d:d['task']['job']['status']=='succeeded')
        waiting=target(client,pid,model,'WAIT 未知提交不能重发');wid=client.submit(submission(client,pid,waiting))['jobIds'][0]
        eventually(lambda:(host.directory/'waiting').exists(),bool);host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start()
        detail=query(client,pid,'job.get',jobId=wid)['task']
        assert detail['job']['submission']['state']=='unknown' and not detail['actions']['resume']['available']
        assert len((host.directory/'requests.jsonl').read_text().splitlines())==2
    finally:(host.directory/'release').touch();host.stop()
