"""Public web research boundary shared by Agent, API and CLI."""
import asyncio,base64,json
from contextlib import suppress
from datetime import datetime,timezone
from threading import Event
from urllib.parse import urlsplit
from uuid import uuid4,UUID,uuid5
import httpcore
from opendirector_contracts import ContractError
from copy import deepcopy
from .storage import require,digest,encoded,LIMITS
from .network import WebHTTP,public_url
from .extract import extract_page
from .free_search import BingSearch

WEB='urn:opendirector:contracts:v1:web#/$defs/'
def now():return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')


def cursor(snapshot,offset,part):
    return base64.urlsafe_b64encode(encoded(dict(snapshotId=snapshot['id'],offset=offset,part=part,operation=snapshot['operation'])).encode()).decode().rstrip('=')


def decode_cursor(value,operation):
    try:
        raw=base64.urlsafe_b64decode(value+'='*(-len(value)%4));data=json.loads(raw)
        assert set(data)=={'snapshotId','offset','part','operation'} and str(UUID(data['snapshotId']))==data['snapshotId']
        assert data['operation']==operation and data['part'] in {'sources','text','links'} and type(data['offset']) is int and data['offset']>=0
        return data
    except (ValueError,AssertionError,TypeError,KeyError):raise ContractError('WEB_CURSOR_INVALID','网页续读位置无效。') from None


