"""Isolated local-only host with a controllable timeline execution barrier."""
from dataclasses import replace
from pathlib import Path
import sys
from opendirector_local.bootstrap import create_runtime


def runtime(directory):
    r=create_runtime();profile=r.jobs.executors._profiles['local.timeline']
    def execute(context):
        (directory/'render-entered').touch()
        while (directory/'hold-render').exists():context.wait(.02)
        profile.execute(context)
    r.jobs.executors._profiles['local.timeline']=replace(profile,execute=execute)
    return r


if __name__=='__main__':
    from .controlled_network import local_connections_only
    local_connections_only()
    from opendirector_local.host import run_host
    run_host(runtime=runtime(Path(sys.argv[1])),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
