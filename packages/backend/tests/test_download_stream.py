"""Actual streaming state machine, mocked HTTP pool; actual public-target guards reuse M8-11."""
import asyncio,gzip
from pathlib import Path
from contextlib import asynccontextmanager
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.downloads.transport import DownloadHTTP

class Response:
 def __init__(self,status,headers,blocks):self.status=status;self.headers=[(k.encode(),str(v).encode()) for k,v in headers.items()];self.blocks=blocks
 async def aiter_stream(self):
  for b in self.blocks:await asyncio.sleep(0);yield b
class Pool:
 def __init__(self,responses,requests):self.responses=iter(responses);self.requests=requests
 async def __aenter__(self):return self
 async def __aexit__(self,*_):pass
 @asynccontextmanager
 async def stream(self,method,url,**kwargs):self.requests.append((url,kwargs));yield next(self.responses)
def transfer(tmp_path,rows,initial=b'',saved=None,limit=100):
 path=tmp_path/'file.part'
 if initial:path.write_bytes(initial)
 requests=[];charged=[];meta={};http=DownloadHTTP(pool_factory=lambda **_:Pool(rows,requests))
 result=asyncio.run(http.guarded('https://example.com/media',path,saved or {},limit=limit,seconds=2,check=lambda:None,charge=charged.append,progress=lambda *_:None,save=meta.update))
 return path.read_bytes(),result,requests,charged,meta

def test_stream_keeps_binary_bytes_and_etag_and_resumes_exact_version(tmp_path):
 data,result,requests,charged,meta=transfer(tmp_path,[Response(200,{'content-type':'image/png','content-length':6,'etag':'"fixed"'},[b'abc',b'def'])]);assert data==b'abcdef' and sum(charged)==6 and meta['etag']=='"fixed"'
 data,result,requests,charged,meta=transfer(tmp_path,[Response(206,{'content-range':'bytes 3-5/6','content-length':3,'etag':'"fixed"'},[b'def'])],initial=b'abc',saved=dict(etag='"fixed"',totalBytes=6,finalUrl='https://example.com/media'))
 assert data==b'abcdef' and sum(charged)==3 and dict(requests[0][1]['headers'])[b'range']==b'bytes=3-'

@pytest.mark.parametrize('status,headers,blocks,code',[(200,{'content-type':'text/html'},[b'html'],'DOWNLOAD_NOT_MEDIA'),(200,{'content-length':101},[],'DOWNLOAD_TOO_LARGE'),(200,{},[b'x'*101],'DOWNLOAD_TOO_LARGE'),(200,{'content-length':10},[b'short'],'DOWNLOAD_INCOMPLETE'),(200,{'content-encoding':'gzip'},[gzip.compress(b'x')],'DOWNLOAD_ENCODING_UNSUPPORTED'),(302,{'location':'http://127.0.0.1/private'},[],'WEB_URL_REJECTED')])
def test_invalid_response_never_returns_ready_file(tmp_path,status,headers,blocks,code):
 with pytest.raises(ContractError,match=code):transfer(tmp_path,[Response(status,headers,blocks)])

@pytest.mark.parametrize('status,headers',[(200,{'etag':'"fixed"'}),(206,{'etag':'"changed"','content-range':'bytes 3-5/6'}),(206,{'etag':'"fixed"','content-range':'bytes 2-5/6'})])
def test_changed_sources_are_not_spliced(tmp_path,status,headers):
 with pytest.raises(ContractError,match='DOWNLOAD_SOURCE_CHANGED'):transfer(tmp_path,[Response(status,headers,[b'def'])],initial=b'abc',saved=dict(etag='"fixed"',totalBytes=6,finalUrl='https://example.com/media'))
 assert (tmp_path/'file.part').read_bytes()==b'abc'
