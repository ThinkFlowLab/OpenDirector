"""Test-only HTTP routing: production profiles retain their official addresses."""
import argparse
import os
import json
from pathlib import Path

import httpx
from opendirector_local.bootstrap import create_runtime


class LocalProviderTransport(httpx.AsyncBaseTransport):
    def __init__(self,endpoint):
        self.endpoint=httpx.URL(endpoint)
        self.transport=httpx.AsyncHTTPTransport()

    async def handle_async_request(self,request):
        assert request.url.host in {'api.deepseek.com','api.minimax.cn'}
        path=request.url.path.removeprefix('/v1')
        forwarded=httpx.Request(request.method,self.endpoint.copy_with(path='/v1'+path),
            headers=request.headers,stream=request.stream,extensions=request.extensions)
        return await self.transport.handle_async_request(forwarded)

    async def aclose(self):await self.transport.aclose()


if __name__=='__main__':
    from tests.controlled_network import local_connections_only
    local_connections_only()
    parser=argparse.ArgumentParser()
    parser.add_argument('endpoint');parser.add_argument('--port',type=int,default=0)
    parser.add_argument('--web-dir',type=Path);parser.add_argument('--dev-origin',action='append',default=[])
    args=parser.parse_args()
    import opendirector_local.host as host
    def runtime():
        value=create_runtime();value.models.adapter.transport=LocalProviderTransport(args.endpoint)
        if os.environ.get('OPENDIRECTOR_TEST_BUILTINS'):
            from opendirector_backend.modules.skills.service import SkillLibrary
            value.skills.builtins=SkillLibrary(value.skills.store,value.skills.catalog,builtins=json.loads(Path(os.environ['OPENDIRECTOR_TEST_BUILTINS']).read_text())).builtins
        if os.environ.get('OPENDIRECTOR_TEST_WEB_RESEARCH'):
            from tests.web_research_fixture import install
            install(value,os.environ['OPENDIRECTOR_TEST_WEB_RESEARCH'])
        if os.environ.get('OPENDIRECTOR_TEST_NETWORK_IMPORT'):
            from tests.network_import_fixture import install
            install(value,os.environ['OPENDIRECTOR_TEST_NETWORK_IMPORT'])
        return value
    host.run_host(runtime=runtime(),port=args.port,web_directory=args.web_dir,dev_origins=args.dev_origin)
