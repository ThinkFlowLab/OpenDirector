"""Direct public HTTP with DNS-pinned connections and bounded decoded bodies."""
import asyncio
import ipaddress
import socket
import zlib
from urllib.parse import urlsplit,urlunsplit,urljoin,parse_qsl

import httpcore
from opendirector_contracts import ContractError

BODY_LIMIT=2*1024*1024


def public_ip(value):
    try:
        address=ipaddress.ip_address(value.split('%')[0])
        if getattr(address,'ipv4_mapped',None):address=address.ipv4_mapped
        return address.is_global and not address.is_multicast
    except ValueError:return False


def public_url(value):
    if not isinstance(value,str) or not value or len(value)>2048 or any(ord(c)<33 or ord(c)==127 for c in value):
        raise ContractError('WEB_URL_REJECTED','请使用有效的公开 HTTP(S) 网页地址。')
    try:
        u=urlsplit(value);host=(u.hostname or '').encode('idna').decode('ascii').lower().rstrip('.')
        port=u.port
        sensitive={'apikey','accesstoken','authorization','password','signature','credential','xamzsignature','auth','token'}
        if (u.scheme not in {'http','https'} or not host or u.username is not None or u.password is not None
            or port not in {None,443 if u.scheme=='https' else 80} or '%' in host
            or host=='localhost' or host.endswith(('.localhost','.local','.internal','.test','.invalid')) or '.' not in host and ':' not in host
            or any(key.lower().replace('-','').replace('_','') in sensitive for key,_ in parse_qsl(u.query))):raise ValueError()
        try:
            ipaddress.ip_address(host)
            if not public_ip(host):raise ValueError()
        except ValueError:
            # Literal addresses must not be treated as DNS names on rejection.
            if ':' in host or all(c.isdigit() or c=='.' for c in host):raise
        authority='['+host+']' if ':' in host else host
        return urlunsplit((u.scheme,authority,u.path or '/',u.query,''))
    except (ValueError,UnicodeError):raise ContractError('WEB_URL_REJECTED','该网页地址不是允许的公开 HTTP(S) 地址。') from None


class PublicNetworkBackend(httpcore.AsyncNetworkBackend):
    def __init__(self,*,resolver=None,connector=None):
        self.resolver=resolver;self.connector=connector or httpcore.AnyIOBackend()

    async def connect_tcp(self,host,port,timeout=None,local_address=None,socket_options=None):
        public_url(('https' if port==443 else 'http')+'://'+('['+host+']' if ':' in host else host))
        if self.resolver:rows=await self.resolver(host,port)
        else:rows=await asyncio.get_running_loop().getaddrinfo(host,port,type=socket.SOCK_STREAM)
        addresses=list(dict.fromkeys(row[4][0] for row in rows))
        if not addresses or any(not public_ip(ip) for ip in addresses):
            raise ContractError('WEB_TARGET_REJECTED','网页解析到了非公网地址，已停止访问。')
        failure=None
        for address in addresses:
            try:stream=await self.connector.connect_tcp(address,port,timeout=timeout,local_address=local_address,socket_options=socket_options)
            except (OSError,httpcore.ConnectError,httpcore.ConnectTimeout) as error:failure=error;continue
            peer=stream.get_extra_info('server_addr')
            if not peer or not public_ip(peer[0]) or ipaddress.ip_address(peer[0])!=ipaddress.ip_address(address):
                await stream.aclose();raise ContractError('WEB_TARGET_REJECTED','网页实际连接目标与已校验地址不一致。')
            # httpcore performs TLS with the original hostname, not this IP.
            return stream
        raise httpcore.ConnectError('Public endpoint connection failed') from failure

    async def connect_unix_socket(self,*args,**kwargs):
        raise ContractError('WEB_TARGET_REJECTED','网页读取不支持本地套接字。')

    async def sleep(self,seconds):await asyncio.sleep(seconds)