class WebResearch:
    def __init__(self,store,catalog,projects,*,http=None,search_provider=None):
        self.store,self.catalog,self.projects=store,catalog,projects;self.http=http or WebHTTP()
        self.search_provider=search_provider or BingSearch()

    def status(self):
        return self.catalog.validate(WEB+'StatusResponse',dict(contractVersion=1,status=dict(
            providerId='bing',searchEnabled=True,readEnabled=True,limits=deepcopy(LIMITS))))

    def binding(self):
        # Frozen host policy, not a mutable user setting or a connectivity test.
        return dict(revision=0,providerId='bing',searchAvailable=True,readEnabled=True,limits=deepcopy(LIMITS))

    def lookup(self,request):
        self.catalog.validate(WEB+'LookupRequest',request);self.projects.require_active(request['projectId'])
        value=self.store.request(request['projectId'],request['requestId']);require(value is not None,'WEB_REQUEST_NOT_FOUND','找不到该网络请求。')
        return self.catalog.validate(WEB+'RequestResponse',value)

    def execute(self,request,*,check=lambda:None,binding=None,max_bytes=14000,timeout=None):
        self.catalog.validate(WEB+'Request',request);self.projects.require_active(request['projectId']);check()
        prior=self.store.request(request['projectId'],request['requestId'])
        if prior:
            # begin validates the exact original envelope before result reuse.
            value,_=self.store.begin(request,binding or self.binding(),False)
            require(value['status']!='dispatched','WEB_REQUEST_UNKNOWN','原网络请求尚无已保存结果，未重新发起；如需重试应使用新请求身份并重新计量。')
            return self.catalog.validate(WEB+'RequestResponse',value)
        current=self.binding();fresh='cursor' not in request['arguments']
        if binding is not None:require(not fresh or binding==current,'WEB_POLICY_CHANGED','联网执行策略与原运行不一致，未切换原请求依据。')
        binding=binding or current
        args=dict(request['arguments'])
        if fresh and request['operation']=='web.read':args['url']=public_url(args['url'])
        if fresh and request['operation']=='web.search':
            args['query']=args['query'].strip();require(bool(args['query']),'INVALID_ARGUMENT','请输入有效搜索词。')
            domains=[]
            for item in args.get('domains',[]):
                url=public_url('https://'+item);host=urlsplit(url).hostname
                require(urlsplit(url).path=='/' and not urlsplit(url).query,'INVALID_ARGUMENT','搜索范围必须是域名。');domains.append(host)
            if domains:args['domains']=domains
        result,claimed=self.store.begin(request,binding,fresh)
        require(claimed,'WEB_REQUEST_IN_PROGRESS','原网络请求正在执行，不重复发起。')
        stopped=Event()
        def checkpoint():
            require(not stopped.is_set(),'WEB_CANCELLED','网页读取已停止。');check()
        try:
            if not fresh:
                page=decode_cursor(args['cursor'],request['operation']);snapshot=self.store.snapshot(request['projectId'],page['snapshotId']);offset,part=page['offset'],page['part']
                data=self.fit(request,snapshot,offset,part,max_bytes)
                return self.checked(self.store.finish(request,data=data))
            seconds=20 if request['operation']=='web.search' else 30
            async def work():
                kwargs=dict(check=checkpoint,on_bytes=lambda n:self.store.charge_bytes(request,n))
                if request['operation']=='web.search':
                    rows=await self.search_provider.search(self.http,args,**kwargs);snapshot=self.search_snapshot(request,args,rows,binding['providerId'])
                else:
                    response=await self.http.fetch(args['url'],**kwargs);parsed=await asyncio.to_thread(extract_page,response,checkpoint)
                    sid=str(uuid4());source=dict(sourceId=str(uuid5(UUID(sid),'source')),title=parsed['title'],url=response['url'],requestedUrl=response['requestedUrl'],fetchedAt=now(),publishedAt=parsed['publishedAt'],fingerprint=parsed['fingerprint'],evidence='page_text',contentComplete=parsed['contentComplete'])
                    snapshot=dict(id=sid,operation='web.read',source=source,text=parsed['text'],links=parsed['links'])
                checkpoint();data=self.fit(request,snapshot,0,'sources' if request['operation']=='web.search' else 'text',max_bytes)
                return self.checked(self.store.finish(request,data=data,snapshot=snapshot))
            async def guarded():
                async def watch():
                    while True:checkpoint();await asyncio.sleep(.1)
                task=asyncio.create_task(work());monitor=asyncio.create_task(watch())
                try:
                    async with asyncio.timeout(min(seconds,timeout) if timeout is not None else seconds):
                        done,_=await asyncio.wait([task,monitor],return_when=asyncio.FIRST_COMPLETED)
                        if monitor in done:await monitor
                        return await task
                finally:
                    stopped.set()
                    for pending in [task,monitor]:
                        if not pending.done():pending.cancel()
                        with suppress(asyncio.CancelledError,Exception):await pending
            async def scheduled():
                resources=getattr(self,'resources',None)
                if resources is None:return await guarded()
                async with resources.async_scope({'transfer':1},check=checkpoint):return await guarded()
            return asyncio.run(scheduled())
        except ContractError as error:
            code=error.code if not error.code.startswith('AGENT_') else 'WEB_CANCELLED'
            message=error.message if not error.code.startswith('AGENT_') else '本次网络请求已停止，已完成结果保留。'
        except (TimeoutError,httpcore.TimeoutException):code,message='WEB_TIMEOUT','网络请求超时，原请求未自动重试。'
        except (OSError,httpcore.NetworkError,httpcore.ProtocolError):code,message='WEB_NETWORK_UNAVAILABLE','无法连接公开网页服务，原请求未自动重试。'
        except Exception:code,message='WEB_RESPONSE_INVALID','网络响应解析或保存失败，原请求未自动重试。'
        finally:stopped.set()
        return self.checked(self.store.finish(request,error=dict(code=code,message=message[:2048])))

    def checked(self,result):return self.catalog.validate(WEB+'RequestResponse',result)

    def search_snapshot(self,request,args,rows,provider):
        sid=str(uuid4());sources=[];seen=set()
        for row in rows:
            try:url=public_url(row['url'])
            except (ContractError,KeyError,TypeError):continue
            host=urlsplit(url).hostname
            if args.get('domains') and not any(host==d or host.endswith('.'+d) for d in args['domains']):continue
            if url in seen:continue
            seen.add(url);sources.append(dict(sourceId=str(uuid5(UUID(sid),str(len(sources)))),title=str(row.get('title',''))[:240],url=url,snippet=str(row.get('snippet',''))[:1000],publishedAt=str(row['publishedAt'])[:100] if row.get('publishedAt') else None,evidence='search_summary'))
            if len(sources)==10:break
        return dict(id=sid,operation='web.search',query=args['query'],providerId=provider,fetchedAt=now(),sources=sources)

    def fit(self,request,snapshot,offset,part,max_bytes):
        limit=request['arguments'].get('limit',5 if request['operation']=='web.search' else 1024)
        while True:
            data=self.page(request,snapshot,offset,part,limit)
            if len(encoded(data).encode())<=max_bytes:return data
            require(limit>1,'WEB_RESULT_TOO_LARGE','单条来源信息超过结果预算，未截坏来源或正文。');limit=max(1,limit//2)

    def page(self,request,snapshot,offset,part,limit):
        common=dict(requestId=request['requestId'],snapshotId=snapshot['id'],usage=self.store.usage(request['projectId'],request['scopeId']))
        require(snapshot['operation']==request['operation'],'WEB_CURSOR_INVALID','续读位置不属于该操作。')
        if request['operation']=='web.search':
            rows=snapshot['sources'];require(part=='sources' and offset<=len(rows),'WEB_CURSOR_INVALID','搜索续读位置无效。');page=rows[offset:offset+limit]
            return dict(common,query=snapshot['query'],providerId=snapshot['providerId'],fetchedAt=snapshot['fetchedAt'],sources=page,resultCount=len(rows),nextCursor=cursor(snapshot,offset+len(page),part) if offset+len(page)<len(rows) else None)
        text,links=snapshot['text'],snapshot['links'];require(part in {'text','links'} and offset<=len(text if part=='text' else links),'WEB_CURSOR_INVALID','网页续读位置无效。')
        content=text[offset:offset+limit] if part=='text' else '';returned=links[:min(4,limit)] if part=='text' else links[offset:offset+min(limit,10)]
        next_offset=offset+(len(content) if part=='text' else len(returned));more=next_offset<len(text if part=='text' else links)
        return dict(common,source=snapshot['source'],part=part,text=content,offset=offset,totalCharacters=len(text),links=returned,linkCount=len(links),nextCursor=cursor(snapshot,next_offset,part) if more else None,nextLinksCursor=cursor(snapshot,len(returned),'links') if part=='text' and len(returned)<len(links) else None)
