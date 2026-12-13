"""Fault injection for local editing acceptance; no model requests."""
from dataclasses import replace
from pathlib import Path
from time import sleep
import sys
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.jobs.executors import ExecutionFailure


def runtime(directory):
    r=create_runtime();profile=r.jobs.executors._profiles['local.media']
    def execute(context):
        if (directory/'fail-once').exists():
            (directory/'fail-once').unlink();raise ExecutionFailure('TEST_EDIT_FAILURE','可重试的本地处理失败')
        profile.execute(context)
    r.jobs.executors._profiles['local.media']=replace(profile,execute=execute,resume=execute)
    original=r.jobs.output
    def output(context,index,kind,source,**options):
        value=original(context,index,kind,source,**options)
        if (directory/'pause-handoff').exists():
            (directory/'handoff-ready').touch()
            while (directory/'pause-handoff').exists():context.wait(.02)
        return value
    r.jobs.output=output
    return r


if __name__=='__main__':
    import opendirector_local.host as host
    host.run_host(runtime=runtime(Path(sys.argv[1])),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
