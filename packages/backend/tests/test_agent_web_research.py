"""M8-11 web calls retain original identities through stop/reconciliation."""
from copy import deepcopy
from threading import Thread
from time import sleep,monotonic
import pytest
from opendirector_backend.modules.assistant.recovery import Reconciler
from opendirector_backend.modules.assistant.web_tools import WebTools
from .test_web_research import web,runtime
from .test_agent_tools import uid,pending,invoke,records


def start(h,mode='read'):
 r=h['r'];bridge=r.agent_tools;bridge.web=WebTools(bridge,h['service']);s=r.assistant;binding=bridge.registry.binding();session=s.create_session(h['pid'])
 run=s.accept(dict(contractVersion=1,projectId=h['pid'],sessionId=session['sessionId'],requestId=uid(),text='研究公开资料，不修改画布。',references=[],previousRunId=None),model=dict(modelId=uid(),connectionId=uid(),modelRevision=1,providerId='deepseek',modelName='controlled'),tool_catalog=binding,authorization=dict(mode=mode,toolNames=binding['toolNames']),network_snapshot=h['service'].binding())
 h.update(s=s,bridge=bridge,run=s.transition(h['pid'],run['runId'],'running',expected_revision=run['revision']));return h


def test_readonly_run_search_read_paging_and_exact_receipt_replay(web):
 h=start(web);before=deepcopy(h['r'].projects.read(h['pid']));search=invoke(h,'web_search',dict(query='构图',limit=2));assert search['status']=='succeeded',search
 assert search['basisRef'] is None and search['operationId'] is None and search['location'] is None
 read=invoke(h,'web_read',dict(url=search['data']['sources'][0]['url'],limit=100));assert read['status']=='succeeded',read
 more=invoke(h,'web_read',dict(cursor=read['data']['nextCursor'],limit=100));assert more['data']['source']==read['data']['source']
 call=records(h,'tool_call')[1];assert h['bridge'].execute(h['pid'],h['run']['runId'],call['id'])==read
 assert read['data']['requestId']==call['id'] and read['data']['usage']['reads']==1 and len(h['http'].calls)==1
 assert not records(h,'operation_link') and h['r'].projects.read(h['pid'])==before
 bases=records(h,'read_basis');assert len(bases)==1 and bases[0]['snapshot']['scope']=='web_configuration'
 # Read-only authorization cannot use research as authority to create content.
 assert invoke(h,'node_create',dict(kind='text'))['status']=='rejected'


@pytest.mark.parametrize('saved',[True,False])
def test_lost_agent_receipt_reconciles_saved_web_result_without_new_network(web,saved):
 h=start(web);call=pending(h,'web_read',dict(url='https://example.com/article'));pid,rid=h['pid'],h['run']['runId'];s=h['s'];s.dispatch_tool(pid,rid,call['id']);request=h['bridge'].web.request(pid,rid,call['id'],'web_read',dict(url='https://example.com/article'))
 if saved:expected=h['service'].execute(request)
 else:h['service'].store.begin(request,h['service'].binding(),True)
 run=s.store.run if False else h['run'];s.transition(pid,rid,'interrupted',expected_revision=s.query(dict(contractVersion=1,projectId=pid,query='agent.run.get',payload=dict(runId=rid)))['run']['revision'])
 before=len(h['http'].calls);reconciler=Reconciler(s,h['bridge']);out=reconciler.reconcile(pid,rid);reconciler.reconcile(pid,rid)
 assert len(h['http'].calls)==before and out['recovery']['unknown']==0
 recovered=records(h,'tool_call')[0]
 if saved:assert recovered['status']=='succeeded' and recovered['result']['data']==expected['data']
 else:assert recovered['status']=='failed' and recovered['result']['error']['code']=='WEB_REQUEST_UNKNOWN'
 assert not records(h,'operation_link')


def test_pending_stop_and_active_network_stop_never_refetch(web):
 h=start(web);h['http'].delay=10;call=pending(h,'web_read',dict(url='https://example.com/article'));values=[]
 thread=Thread(target=lambda:values.append(h['bridge'].execute(h['pid'],h['run']['runId'],call['id'])));thread.start()
 end=monotonic()+2
 while not h['http'].calls and monotonic()<end:sleep(.01)
 assert h['http'].calls;at=monotonic();h['s'].request_stop(h['pid'],h['run']['runId']);thread.join(2)
 assert not thread.is_alive() and monotonic()-at<.5 and values[0]['status'] in {'failed','not_executed'}
 assert len(h['http'].calls)==1
 assert h['bridge'].execute(h['pid'],h['run']['runId'],call['id'])==values[0] and len(h['http'].calls)==1


def test_forged_host_policy_is_not_silently_rebound(web,monkeypatch):
 h=start(web);binding=deepcopy(h['service'].binding());binding['limits']['searches']+=1
 monkeypatch.setattr(h['service'],'binding',lambda:binding)
 out=invoke(h,'web_search',dict(query='构图'));assert out['error']['code']=='WEB_POLICY_CHANGED' and h['provider'].calls==0
