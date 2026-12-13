"""Real V2 adapter with isolated provider and actual MP4 output for browser/CLI checks."""
import json
from pathlib import Path
import subprocess
import sys
import httpx
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.modules.models.video_generation import VideoExecution


def runtime(directory):
    output=directory/'output.mp4'
    subprocess.run(['ffmpeg','-y','-v','error','-f','lavfi','-i','color=c=blue:s=256x256:r=24','-t','2','-c:v','libx264','-pix_fmt','yuv420p','-movflags','+faststart',str(output)],check=True)
    media=output.read_bytes();r=create_runtime();VideoExecution.poll_interval=.02
    def respond(request):
        with (directory/'requests.jsonl').open('a') as log:log.write(json.dumps({'method':request.method,'path':request.url.path,'body':json.loads(request.content) if request.url.path=='/v2/video_generation' else None})+'\n')
        if request.url.host=='videos.example':
            assert 'authorization' not in request.headers;return httpx.Response(200,content=media)
        if request.url.path.endswith('/files/upload'):return httpx.Response(200,json={'file':{'file_id':'browser-upload'}})
        if request.method=='POST':return httpx.Response(200,json={'task_id':'browser-video-task'})
        if (directory/'hold-poll').exists():return httpx.Response(200,json={'task':{'id':'browser-video-task','status':'running'}})
        return httpx.Response(200,json={'task':{'id':'browser-video-task','status':'succeeded','content':{'url':'https://videos.example/output.mp4'}}})
    r.models.adapter.transport=httpx.MockTransport(respond);return r


if __name__=='__main__':
    from .controlled_network import local_connections_only
    local_connections_only()
    import opendirector_local.host as host
    host.run_host(runtime=runtime(Path(sys.argv[1])),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
