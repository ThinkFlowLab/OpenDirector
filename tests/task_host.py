"""Test-only host composition for M3 closure; never imported by the application."""
from dataclasses import replace
import errno
from contextlib import closing
import json
from pathlib import Path
import sys
from time import sleep

from opendirector_backend.capabilities import CapabilityCatalog
from opendirector_backend.modules.jobs.acceptance import GenerationAdmission,GenerationAdmissions
from opendirector_backend.modules.jobs.executors import Executor,Executors
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.jobs.resources import SchedulingPolicy
from .job_support import CONFIG,MODEL


def controlled_runtime(directory):
    # This recovery harness explicitly needs one running and one queued Job.
    runtime=create_runtime(scheduling_policy=SchedulingPolicy(workers=1));directory=Path(directory);directory.mkdir(parents=True,exist_ok=True)

    def execute(context):
        snapshot=context.snapshot
        with (directory/'calls.jsonl').open('a') as log:
            log.write(json.dumps({'jobId':context.job_id,'mode':context.mode,'executionId':context.execution_id})+'\n')
        prompt=''.join(p['text'] for p in snapshot['configuration']['spec']['promptParts'] if p['type']=='text')
        if prompt=='remote' and context.mode is None:
            context.submission('submitting')
            (directory/('submitted-'+context.job_id)).write_text('one external submission')
            raise OSError('test-only lost external response')
        content=[]
        for row in snapshot['resolvedInputs']:
            with closing(runtime.assets.open_content(context.project_id,row['asset']['assetId'])) as source:
                content.append(source.handle.read().decode('utf-8'))
        (directory/('entered-'+context.job_id)).write_text(json.dumps({'snapshot':snapshot,'inputs':content}))
        context.report('working',None)
        while not (directory/('release-'+context.job_id)).exists():context.wait(.02)
        context.check_stop()
        context.output(0,'text',('frozen:'+prompt+'|'+('|'.join(content))).encode('utf-8'))

    def reconcile(_snapshot,value):
        with (directory/'reconciles.jsonl').open('a') as log:log.write(value['id']+'\n')
        return {'submission':{'state':'accepted','remoteTaskId':'original-'+value['id']}}

    runtime.jobs.executors=Executors(runtime.nodes.catalog,[Executor('isolated-test.text','1.0',('generation',),
        {'cancel':True,'reconcile':True,'resumeModes':['restart_local','poll_remote']},execute,execute,reconcile)])
    profiles=GenerationAdmissions(runtime.nodes.catalog,[GenerationAdmission('text',CONFIG,MODEL,'isolated-test.text',None,None)])
    runtime.admissions.admissions=profiles
    # Synthetic profiles have no production model settings or library bindings.
    runtime.admissions.freeze_basis=None
    runtime.jobs.output_consumer.freeze_basis=None
    for definition in runtime.admissions.definitions():runtime.commands.definitions[definition.name]=definition
    runtime.jobs.output_consumer.resolve_model=profiles.resolve
    original=runtime.jobs.output_consumer._commit

    def commit(context,plan):
        (directory/('published-'+context.job_id)).write_text(plan['entries'][0]['asset']['id'])
        while (directory/'pause-publication').exists():sleep(.02)
        if (directory/'registration-fail').exists():raise OSError(errno.ENOSPC,'No space left on device')
        return original(context,plan)

    runtime.jobs.output_consumer._commit=commit
    return replace(runtime,capabilities=CapabilityCatalog(runtime.nodes,runtime.commands.available_commands()))


if __name__=='__main__':
    import opendirector_local.host as host
    host.run_host(runtime=controlled_runtime(sys.argv[1]),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
