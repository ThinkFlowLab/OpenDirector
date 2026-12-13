"""Isolated provider transport; use the production executor and publication path."""
import json
from pathlib import Path
import sys
from time import sleep

import httpx
from opendirector_local.bootstrap import create_runtime


def runtime(directory):
    r=create_runtime()
    def respond(request):
        payload=json.loads(request.content)
        with (directory/'requests.jsonl').open('a') as out:out.write(json.dumps(payload,ensure_ascii=False)+'\n')
        text=''.join(b.get('text','') for message in payload['messages'] for b in message['content'])
        if 'FAIL' in text:return httpx.Response(400,json={'error':{'message':'Isolated unsupported reference'}})
        if 'WAIT' in text:
            (directory/'waiting').touch()
            while not (directory/'release').exists():sleep(.05)
        events=[{'choices':[{'index':0,'delta':{'reasoning_content':'不应进入正式正文'}}]},
            {'choices':[{'index':0,'delta':{'content':'隔离生成：'+text}}]},
            {'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]}]
        return httpx.Response(200,headers={'content-type':'text/event-stream'},
            content=''.join('data: '+json.dumps(event,ensure_ascii=False)+'\n\n' for event in events)+'data: [DONE]\n\n')
    r.models.adapter.transport=httpx.MockTransport(respond)
    return r


if __name__=='__main__':
    from .controlled_network import local_connections_only
    local_connections_only()
    import opendirector_local.host as host
    host.run_host(runtime=runtime(Path(sys.argv[1])),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
