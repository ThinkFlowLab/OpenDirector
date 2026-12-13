"""M4-01 test composition; no production registration or external model request."""
from pathlib import Path
import sys

from opendirector_backend.modules.models.generation import GenerationAdapter
from opendirector_local.bootstrap import create_runtime


def runtime(directory):
    def execute(context,connection):
        assert connection['apiKey']=='isolated-host-secret'
        with (directory/'calls').open('a') as out:out.write(context.job_id+'\n')
        text=''.join(p['text'] for p in context.snapshot['configuration']['spec']['promptParts'] if p['type']=='text')
        context.output(0,'text',('isolated:'+text).encode())
    adapter=GenerationAdapter('isolated.text','text','deepseek','isolated-host','1.0','isolated.text.executor',
        lambda c:c['modelName']=='isolated-model',input_kinds=('text',),execute=execute,resume=execute,
        controls={'cancel':True,'reconcile':False,'resumeModes':['restart_local']})
    return create_runtime(generation_adapters=(adapter,))


if __name__=='__main__':
    from .controlled_network import local_connections_only
    local_connections_only()
    import opendirector_local.host as host
    host.run_host(runtime=runtime(Path(sys.argv[1])))
