"""Production image executor against a controlled provider, never real credentials."""
import json
from pathlib import Path
import sys
import struct
import zlib
from time import sleep

import httpx
from opendirector_local.bootstrap import create_runtime

ERROR='服务商完整错误第一行 <parameter>\n'+('保留完整原因，不允许截断。'*40)+'\n服务商完整错误最后一行'


def png(width=128,height=128):
    def chunk(kind,data):
        value=kind+data;return struct.pack('!I',len(data))+value+struct.pack('!I',zlib.crc32(value))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x50\x90\x60'*width)*height))+chunk(b'IEND',b'')


def runtime(directory):
    r=create_runtime()
    def respond(request):
        if request.method=='POST':
            payload=json.loads(request.content)
            with (directory/'requests.jsonl').open('a') as out:
                out.write(json.dumps({k:v for k,v in payload.items() if k!='images'},ensure_ascii=False)+'\n')
            if 'FAIL' in payload['prompt']:return httpx.Response(400,json={'error':{'message':ERROR}})
            if 'WAIT' in payload['prompt']:
                (directory/'waiting').touch()
                while not (directory/'release').exists():sleep(.05)
            return httpx.Response(200,json={'data':[{'url':'https://images.example/output.png?signature=private-test-signature'}]})
        assert 'authorization' not in request.headers
        if (directory/'download-fail').exists():return httpx.Response(503,json={'error':{'message':'下载临时失败'}})
        return httpx.Response(200,content=png(128,128))
    r.models.adapter.transport=httpx.MockTransport(respond)
    return r


if __name__=='__main__':
    from .controlled_network import local_connections_only
    local_connections_only()
    import opendirector_local.host as host
    host.run_host(runtime=runtime(Path(sys.argv[1])),web_directory=Path(__file__).resolve().parents[1]/'apps/web/dist')
