import asyncio,gzip,socket
from contextlib import asynccontextmanager
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.web.network import public_url,PublicNetworkBackend,WebHTTP,BODY_LIMIT
from opendirector_backend.modules.web.extract import extract_page

@pytest.mark.parametrize('url',['http://127.0.0.1','http://[::1]','https://10.0.0.1','http://169.254.169.254','file:///tmp/a','https://name:secret@example.com','http://localhost','http://host.local','https://example.com:8000','https://example.com\n/a'])
def test_private_or_credential_targets_rejected(url):
    with pytest.raises(ContractError):public_url(url)

def test_pins_validated_dns_address_and_checks_actual_peer():
    class Stream:
        def __init__(self,peer):self.peer=peer;self.closed=False
        def get_extra_info(self,name):return (self.peer,443)
        async def aclose(self):self.closed=True
    class Connector:
        async def connect_tcp(self,host,*a,**kw):self.host=host;return stream
    async def run():
        nonlocal stream
        async def resolve(host,port):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('93.184.216.34',port))]
        connector=Connector();backend=PublicNetworkBackend(resolver=resolve,connector=connector)
        assert await backend.connect_tcp('example.com',443) is stream and connector.host=='93.184.216.34'
        stream=Stream('127.0.0.1')
        with pytest.raises(ContractError,match='WEB_TARGET_REJECTED'):await backend.connect_tcp('example.com',443)
        assert stream.closed
        async def bad(host,port):return [(socket.AF_INET,socket.SOCK_STREAM,6,'',('10.0.0.1',port))]
        with pytest.raises(ContractError,match='WEB_TARGET_REJECTED'):await PublicNetworkBackend(resolver=bad,connector=connector).connect_tcp('example.com',443)
    stream=Stream('93.184.216.34');asyncio.run(run())

class Pool:
    def __init__(self,responses):self.responses=responses;self.calls=[]
    async def __aenter__(self):return self
    async def __aexit__(self,*_):pass
    @asynccontextmanager
    async def stream(self,method,url,**kw):
        self.calls.append((method,url,kw));value=self.responses.pop(0)
        class Response:
            status=value[0];headers=value[1]
            async def aiter_stream(self):
                for chunk in value[2]:yield chunk
        yield Response()

def test_redirect_rechecked_and_credentials_never_forwarded():
    pool=Pool([(302,[(b'location',b'http://127.0.0.1/private')],[])])
    with pytest.raises(ContractError,match='WEB_URL_REJECTED'):asyncio.run(WebHTTP(pool_factory=lambda **_:pool).fetch('https://example.com'))
    assert len(pool.calls)==1
    pool=Pool([(302,[(b'location',b'https://other.example.com')],[])])
    with pytest.raises(ContractError,match='WEB_REDIRECT_REJECTED'):asyncio.run(WebHTTP(pool_factory=lambda **_:pool).fetch('https://example.com',redirects=False,headers=[(b'authorization',b'Bearer fixture')]))
    assert len(pool.calls)==1

def test_zip_bomb_and_declared_oversize_are_bounded():
    for headers,chunks in [([(b'content-length',str(BODY_LIMIT+1).encode())],[]), ([(b'content-encoding',b'gzip')],[gzip.compress(b'x'*(BODY_LIMIT+1))])]:
        pool=Pool([(200,headers,chunks)])
        with pytest.raises(ContractError,match='WEB_RESPONSE_TOO_LARGE'):asyncio.run(WebHTTP(pool_factory=lambda **_:pool).fetch('https://example.com'))

def response(body,content='text/html'):return dict(url='https://example.com/article',body=body.encode(),headers={'content-type':content})

def test_extract_main_content_and_candidate_links_without_executing_html():
    result=extract_page(response('<html><title>标题</title><nav>导航</nav><article><h1>正文</h1><p>第一段<script>fetch("http://localhost")</script></p><p><a href="/more">更多</a><img src="/image.png" alt="参考"></p><img src="http://127.0.0.1/a"></article><footer>页脚</footer></html>'))
    assert result['title']=='标题' and '第一段' in result['text']
    assert all(t not in result['text'] for t in ['导航','页脚','fetch','localhost'])
    assert {r['url'] for r in result['links']}=={'https://example.com/more','https://example.com/image.png'}
    assert result['contentComplete'] and result['fingerprint'].startswith('sha256:')

@pytest.mark.parametrize('body,content,code',[('%PDF-test','application/pdf','WEB_CONTENT_UNSUPPORTED'),('<script>x()</script>','text/html','WEB_CONTENT_EMPTY'),('Please enable JavaScript','text/html','WEB_DYNAMIC_CONTENT'),('Verify you are human','text/html','WEB_ACCESS_CHALLENGE')])
def test_non_body_content_is_not_reported_as_a_read_page(body,content,code):
    with pytest.raises(ContractError,match=code):extract_page(response(body,content))

def test_extraction_retains_bounded_unicode_and_reports_truncation():
    result=extract_page(response('中文'*100000,'text/plain'));assert not result['contentComplete'] and len(result['text'].encode())<=131072
