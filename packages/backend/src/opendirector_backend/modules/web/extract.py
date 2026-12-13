"""Bounded source extraction. HTML is data; scripts and remote media never run."""
from html.parser import HTMLParser
from hashlib import sha256
import re
from urllib.parse import urljoin,urlsplit
from opendirector_contracts import ContractError
from .network import public_url

SKIP={'script','style','noscript','nav','header','footer','form','svg','template'}
BLOCK={'p','div','section','article','main','li','br','h1','h2','h3','h4','h5','h6','tr','blockquote','pre','ul','ol'}


def link_url(base,value):
    try:return public_url(urljoin(base,value))
    except ContractError:return None


class PageText(HTMLParser):
    def __init__(self,base):
        super().__init__(convert_charrefs=True);self.base=base;self.hidden=[];self.title_mode=False;self.title=[];self.all=[];self.main=[];self.focus=0;self.links=[];self.anchor=None;self.published=None

    def add(self,text):
        self.all.append(text)
        if self.focus:self.main.append(text)

    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if tag in SKIP:self.hidden.append(tag)
        if self.hidden:return
        if tag=='title':self.title_mode=True
        if tag in {'main','article'}:self.focus+=1
        if tag in BLOCK:self.add('\n')
        if tag=='meta' and attrs.get('property',attrs.get('name','')).lower() in {'article:published_time','datepublished','date'}:self.published=attrs.get('content','')[:100] or None
        if tag=='a':
            url=link_url(self.base,attrs.get('href',''))
            self.anchor=dict(url=url,title='',kind='page',main=bool(self.focus)) if url and attrs.get('href') else None
        if tag in {'img','video','audio','source'}:
            url=link_url(self.base,attrs.get('src',''))
            if url and attrs.get('src'):
                kind=tag if tag in {'video','audio'} else 'image' if tag=='img' else 'candidate'
                self.links.append(dict(url=url,title=attrs.get('alt',attrs.get('title',''))[:240],kind=kind,main=bool(self.focus)))

    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in {'img','source','br','meta','link','input','hr'}:self.handle_endtag(tag)

    def handle_endtag(self,tag):
        if self.hidden:
            if tag==self.hidden[-1]:self.hidden.pop()
            return
        if tag=='title':self.title_mode=False
        if tag=='a' and self.anchor:self.links.append(self.anchor);self.anchor=None
        if tag in BLOCK:self.add('\n')
        if tag in {'main','article'}:self.focus=max(0,self.focus-1)

    def handle_data(self,data):
        if self.hidden:return
        if self.title_mode:self.title.append(data);return
        self.add(data)
        if self.anchor:self.anchor['title']=(self.anchor['title']+data)[:240]


def extract_page(response,check=lambda:None):
    body=response['body'];kind=response['headers'].get('content-type','').split(';',1)[0].lower().strip()
    sample=body.lstrip()[:100]
    if sample.startswith((b'%PDF-',b'\x89PNG',b'\xff\xd8',b'GIF8',b'PK\x03\x04')) or kind not in {'','text/html','application/xhtml+xml','text/plain','text/markdown','application/json'}:
        raise ContractError('WEB_CONTENT_UNSUPPORTED','该地址不是支持的网页正文；本阶段不解析文档或下载媒体。')
    match=re.search(r'charset\s*=\s*["\x27]?([a-zA-Z0-9_-]+)',response['headers'].get('content-type',''))
    if not match:match=re.search(r'charset\s*=\s*["\x27]?([a-zA-Z0-9_-]+)',body[:2048].decode('ascii','ignore'))
    encoding=match.group(1).lower() if match else 'utf-8-sig'
    if encoding not in {'utf-8','utf8','utf-8-sig','gbk','gb2312','gb18030','big5','shift_jis','iso-8859-1','windows-1252'}:encoding='utf-8-sig'
    text=body.decode(encoding,'replace');check()
    html=kind in {'text/html','application/xhtml+xml'} or not kind and bool(re.search(r'<(?:html|body|article|main)[\s>]',text[:4096],re.I))
    links=[];published=None
    if html:
        parser=PageText(response['url'])
        for i in range(0,len(text),32768):check();parser.feed(text[i:i+32768])
        parser.close();title=' '.join(''.join(parser.title).split())[:240]
        main=''.join(parser.main).strip();text=main or ''.join(parser.all);published=parser.published
        seen=set()
        for link in sorted(parser.links,key=lambda item:not item['main']):
            if link['url'] in seen:continue
            seen.add(link['url']);links.append({k:link[k].strip() for k in ['url','title','kind']})
            if len(links)==40:break
    else:title=urlsplit(response['url']).hostname or '网页'
    text='\n'.join(re.sub(r'[\t \r\f\v]+',' ',line).strip() for line in text.split('\n'))
    text=re.sub(r'\n{3,}','\n\n',text).strip()
    if not text:raise ContractError('WEB_CONTENT_EMPTY','网页未返回可读取正文，可能需要登录或动态加载。')
    if re.search(r'verify you are human|unusual traffic|请完成.{0,8}验证|安全验证|checking your browser',text[:4000],re.I) and len(text)<6000:
        raise ContractError('WEB_ACCESS_CHALLENGE','网页返回访问验证，未将验证页当作正文。')
    if len(text)<400 and re.search(r'javascript is required|enable javascript|正在加载|please wait',text,re.I):
        raise ContractError('WEB_DYNAMIC_CONTENT','网页需要动态加载，当前未取得正文。')
    retained=text[:65536].encode('utf-8')[:131072].decode('utf-8','ignore')
    return dict(title=title or '网页',text=retained,contentComplete=len(retained)==len(text),links=links,publishedAt=published,
                fingerprint='sha256:'+sha256(retained.encode('utf-8')).hexdigest())
