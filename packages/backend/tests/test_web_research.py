from pathlib import Path
from threading import Event,Thread
from time import monotonic,sleep
from uuid import uuid4
from copy import deepcopy
import asyncio,json
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.web.storage import WebStore
from opendirector_backend.modules.web.service import WebResearch
from opendirector_backend.modules.web.free_search import BingResults,destination
from .test_text_generation import runtime

class HTTP:
    def __init__(self,body=None):self.calls=[];self.body=body or '<html><title>画面构图</title><article><p>构图知识。'*1000+'</p><a href="/guide">指南</a><img src="/picture.png" alt="构图"></article></html>';self.delay=0
    async def fetch(self,url,**kwargs):
        self.calls.append((url,kwargs));await asyncio.sleep(self.delay);kwargs.get('check',lambda:None)();raw=self.body.encode();kwargs.get('on_bytes',lambda n:None)(len(raw));return dict(requestedUrl=url,url=url,headers={'content-type':'text/html; charset=utf-8'},body=raw,wireBytes=len(raw))

class Search:
    descriptor=dict(id='bing',label='Controlled Bing protocol')
    def __init__(self):self.calls=0
    async def search(self,http,args,**kw):
        self.calls+=1;kw['on_bytes'](100)
        return [dict(title=f'构图 {i}',url=f'https://example.com/{i}',snippet='参考摘要 '+str(i),publishedAt=None) for i in range(10)]

@pytest.fixture
def web(runtime,tmp_path):
    r=runtime;pid=r.projects.create('隔离联网验收')['id'];http=HTTP();provider=Search();service=WebResearch(WebStore(tmp_path/'web/research.sqlite3'),r.nodes.catalog,r.projects,http=http,search_provider=provider)
    return dict(r=r,pid=pid,service=service,http=http,provider=provider,scope=str(uuid4()))

def req(h,operation='web.read',**args):return dict(contractVersion=1,projectId=h['pid'],scopeId=h['scope'],requestId=str(uuid4()),operation=operation,arguments=args or dict(url='https://example.com/article'))

def test_fixed_bing_status_is_readonly_and_cannot_change_host_policy(web):
    h=web;s=h['service'];before=h['r'].projects.read(h['pid']);status=s.status()
    assert status['status']==dict(providerId='bing',searchEnabled=True,readEnabled=True,limits=dict(searches=6,reads=12,responseBytes=10485760))
    status['status']['limits']['searches']=999;assert s.status()['status']['limits']['searches']==6
    assert not hasattr(s,'configure') and not s.store.path.exists() and h['r'].projects.read(h['pid'])==before
    capabilities={v['key']:v for v in h['r'].capabilities.describe()['capabilities'] if v['key'].startswith('web.')}
    assert set(capabilities)=={'web.status','web.request','web.lookup'}
    for value in capabilities.values():assert s.catalog.schema(value['schemaRef'])
    s.execute(req(h));assert s.store.path.stat().st_mode&0o777==0o600 and s.store.path.parent.stat().st_mode&0o777==0o700
    with s.store.transaction() as db:
        tables={row[0] for row in db.execute('SELECT name FROM sqlite_master WHERE type="table"')}
    assert 'settings' not in tables and 'config_operations' not in tables


def test_page_snapshot_unicode_pagination_links_and_reopen_never_refetch(web):
    h=web;s=h['service'];before=deepcopy(h['r'].projects.read(h['pid']));request=req(h,limit=128,url='https://example.com/article')
    first=s.execute(request);assert first['status']=='succeeded' and first==s.execute(request)
    assert first['data']['source']['evidence']=='page_text' and len(h['http'].calls)==1
    text=first['data']['text'];cursor=first['data']['nextCursor'];fingerprint=first['data']['source']['fingerprint']
    # Recreate service/store as a host restart. Later network bytes may differ.
    h['http'].body='已被远端修改';reopened=WebResearch(WebStore(s.store.path),s.catalog,s.projects,http=h['http'],search_provider=h['provider'])
    while cursor:
        page=reopened.execute(req(h,cursor=cursor,limit=1024));assert page['data']['source']['fingerprint']==fingerprint
        text+=page['data']['text'];cursor=page['data']['nextCursor']
    assert '构图知识' in text and '已被远端修改' not in text and len(h['http'].calls)==1
    assert first['data']['linkCount']==2 and h['r'].projects.read(h['pid'])==before


