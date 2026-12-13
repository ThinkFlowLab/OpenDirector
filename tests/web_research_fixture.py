"""Test host only; public service uses its actual persisted quotas and records."""
import asyncio,json
from pathlib import Path
class Search:
 descriptor=dict(id='bing',label='Bing 网页搜索（免 Key）')
 def __init__(self,path):self.path=Path(path)
 async def search(self,http,args,**kw):
  self.path.write_text(str(int(self.path.read_text())+1) if self.path.exists() else '1');kw['on_bytes'](100)
  return [dict(title='受控构图指南',url='https://example.com/guide',snippet='测试搜索摘要，未读取正文。',publishedAt=None)]
class HTTP:
 async def fetch(self,url,**kw):
  kw['check']();body='<html><title>构图指南</title><article><h1>构图</h1><p>主体应清楚，景别帮助叙事。</p></article></html>'.encode();kw['on_bytes'](len(body));return dict(requestedUrl=url,url=url,body=body,headers={'content-type':'text/html; charset=utf-8'},wireBytes=len(body))
def install(r,path):r.web.search_provider=Search(path);r.web.http=HTTP()
