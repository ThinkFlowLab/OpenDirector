"""One production project links four generated kinds and preserves frozen evidence."""
import json
from uuid import uuid4

from .test_task_closure import TaskHost,cli,envelope,query,eventually,version,node
from .test_text_generation_transport import submission
from opendirector_backend.modules.models.image_generation import DEFAULTS as IMAGE,SCHEMA_KEY as IMAGE_SCHEMA
from opendirector_backend.modules.models.video_generation import DEFAULTS as VIDEO,SCHEMA_KEY as VIDEO_SCHEMA
from opendirector_backend.modules.models.audio_generation import DEFAULTS as AUDIO,SCHEMA_KEY as AUDIO_SCHEMA


MODELS={'text':('deepseek','deepseek-flash','openai.text.deepseek',None,{}),
    'image':('minimax','MiniMax-H3-Image-Highspeed','minimax.image',IMAGE_SCHEMA,IMAGE),
    'video':('minimax','MiniMax-H3-Highspeed','minimax.video',VIDEO_SCHEMA,{**VIDEO,'mode':'frames','ratio':'adaptive'}),
    'audio':('minimax','speech-2.8-turbo','minimax.audio',AUDIO_SCHEMA,AUDIO)}


def configure_all(client):
    result={}
    for kind,(provider,name,*_) in MODELS.items():
        result[kind]=client.model_action({'contractVersion':1,'action':'save','operationId':str(uuid4()),
            'expectedRevision':client.model_list()['revision'],'config':{'id':None,'kind':kind,'providerId':provider,
            'modelName':name,'keyAction':'replace','apiKey':'closure-'+kind+'-key'},'testToken':None})['catalog']['models'][-1]
    return result


def save(client,pid,nid,model,parts):
    base=query(client,pid,'generation.get',nodeId=nid)
    _,_,capability,schema,parameters=MODELS[model['kind']]
    receipt=client.submit(envelope(pid,'generation.save',{'nodeId':nid,'specId':base['spec']['id'] if base['spec'] else None,
        'promptParts':parts,'modelBinding':{'modelConfigId':model['id'],'modelId':model['modelName'],'capabilityKey':capability},
        'parameterSchemaKey':schema,'parameters':parameters},base['expectedVersions']))
    assert receipt['outcome']=='applied',receipt


def reference(client,pid,source,target):
    before=query(client,pid,'generation.get',nodeId=target)
    receipt=client.submit(envelope(pid,'reference.add',{'sourceNodeId':source,'targetNodeId':target,'role':'reference'},before['expectedVersions']))
    assert receipt['outcome']=='applied',receipt
    return next(row['id'] for row in client.snapshot(pid)['references'] if row['sourceNodeId']==source and
        row['targetSpecId']==query(client,pid,'generation.get',nodeId=target)['spec']['id'])


def finish(client,pid,jid):
    return eventually(lambda:query(client,pid,'job.get',jobId=jid),lambda d:d['task']['job']['status']=='succeeded')


def test_four_generated_kinds_share_references_formal_files_cli_history_and_restart(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.model_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];models=configure_all(client)
        assert client.model_list()['defaultModelIds']=={kind:model['id'] for kind,model in models.items()}
        nodes={};jobs={};receipts={};commands={}
        for index,kind in enumerate(MODELS):
            nid=client.submit(envelope(pid,'node.create',{'kind':kind,'position':{'x':250+index*350,'y':150}}))['location']['nodeId'];nodes[kind]=nid
            parts=[{'type':'text','text':'蓝色圆球缓慢移动。'}]
            if kind!='text':
                source=nodes['image' if kind=='video' else 'text'];rid=reference(client,pid,source,nid)
                parts=[{'type':'reference','referenceId':rid}] if kind=='audio' else [*parts,{'type':'reference','referenceId':rid}]
            save(client,pid,nid,models[kind],parts)
            command=submission(client,pid,nid);path=tmp_path/(kind+'-submit.json');path.write_text(json.dumps(command))
            receipt=cli('command','submit','--file',str(path));jid=receipt['jobIds'][0]
            detail=finish(client,pid,jid);assert detail['adoptions'][0]['outcome']=='adopted'
            assert cli('job','get',jid,'--project',pid)==detail
            assert client.submit(command)==receipt
            output=detail['task']['job']['outputs'][0]
            out=tmp_path/(kind+'.'+{'text':'txt','image':'png','video':'mp4','audio':'mp3'}[kind])
            cli('asset','download','--project',pid,'--asset',output['asset']['assetId'],'--output',str(out))
            assert out.stat().st_size>20
            history=query(client,pid,'node.result_detail',nodeId=nid,resultVersionId=output['resultVersionId'])
            assert history['snapshot']==detail['inputSnapshot']
            if kind!='text':assert detail['inputSnapshot']['resolvedInputs'][0]['sourceTrace']['nodeId']==source
            jobs[kind]=jid;receipts[kind]=receipt;commands[kind]=command
        records=[json.loads(line) for line in (host.directory/'requests.jsonl').read_text().splitlines()]
        assert [row['kind'] for row in records if row['kind'] in MODELS]==list(MODELS)
        assert any(row['kind']=='upload' for row in records)
        assert next(row for row in records if row['kind']=='audio')['text']=='隔离生成：蓝色圆球缓慢移动。'
        saved=client.snapshot(pid);assert len(saved['resultVersions'])==4 and len(saved['assets'])==4
        assert all('closure-'+kind+'-key' not in json.dumps(saved) for kind in MODELS)
        host.kill();host.log.close();host.log=(host.directory/'host.log').open('a');client=host.start()
        assert client.snapshot(pid)==saved
        for kind in MODELS:
            assert cli('job','get',jobs[kind],'--project',pid)['task']['job']['status']=='succeeded'
            assert client.submit(commands[kind])==receipts[kind]
        assert (host.directory/'requests.jsonl').read_text().splitlines()==[json.dumps(row,ensure_ascii=False) for row in records]
    finally:host.stop()


