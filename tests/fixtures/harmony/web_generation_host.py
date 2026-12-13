"""Controlled network bytes on the real production entry; no product switches."""
import json
from pathlib import Path

from opendirector_local.bootstrap import create_runtime
from tests import model_generation_host
from tests.web_research_fixture import install as web_install


def runtime(directory):
    # Reuse the original protocol fixture and its real PNG/MP4/MP3 files.
    model_generation_host.create_runtime=create_runtime
    r=model_generation_host.runtime(directory)
    web_install(r,directory/'search-count')
    media={'png':model_generation_host.png(256,256),
           'mp4':(directory/'video.mp4').read_bytes(),
           'mp3':model_generation_host.audio()}
    class Transfer:
        async def guarded(self,url,path,saved,**kw):
            body=media[Path(url).suffix[1:]];kw['check']()
            with (directory/'network-transfers.jsonl').open('a') as log:
                log.write(json.dumps(dict(url=url,bytes=len(body)))+'\n')
            kw['charge'](len(body))
            kw['save'](dict(finalUrl=url,totalBytes=len(body),etag='"controlled"'))
            path.write_bytes(body)
            return dict(finalUrl=url,sizeBytes=len(body))
    r.downloads.http=Transfer()
    return r
