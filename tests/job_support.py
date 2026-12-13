"""Offline, isolated task evidence for actual CLI/browser tests; never a product API."""
from uuid import uuid4
from time import monotonic,sleep

from opendirector_local.bootstrap import create_runtime
from opendirector_backend.kernel.commands import CommandDispatcher
from opendirector_backend.modules.jobs.acceptance import GenerationAcceptance,GenerationAdmission,GenerationAdmissions
from opendirector_backend.modules.jobs.executors import Executor,Executors,ExecutionFailure

CONFIG='ab2d535e-a326-463a-8749-af22b6f7f89c'
MODEL={'adapterKey':'isolated-test','adapterVersion':'1.0','modelId':'isolated-text',
       'capabilityKey':'test.text','publicEndpoint':'https://invalid.example/v1'}


def seed_tasks(media_outputs=None):
    media_outputs=media_outputs or {}
    runtime=create_runtime(generation_adapters=());manager=runtime.jobs
    def execute(context):
        prompt=context.snapshot['configuration']['spec']['promptParts'][0]['text']
        if prompt=='fail':raise ExecutionFailure('CONTROLLED_FAILURE','隔离执行器失败，已有内容保持不变。')
        kind=context.snapshot['targetNode']['kind']
        context.report('generating',.5)
        context.output(0,kind,media_outputs[kind] if kind in media_outputs else '隔离执行器保存的真实正文。'.encode())
    manager.executors=Executors(runtime.nodes.catalog,[Executor('isolated-test.text','1.0',('generation',),
        {'cancel':True,'reconcile':False,'resumeModes':['restart_local']},execute,execute)])
    profiles=GenerationAdmissions(runtime.nodes.catalog,[GenerationAdmission(kind,CONFIG,MODEL,'isolated-test.text',None,None)
        for kind in ['text',*media_outputs]])
    service=GenerationAcceptance(runtime.projects,runtime.assets,runtime.nodes,profiles,accepting=lambda:manager.accepting,
        notify=manager.notify,validate_profile=manager.validate_admission)
    manager.output_consumer.resolve_model=profiles.resolve
    dispatcher=CommandDispatcher(runtime.projects,[*runtime.commands.definitions.values(),*service.definitions()])
    dispatcher.lifecycle=runtime.recycle
    pid=runtime.projects.create('任务验收画布')['id'];rows={}
    def command(name,payload,versions=()):
        return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':name,'payload':payload,'expectedVersions':list(versions)}
    def submit(title,prompt,kind='text'):
        node_id=dispatcher.submit(command('node.create',{'kind':kind,'title':title,'position':{'x':150+len(rows)*330,'y':150}}))['location']['nodeId']
        state=runtime.projects.read(pid);node=next(n for n in state['nodes'] if n['id']==node_id)
        receipt=dispatcher.submit(command('generation.save',{'nodeId':node_id,'specId':None,'promptParts':[{'type':'text','text':prompt}],
            'modelBinding':None,'parameterSchemaKey':None,'parameters':{}},[{'objectType':'node','id':node_id,'revision':node['revision']}]))
        assert receipt['outcome']=='applied'
        state=runtime.projects.read(pid);spec=next(s for s in state['generationSpecs'] if s['ownerNodeId']==node_id)
        with runtime.projects.open(pid).transaction() as tx:
            tx.update('generationSpecs',{**spec,'revision':spec['revision']+1,
                'modelBinding':{'modelConfigId':CONFIG,'modelId':MODEL['modelId'],'capabilityKey':MODEL['capabilityKey']}},spec['revision'])
        state=runtime.projects.read(pid);node=next(n for n in state['nodes'] if n['id']==node_id);spec=next(s for s in state['generationSpecs'] if s['ownerNodeId']==node_id)
        request=command('creation.submit',{'nodeId':node_id,'source':'generation','specId':spec['id']},
            [{'objectType':'node','id':node_id,'revision':node['revision']},{'objectType':'generation_spec','id':spec['id'],'revision':spec['revision']}])
        accepted=dispatcher.submit(request);assert accepted['outcome']=='accepted',accepted
        rows[title]={'jobId':accepted['jobIds'][0],'nodeId':node_id,'request':request,'receipt':accepted}
        return rows[title]['jobId']
    def finished(jid):
        deadline=monotonic()+10
        while monotonic()<deadline:
            job=next(j for j in runtime.projects.read(pid)['jobs'] if j['id']==jid)
            if job['status'] in {'succeeded','failed'}:return
            sleep(.02)
        raise AssertionError('controlled task did not finish')
    try:
        manager.start();finished(submit('已完成任务','success'));finished(submit('失败任务','fail'))
        for kind in media_outputs:
            finished(submit({'image':'图片任务','video':'视频任务','audio':'音频任务'}[kind],kind,kind))
        with manager._lock:
            submit('待处理任务一','queued');submit('待处理任务二','queued');manager.begin_stop()
        manager.stop();runtime.projects.close_all()
        return pid,rows
    finally:
        manager.stop();runtime.archives.close();runtime.processes.shutdown();runtime.projects.close_all()
