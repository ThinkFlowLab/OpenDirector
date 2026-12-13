"""Bounded streaming download on the same DNS/peer-pinned public transport."""
import asyncio,re,os,shutil
from urllib.parse import urljoin
from opendirector_contracts import ContractError
from opendirector_connection.filesystem import open_file
from ..web.network import WebHTTP,public_url
from .store import require
class DownloadHTTP(WebHTTP):
 async def transfer(self,url,path,saved,*,limit,seconds,check,charge,progress,save):
  current=public_url(url);offset=path.stat().st_size if path.exists() else 0
  require(not path.is_symlink(),'DOWNLOAD_FILE_INVALID','暂存文件路径无效。')
  if offset:require(saved and saved.get('etag') and not saved['etag'].startswith('W/'),'DOWNLOAD_RESUME_UNVERIFIABLE','原文件没有强版本依据，不能安全续传；请明确重新下载。')
  headers=[(b'user-agent',b'OpenDirector/0.1 public-media-import'),(b'accept',b'*/*'),(b'accept-encoding',b'identity')]
  if offset:headers.extend([(b'range',f'bytes={offset}-'.encode()),(b'if-range',saved['etag'].encode('latin1'))])
  started=asyncio.get_running_loop().time();last=started
  async with asyncio.timeout(seconds):
   async with self.pool_factory(network_backend=self.backend,retries=0,max_connections=1,max_keepalive_connections=0) as pool:
    for hop in range(6):
     check()
     async with pool.stream('GET',current,headers=headers,extensions={'timeout':dict(connect=10,read=15,write=10,pool=5)}) as response:
      check();h={k.decode('ascii','ignore').lower():v.decode('latin1') for k,v in response.headers}
      if response.status in {301,302,303,307,308}:
       require(hop<5 and h.get('location'),'DOWNLOAD_REDIRECT_LIMIT','媒体地址重定向次数过多。');current=public_url(urljoin(current,h['location']));continue
      require(response.status in ({206} if offset else {200}),'DOWNLOAD_SOURCE_CHANGED' if offset else 'DOWNLOAD_HTTP_ERROR',f'媒体请求返回 HTTP {response.status}，未导入。')
      require(h.get('content-encoding','identity').lower() in {'identity',''},'DOWNLOAD_ENCODING_UNSUPPORTED','媒体下载不接受压缩传输。')
      try:declared=int(h['content-length']) if h.get('content-length') else None
      except ValueError:raise ContractError('DOWNLOAD_RESPONSE_INVALID','媒体长度无效。') from None
      total=declared
      if offset:
       match=re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',h.get('content-range',''))
       require(match and int(match[1])==offset and int(match[2])+1==int(match[3]) and saved['finalUrl']==current and h.get('etag')==saved['etag'] and int(match[3])==saved.get('totalBytes'),'DOWNLOAD_SOURCE_CHANGED','远端文件版本或续传区间已变化，未拼接。');total=int(match[3]);require(declared is None or declared==total-offset,'DOWNLOAD_RESPONSE_INVALID','续传长度不一致。')
      require(total is None or offset<=total<=limit,'DOWNLOAD_TOO_LARGE','媒体文件超过单文件大小限制。')
      require(shutil.disk_usage(path.parent).free>=3*(total-offset if total is not None else limit)+64*1024**2,'DOWNLOAD_DISK_FULL','可用磁盘空间不足。')
      content_type=h.get('content-type','').split(';')[0].lower();require(content_type not in {'text/html','application/xhtml+xml','application/json','text/plain'},'DOWNLOAD_NOT_MEDIA','返回的是网页或文本，不能作为媒体导入。')
      facts=dict(finalUrl=current,totalBytes=total,etag=h.get('etag'),contentType=content_type)
      if not offset:save(facts)
      mode=os.O_WRONLY|os.O_CREAT|(os.O_APPEND if offset else os.O_TRUNC)
      fd=open_file(path,mode,0o600);count=offset
      try:
       with os.fdopen(fd,'ab' if offset else 'wb') as target:
        async for block in response.aiter_stream():
         check();charge(len(block));count+=len(block);require(count<=limit,'DOWNLOAD_TOO_LARGE','媒体文件超过单文件大小限制。');require(total is None or count<=total,'DOWNLOAD_RESPONSE_INVALID','实际响应超过声明长度。')
         target.write(block)
         at=asyncio.get_running_loop().time()
         if at-last>=.5:target.flush();progress(count,total);last=at
        target.flush();os.fsync(target.fileno());check()
      finally:progress(count,total)
      require(total is None or count==total,'DOWNLOAD_INCOMPLETE','媒体传输尚未完成，保留原文件以便核对或恢复。');require(count>0,'DOWNLOAD_EMPTY','媒体文件为空。')
      return dict(facts,sizeBytes=count)
  raise ContractError('DOWNLOAD_REDIRECT_LIMIT','媒体地址重定向次数过多。')
 async def guarded(self,*args,check,**kwargs):
  async def watch():
   while True:check();await asyncio.sleep(.1)
  task=asyncio.create_task(self.transfer(*args,check=check,**kwargs));monitor=asyncio.create_task(watch())
  try:
   done,_=await asyncio.wait([task,monitor],return_when=asyncio.FIRST_COMPLETED)
   if monitor in done:await monitor
   return await task
  finally:
   for value in [task,monitor]:
    if not value.done():value.cancel()
   await asyncio.gather(task,monitor,return_exceptions=True)
