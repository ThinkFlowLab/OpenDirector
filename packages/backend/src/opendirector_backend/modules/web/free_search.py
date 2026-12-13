"""Bing public HTML search; no retired Bing API and no account credentials.

Protocol references: ScienceDiscovery data-source/web/native/free-engines.ts.
Results must be organic blocks, not arbitrary navigation links on a 200 page.
"""
import base64,re
from html.parser import HTMLParser
from urllib.parse import urlencode,urlsplit,parse_qs,urljoin
from opendirector_contracts import ContractError
from .network import public_url

BROWSER='Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'


def destination(value):
    url=urljoin('https://www.bing.com',value);parts=urlsplit(url)
    if parts.hostname in {'bing.com','www.bing.com','cn.bing.com'} and parts.path=='/ck/a':
        encoded=parse_qs(parts.query).get('u',[''])[0]
        if encoded.startswith('a1'):
            try:url=base64.urlsafe_b64decode(encoded[2:]+'='*(-len(encoded[2:])%4)).decode('utf-8')
            except (ValueError,UnicodeError):return None
        elif encoded.startswith(('http://','https://')):url=encoded
        else:return None
    try:
        url=public_url(url)
        if (urlsplit(url).hostname or '').removeprefix('www.') in {'bing.com','cn.bing.com'}:return None
        return url
    except ContractError:return None


class BingResults(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.depth=0;self.row=None;self.heading=False;self.caption=False;self.anchor=False;self.rows=[];self.seen=set()
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag=='li':
            if self.depth:self.depth+=1
            elif 'b_algo' in attrs.get('class','').split():self.depth=1;self.row=dict(title='',url=None,snippet='',publishedAt=None)
        if not self.depth:return
        if tag=='h2':self.heading=True
        if tag=='a' and self.heading and self.row['url'] is None:self.row['url']=destination(attrs.get('href',''));self.anchor=True
        if tag=='p':self.caption=True
    def handle_endtag(self,tag):
        if not self.depth:return
        if tag=='h2':self.heading=False;self.anchor=False
        if tag=='a':self.anchor=False
        if tag=='p':self.caption=False
        if tag=='li':
            self.depth-=1
            if not self.depth:
                row=self.row
                if row['url'] and row['title'].strip() and row['url'] not in self.seen:
                    self.seen.add(row['url']);row['title']=' '.join(row['title'].split());row['snippet']=' '.join(row['snippet'].split());self.rows.append(row)
                self.row=None;self.heading=self.caption=self.anchor=False
    def handle_data(self,data):
        if not self.depth:return
        if self.heading and self.anchor:self.row['title']=(self.row['title']+data)[:240]
        elif self.caption:self.row['snippet']=(self.row['snippet']+data)[:1000]


class BingSearch:
    descriptor=dict(id='bing',label='Bing 网页搜索（免 Key）')
    async def search(self,http,args,**kwargs):
        chinese=bool(re.search(r'[\u3400-\u9fff]',args['query']));query=args['query']
        if args.get('domains'):query+=' ('+' OR '.join('site:'+host for host in args['domains'])+')'
        params=dict(q=query,setlang='zh-Hans' if chinese else 'en-US',mkt='zh-CN' if chinese else 'en-US',cc='CN' if chinese else 'US')
        if args.get('freshness','any')!='any':params['filters']='ex1:"ez'+dict(day='1',week='2',month='3',year='5')[args['freshness']]+'"'
        response=await http.fetch('https://www.bing.com/search?'+urlencode(params),headers=[(b'user-agent',BROWSER.encode()),(b'accept',b'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8'),(b'accept-language',b'zh-CN,zh-Hans;q=0.9,zh;q=0.8,en;q=0.6' if chinese else b'en-US,en;q=0.9')],**kwargs)
        text=response['body'].decode('utf-8','replace')
        if re.search(r'verify you are human|unusual traffic|captcha|请完成.{0,8}验证',text,re.I):
            raise ContractError('WEB_ACCESS_CHALLENGE','Bing 返回了访问验证，未把验证页当作搜索结果。')
        parser=BingResults();parser.feed(text);parser.close()
        if not parser.rows:raise ContractError('WEB_SEARCH_UNAVAILABLE','Bing 未返回可识别的搜索结果，可能是访问限制或页面结构变化；未返回假成功。')
        return parser.rows[:10]