class WebHTTP:
    def __init__(self,*,backend=None,pool_factory=None):
        self.backend=backend or PublicNetworkBackend();self.pool_factory=pool_factory or httpcore.AsyncConnectionPool

    async def fetch(self,url,*,method='GET',content=None,headers=(),redirects=True,on_bytes=lambda n:None,check=lambda:None):
        url=public_url(url);requested=url
        base=[(b'user-agent',b'OpenDirector/0.1 public-web-reader'),(b'accept',b'text/html,text/plain,application/xhtml+xml,application/json;q=0.8'),(b'accept-encoding',b'gzip,deflate')]
        overrides={key.lower() for key,_ in headers};base=[row for row in base if row[0] not in overrides]
        async with self.pool_factory(network_backend=self.backend,retries=0,max_connections=1,max_keepalive_connections=0) as pool:
            for hop in range(6):
                check()
                async with pool.stream(method,url,content=content,headers=[*base,*headers],extensions={'timeout':dict(connect=10,read=15,write=10,pool=5)}) as response:
                    check();metadata={k.decode('ascii','ignore').lower():v.decode('latin1') for k,v in response.headers}
                    if response.status in {301,302,303,307,308}:
                        if not redirects:raise ContractError('WEB_REDIRECT_REJECTED','搜索服务重定向未被接受，未转发认证信息。')
                        if hop==5 or not metadata.get('location'):raise ContractError('WEB_REDIRECT_LIMIT','网页重定向次数过多或目标缺失。')
                        url=public_url(urljoin(url,metadata['location']));continue
                    if response.status>=400:
                        code='WEB_RATE_LIMITED' if response.status==429 else 'WEB_ACCESS_DENIED' if response.status in {401,403} else 'WEB_HTTP_ERROR'
                        raise ContractError(code,f'网页服务返回 HTTP {response.status}。')
                    if response.status!=200:raise ContractError('WEB_RESPONSE_UNAVAILABLE',f'网页服务尚未返回完整内容（HTTP {response.status}）。')
                    try:declared=int(metadata.get('content-length','0'))
                    except ValueError:raise ContractError('WEB_RESPONSE_INVALID','网页响应长度无效。') from None
                    if declared>BODY_LIMIT:raise ContractError('WEB_RESPONSE_TOO_LARGE','网页响应超过 2 MiB 上限。')
                    encoding=metadata.get('content-encoding','identity').strip().lower()
                    if encoding not in {'identity','','gzip','deflate'}:raise ContractError('WEB_ENCODING_UNSUPPORTED','网页使用了不支持的压缩格式。')
                    decoder=zlib.decompressobj(16+zlib.MAX_WBITS if encoding=='gzip' else zlib.MAX_WBITS) if encoding in {'gzip','deflate'} else None
                    parts=[];wire=decoded=0
                    async for block in response.aiter_stream():
                        check();wire+=len(block);on_bytes(len(block))
                        if wire>BODY_LIMIT:raise ContractError('WEB_RESPONSE_TOO_LARGE','网页响应超过 2 MiB 上限。')
                        try:part=decoder.decompress(block,BODY_LIMIT-decoded+1) if decoder else block
                        except zlib.error:raise ContractError('WEB_RESPONSE_INVALID','网页压缩内容不完整或无效。') from None
                        decoded+=len(part)
                        if decoded>BODY_LIMIT or decoder and decoder.unconsumed_tail:raise ContractError('WEB_RESPONSE_TOO_LARGE','网页解压后超过 2 MiB 上限。')
                        parts.append(part)
                    if decoder:
                        try:tail=decoder.flush(BODY_LIMIT-decoded+1)
                        except zlib.error:raise ContractError('WEB_RESPONSE_INVALID','网页压缩内容不完整。') from None
                        if not decoder.eof or decoded+len(tail)>BODY_LIMIT:raise ContractError('WEB_RESPONSE_INVALID','网页压缩内容不完整或过大。')
                        parts.append(tail)
                    check()
                    return dict(requestedUrl=requested,url=url,headers=metadata,body=b''.join(parts),wireBytes=wire)
        raise ContractError('WEB_REDIRECT_LIMIT','网页重定向次数过多。')