def test_frozen_upstream_and_new_target_prompt_keep_late_output_as_history(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.model_generation_host')
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];models=configure_all(client)
        source=client.submit(envelope(pid,'node.create',{'kind':'text','position':{'x':100,'y':150}}))['location']['nodeId']
        target=client.submit(envelope(pid,'node.create',{'kind':'image','position':{'x':650,'y':150}}))['location']['nodeId']
        def edit(text):
            current=node(client,pid,source)
            return client.submit(envelope(pid,'node.save_text',{'nodeId':source,'text':text,'format':'plain',
                'baseResultVersionId':current['currentResultVersionId'],'baseSelectionRevision':current['selectionRevision'],
                'importToken':None},[version(current)]))
        assert edit('original upstream')['outcome']=='applied'
        rid=reference(client,pid,source,target)
        parts=[{'type':'text','text':'WAIT old prompt '},{'type':'reference','referenceId':rid}]
        save(client,pid,target,models['image'],parts)
        command=submission(client,pid,target);receipt=client.submit(command);jid=receipt['jobIds'][0]
        eventually(lambda:(host.directory/'waiting-image').exists(),bool)
        frozen=query(client,pid,'job.get',jobId=jid)['inputSnapshot']
        assert edit('new upstream')['outcome']=='applied'
        save(client,pid,target,models['image'],[{'type':'text','text':'new prompt'},{'type':'reference','referenceId':rid}])
        (host.directory/'release-image').touch();detail=finish(client,pid,jid)
        assert detail['inputSnapshot']==frozen and detail['adoptions'][0]['outcome']=='retained'
        assert node(client,pid,target)['currentResultVersionId'] is None
        output=detail['task']['job']['outputs'][0]
        assert query(client,pid,'node.result_detail',nodeId=target,resultVersionId=output['resultVersionId'])['snapshot']==frozen
        assert client.submit(command)==receipt
        records=[json.loads(line) for line in (host.directory/'requests.jsonl').read_text().splitlines()]
        images=[r for r in records if r['kind']=='image'];assert len(images)==1
        assert 'original upstream' in images[0]['text'] and 'new upstream' not in images[0]['text']
    finally:(host.directory/'release-image').touch();host.stop()


def test_queued_media_cancel_never_calls_provider_and_running_cancel_is_not_claimed(tmp_path):
    host=TaskHost(tmp_path/'host',module='tests.model_generation_host')
    (host.directory/'single-worker').touch()
    try:
        client=host.start();pid=client.enter_workspace()['workspace']['projectId'];models=configure_all(client)
        targets={kind:client.submit(envelope(pid,'node.create',{'kind':kind,'position':{'x':300,'y':150}}))['location']['nodeId'] for kind in ['image','audio']}
        save(client,pid,targets['image'],models['image'],[{'type':'text','text':'WAIT one running request'}])
        first=client.submit(submission(client,pid,targets['image']))['jobIds'][0]
        eventually(lambda:(host.directory/'waiting-image').exists(),bool)
        assert not query(client,pid,'job.get',jobId=first)['task']['actions']['cancel']['available']
        save(client,pid,targets['audio'],models['audio'],[{'type':'text','text':'这段语音不应请求服务。'}])
        second=client.submit(submission(client,pid,targets['audio']))['jobIds'][0]
        queued=query(client,pid,'job.get',jobId=second)['task']
        assert queued['job']['status']=='queued' and queued['actions']['cancel']['available']
        cancel=envelope(pid,'job.cancel',{'jobId':second},[version(queued['job'],'job')])
        receipt=client.submit(cancel);assert receipt['outcome']=='applied' and client.submit(cancel)==receipt
        assert cli('job','get',second,'--project',pid)['task']['job']['status']=='cancelled'
        (host.directory/'release-image').touch();finish(client,pid,first)
        assert len(client.snapshot(pid)['assets'])==1
        records=[json.loads(line) for line in (host.directory/'requests.jsonl').read_text().splitlines()]
        assert [row['kind'] for row in records if row['kind'] in MODELS]==['image']
    finally:(host.directory/'release-image').touch();host.stop()
