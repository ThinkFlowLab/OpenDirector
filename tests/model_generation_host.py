"""All four production adapters against one controlled provider for M4 closure."""
import json
from pathlib import Path
import subprocess
import sys
from time import sleep

import httpx
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.jobs.resources import SchedulingPolicy
from opendirector_backend.modules.models.audio_voices import VOICES
from opendirector_backend.modules.models.video_generation import VideoExecution
from .audio_generation_host import audio
from .image_generation_host import png, ERROR


def runtime(directory):
    movie=directory/'video.mp4'
    subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','color=c=blue:s=256x256:r=24',
        '-t','2','-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(movie)],check=True)
    media={'image':png(256,256),'video':movie.read_bytes(),'audio':audio()}
    r=create_runtime(scheduling_policy=SchedulingPolicy(workers=1 if (directory/'single-worker').exists() else 4));VideoExecution.poll_interval=.02

    def log(value):
        with (directory/'requests.jsonl').open('a') as out:out.write(json.dumps(value,ensure_ascii=False)+'\n')

    def respond(request):
        path=request.url.path
        if request.url.host=='closure.example':
            assert 'authorization' not in request.headers
            kind=path.strip('/').split('.')[0]
            if (directory/('download-fail-'+kind)).exists():return httpx.Response(503,text='temporary download failure')
            return httpx.Response(200,content=media[kind])
        if path.endswith('/get_voice'):
            return httpx.Response(200,json={'base_resp':{'status_code':0},'system_voice':[
                {'voice_id':identity,'voice_name':name} for identity,name in VOICES]})
        if path.endswith('/files/upload'):
            assert request.headers['authorization']=='Bearer closure-video-key'
            log({'kind':'upload','bytes':len(request.content)})
            return httpx.Response(200,json={'file':{'file_id':'closure-upload'}})
        if request.method=='GET':
            log({'kind':'poll','path':path})
            task_id=path.rsplit('/',1)[-1]
            if (directory/'hold-video-poll').exists():return httpx.Response(200,json={'task':{'id':task_id,'status':'running'}})
            return httpx.Response(200,json={'task':{'id':task_id,'status':'succeeded',
                'content':{'url':'https://closure.example/video.mp4'}}})
        payload=json.loads(request.content)
        kind='text' if path.endswith('/chat/completions') else 'audio' if path.endswith('/t2a_v2') else 'video' if path=='/v2/video_generation' else 'image'
        assert request.headers['authorization']=='Bearer closure-'+kind+'-key'
        text=''.join(block.get('text','') for message in payload['messages'] for block in message['content']) if kind=='text' else payload.get('text',payload.get('prompt',''))
        log({'kind':kind,'path':path,'text':text,'parameters':{k:v for k,v in payload.items() if k not in {'messages','images','text','prompt'}}})
        if 'FAIL' in text:return httpx.Response(400,json={'error':{'message':ERROR}})
        if 'WAIT' in text:
            (directory/('waiting-'+kind)).touch()
            while not (directory/('release-'+kind)).exists():sleep(.04)
        if kind=='text':
            frames=[{'choices':[{'index':0,'delta':{'content':'隔离生成：'+text}}]},
                {'choices':[{'index':0,'delta':{},'finish_reason':'stop'}]}]
            return httpx.Response(200,headers={'content-type':'text/event-stream'},content=''.join(
                'data: '+json.dumps(frame,ensure_ascii=False)+'\n\n' for frame in frames)+'data: [DONE]\n\n')
        if kind=='image':return httpx.Response(200,json={'data':[{'url':'https://closure.example/image.png'}]})
        if kind=='audio':return httpx.Response(200,json={'base_resp':{'status_code':0},'data':{
            'status':2,'audio':'https://closure.example/audio.mp3'},'trace_id':'closure-trace'})
        count=sum(json.loads(line)['kind']=='video' for line in (directory/'requests.jsonl').read_text().splitlines())
        return httpx.Response(200,json={'task_id':'closure-video-'+str(count)})

    r.models.adapter.transport=httpx.MockTransport(respond)
    return r


if __name__=='__main__':
    from .controlled_network import local_connections_only
    local_connections_only()
    import opendirector_local.host as host
    host.run_host(runtime=runtime(Path(sys.argv[1])),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
