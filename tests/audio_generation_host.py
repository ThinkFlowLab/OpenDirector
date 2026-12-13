"""Controlled speech service for real Host/CLI/browser acceptance."""
import json
from pathlib import Path
import subprocess
import sys
from time import sleep

import httpx
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.audio_voices import VOICES
from .image_generation_host import ERROR


def audio():
    return subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','sine=frequency=440:duration=0.5',
        '-ar','32000','-ac','1','-b:a','128k','-f','mp3','pipe:1'],capture_output=True,check=True,timeout=15).stdout


def runtime(directory):
    r=create_runtime();body=audio()
    def respond(request):
        if request.url.path.endswith('/get_voice'):
            assert json.loads(request.content)=={'voice_type':'system'}
            if (directory/'voice-fail').exists():return httpx.Response(401,json={'base_resp':{'status_code':1004,'status_msg':'官方音色查询鉴权失败'}})
            with (directory/'voice-queries.jsonl').open('a') as out:out.write('{}\n')
            return httpx.Response(200,json={'base_resp':{'status_code':0},'system_voice':[
                *[{'voice_id':i,'voice_name':n} for i,n in VOICES],{'voice_id':'outside-six','voice_name':'不开放的音色'}]})
        if request.method=='POST':
            payload=json.loads(request.content)
            assert request.url.path=='/v1/t2a_v2' and request.headers['authorization']=='Bearer isolated-audio-key'
            with (directory/'requests.jsonl').open('a') as out:out.write(json.dumps(payload,ensure_ascii=False)+'\n')
            if 'FAIL' in payload['text']:return httpx.Response(400,json={'base_resp':{'status_code':1000,'status_msg':ERROR}})
            if 'WAIT' in payload['text']:
                (directory/'waiting').touch()
                while not (directory/'release').exists():sleep(.05)
            return httpx.Response(200,json={'base_resp':{'status_code':0},'data':{'status':2,'audio':'https://audio.example/generated.mp3?signature=private-audio-signature'},'trace_id':'isolated-trace'})
        assert 'authorization' not in request.headers
        if (directory/'download-fail').exists():return httpx.Response(503,json={'error':{'message':'音频下载暂不可用'}})
        return httpx.Response(200,content=body)
    r.models.adapter.transport=httpx.MockTransport(respond);return r


if __name__=='__main__':
    from .controlled_network import local_connections_only
    local_connections_only()
    import opendirector_local.host as host
    host.run_host(runtime=runtime(Path(sys.argv[1])),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