def test_search_sources_and_cursor_reuse_exact_original_result(web):
    h=web;s=h['service'];q=req(h,'web.search',query='构图',limit=3);first=s.execute(q);assert first==s.execute(q)
    assert h['provider'].calls==1 and len(first['data']['sources'])==3 and first['data']['resultCount']==10
    page=s.execute(req(h,'web.search',cursor=first['data']['nextCursor'],limit=10));assert len(page['data']['sources'])==7 and page['data']['nextCursor'] is None
    assert page['data']['snapshotId']==first['data']['snapshotId'] and page['data']['sources'][0]['evidence']=='search_summary'
    assert page['data']['usage']['searches']==1 and h['provider'].calls==1


def test_scope_budget_persistent_and_no_unknown_request_replay(web,monkeypatch):
    from opendirector_backend.modules.web.storage import LIMITS
    monkeypatch.setitem(LIMITS,'searches',1);h=web;s=h['service']
    assert s.execute(req(h,'web.search',query='第一个'))['status']=='succeeded'
    with pytest.raises(ContractError,match='WEB_BUDGET_EXHAUSTED'):s.execute(req(h,'web.search',query='第二个'))
    assert h['provider'].calls==1
    request=req(h);s.store.begin(request,s.binding(),True)
    with pytest.raises(ContractError,match='WEB_REQUEST_UNKNOWN'):s.execute(request)
    assert not h['http'].calls and s.lookup(dict(contractVersion=1,projectId=h['pid'],requestId=request['requestId']))['status']=='dispatched'


def test_saved_response_after_lost_ack_reopen_reuses_original_without_refetch(web):
    h=web;s=h['service'];request=req(h);out=s.execute(request)
    reopened=WebResearch(WebStore(s.store.path),s.catalog,s.projects,http=h['http'],search_provider=h['provider'])
    assert reopened.execute(request)==out and len(h['http'].calls)==1
    with pytest.raises(ContractError,match='WEB_REQUEST_ID_REUSED'):reopened.execute(dict(request,arguments=dict(url='https://example.com/changed')))


def test_changed_host_policy_and_other_project_snapshot_are_rejected(web):
    h=web;s=h['service'];binding=s.binding();page=s.execute(req(h,limit=1,url='https://example.com/article'));binding['limits']['reads']+=1
    with pytest.raises(ContractError,match='WEB_POLICY_CHANGED'):s.execute(req(h),binding=binding)
    other=h['r'].projects.create('其他工程')['id'];request=req(h,cursor=page['data']['nextCursor']);request.update(projectId=other,scopeId=str(uuid4()))
    assert s.execute(request)['error']['code']=='WEB_SNAPSHOT_NOT_FOUND'


def test_stop_and_wall_timeout_interrupt_idle_network_and_keep_result_record(web):
    h=web;s=h['service'];h['http'].delay=10;stop=Event();started=Event();values=[];request=req(h)
    def check():
        started.set()
        if stop.is_set():raise ContractError('AGENT_NOT_DISPATCHABLE','stopped')
    thread=Thread(target=lambda:values.append(s.execute(request,check=check)));thread.start();assert started.wait(1)
    sleep(.15);at=monotonic();stop.set();thread.join(2);assert not thread.is_alive() and monotonic()-at<.4
    assert values[0]['error']['code']=='WEB_CANCELLED' and s.execute(request)==values[0]
    timeout=s.execute(req(h),timeout=.02);assert timeout['error']['code']=='WEB_TIMEOUT'


def test_model_result_budget_reduces_page_without_losing_continuation(web):
    h=web;s=h['service'];page=s.execute(req(h,url='https://example.com/article',limit=4096),max_bytes=4096)
    assert page['status']=='succeeded' and page['data']['nextCursor'] and len(page['data']['text'])<4096
    assert len(json.dumps(page['data'],ensure_ascii=False).encode())<4300 and len(h['http'].calls)==1


def test_bing_only_accepts_organic_blocks_and_decodes_source_destination():
    import base64
    target='https://example.com/composition';encoded=base64.urlsafe_b64encode(target.encode()).decode().rstrip('=')
    html=f'<a href="https://ad.example.com">广告</a><li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u=a1{encoded}">构图 &amp; 镜头</a></h2><div class="b_caption"><p>真实摘要</p></div></li><li class="b_algo"><h2><a href="http://127.0.0.1/private">私有</a></h2></li>'
    parser=BingResults();parser.feed(html);assert parser.rows==[dict(title='构图 & 镜头',url=target,snippet='真实摘要',publishedAt=None)]
    assert destination('https://www.bing.com/ck/a?u=broken') is None
