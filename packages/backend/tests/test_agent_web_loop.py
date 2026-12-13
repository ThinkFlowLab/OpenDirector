"""Pinned SDK loop uses research receipts, not invented citations or shell/CLI."""
import json
from copy import deepcopy
from .test_agent_loop import h,request,wait,script,frames,call,records
from .test_web_research import HTTP,Search


def test_react_search_read_and_final_citations_are_readonly(h):
 r=h['r'];http=HTTP();provider=Search();r.web.http=http;r.web.search_provider=provider;before=deepcopy(r.projects.read(h['pid']))
 def respond(body,n):
  if n==1:return call('web_search',dict(query='构图',limit=2))
  receipt=json.loads(body['messages'][-1]['content'])
  if n==2:
   assert receipt['tool']=='web_search' and receipt['data']['sources'][0]['evidence']=='search_summary'
   return call('web_read',dict(url=receipt['data']['sources'][0]['url'],limit=1024))
  assert receipt['tool']=='web_read' and receipt['data']['source']['evidence']=='page_text'
  return frames({'content':'# 构图资料\n\n已读取[来源](https://example.com/0)。'})
 requests=script(h,respond);run=r.agent_engine.submit(request(h,'请联网研究构图，只做讨论。',mode='read'))['run'];out=wait(h,run,20)
 assert out['status']=='succeeded',out
 assert {'web_search','web_read'}<={v['function']['name'] for v in requests[0]['tools']}
 assert len(requests)==3 and provider.calls==1 and len(http.calls)==1 and r.projects.read(h['pid'])==before
 assert [c['intent']['name'] for c in records(h,run,'tool_call')]==['web_search','web_read']
 assert len([b for b in records(h,run,'read_basis') if b['snapshot'].get('scope')=='web_configuration'])==1
 assert not records(h,run,'operation_link')


def test_network_tools_are_always_offered_but_chat_does_not_access_network(h):
 r=h['r'];http=HTTP();provider=Search();r.web.http=http;r.web.search_provider=provider;before=deepcopy(r.projects.read(h['pid']))
 requests=script(h,lambda *_:frames({'content':'可以先讨论镜头。'}));run=r.agent_engine.submit(request(h,'先讨论镜头，不用联网'))['run'];assert wait(h,run)['status']=='succeeded'
 assert {'web_search','web_read'}<={v['function']['name'] for v in requests[0]['tools']}
 assert provider.calls==0 and not http.calls and r.projects.read(h['pid'])==before
