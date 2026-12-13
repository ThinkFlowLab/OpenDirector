import asyncio
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.web.free_search import BingSearch

class Reply:
 def __init__(self,body):self.body=body;self.requests=[]
 async def fetch(self,url,**kw):self.requests.append((url,kw));return {'body':self.body}

@pytest.mark.parametrize('query,language,market',[('镜头语言','zh-Hans','zh-CN'),('camera framing','en-US','en-US')])
def test_bing_language_region_filters_and_no_credentials(query,language,market):
 from urllib.parse import urlsplit,parse_qs
 html=b'<li class="b_algo"><h2><a href="https://example.com/guide">Real source</a></h2><p>Actual snippet</p></li>'
 http=Reply(html);rows=asyncio.run(BingSearch().search(http,dict(query=query,domains=['example.com'],freshness='week')))
 url,kw=http.requests[0];params=parse_qs(urlsplit(url).query)
 assert urlsplit(url).hostname=='www.bing.com' and params['mkt']==[market] and params['setlang']==[language]
 assert 'site:example.com' in params['q'][0] and 'filters' in params
 assert not {b'authorization',b'cookie'}&dict(kw['headers']).keys()
 assert rows==[dict(title='Real source',url='https://example.com/guide',snippet='Actual snippet',publishedAt=None)]

@pytest.mark.parametrize('body,code',[(b'<html>captcha</html>','WEB_ACCESS_CHALLENGE'),(b'<html>verify you are human</html>','WEB_ACCESS_CHALLENGE'),(b'<html>navigation without search results</html>','WEB_SEARCH_UNAVAILABLE')])
def test_bing_failures_are_explicit_not_empty_success(body,code):
 with pytest.raises(ContractError,match=code):asyncio.run(BingSearch().search(Reply(body),dict(query='构图')))
