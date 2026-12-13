"""One write tool over public network import admission and existing Job waits."""
from copy import deepcopy
from uuid import UUID,uuid5
from .submitted_jobs import SubmittedJobs
from .rules import require
from ..web.network import public_url
class NetworkTools(SubmittedJobs):
 def __init__(self,bridge,service):self.bridge,self.ledger,self.service=bridge,bridge.ledger,service
 def envelope(self,pid,rid,cid,args,run):
  require(self.service is not None,'DOWNLOAD_UNAVAILABLE','网络导入尚未装配。');payload={k:deepcopy(v) for k,v in args.items() if k!='wait'};url=public_url(args['url'])
  if not payload.get('sourceRef'):
   with self.ledger.store.transaction() as db:calls=self.ledger._records(db,rid,'tool_call')
   for call in calls:
    if call['status']!='succeeded' or call['intent']['name'] not in {'web_search','web_read'}:continue
    data=call['result']['data']
    rows=data.get('sources',[]) if call['intent']['name']=='web_search' else [data['source']] if data.get('source') else []
    for row in rows:
     if row['url']==url or call['intent']['name']=='web_read' and any(v['url']==url for v in data['links']):
      payload['sourceRef']=dict(snapshotId=data['snapshotId'],sourceId=row['sourceId']);break
    if payload.get('sourceRef'):break
   require(payload.get('sourceRef') is not None or args['url'] in run['input']['text'],'DOWNLOAD_SOURCE_REQUIRED','下载地址需要来自用户明确提供的链接或实际搜索／网页读取来源，不能猜测。')
  payload.update(scopeId=rid,url=url)
  return dict(contractVersion=1,projectId=pid,operationId=str(uuid5(UUID(cid),'public-operation/0')),command='asset.import_url',expectedVersions=[],payload=payload)
 def write(self,pid,rid,cid,run,args):
  with self.ledger.store.transaction() as db:links=[v for v in self.ledger._records(db,rid,'operation_link') if v['callId']==cid]
  command=deepcopy(links[0]['envelope']) if links else self.envelope(pid,rid,cid,args,run);link=self.ledger.prepare_operation(pid,rid,cid,sub_index=0,envelope=command)
  if link['status']!='settled':
   self.ledger.dispatch_operation(pid,rid,link['id'])
   try:receipt=self.bridge.commands.submit(command,origin='agent');self.ledger.settle_operation(pid,rid,link['id'],receipt)
   except Exception:
    self.ledger.mark_operation_unknown(pid,rid,link['id']);return self.bridge._result('asset_import_url','unknown',code='AGENT_RECONCILIATION_REQUIRED',message='下载导入接受结果尚未确认，请核对原操作，不重新创建任务。',operation=command['operationId'])
  else:receipt=link['receipt']
  return self.receipt_result(pid,rid,run,'asset_import_url',command,link,receipt)
 def receipt_result(self,pid,rid,run,name,command,link,receipt):
  if receipt['outcome']=='rejected':return self.bridge._result(name,'rejected',code=receipt['error']['code'],message=receipt['error']['message'],operation=command['operationId'])
  return self.submission_result(pid,rid,run,command,link,receipt)
 def submission_result(self,pid,rid,run,command,link,receipt,*,wait_result=None):
  require(receipt['outcome']=='accepted' and len(receipt['jobIds'])==1,'AGENT_RECORD_MISMATCH','下载导入必须返回唯一正式任务。')
  with self.ledger.store.transaction() as db:call=self.ledger.store.record(db,rid,link['callId'],'tool_call')
  args=self.bridge.registry.arguments('asset_import_url',call['intent']['arguments']);requested=args.get('wait',True);jid=receipt['jobIds'][0];self.ledger.link_job(pid,rid,call['id'],command['operationId'],waiting=requested)
  checkpoints=self.waits(rid,call['id'])
  if wait_result is None and checkpoints and checkpoints[0]['state']!='waiting':wait_result=checkpoints[0]['result']
  task=wait_result['tasks'][0] if wait_result else self.bridge.tasks.views(pid,[jid])[0][0];outputs=[dict(nodeId=o['nodeId'],resultVersionId=o['resultVersionId'],assetId=o['assetId'],title=o['title'] or '网络素材',kind=o['kind'],created=True,currentlyAdopted=o['currentlyAdopted'],nodeExists=o['nodeExists']) for o in task['outputs'] if o['nodeId']]
  data=dict(nodeId=outputs[0]['nodeId'] if outputs else None,jobId=jid,submitted=True,waitingRequested=requested,detailRef=link['id'],outputs=outputs,task=task if wait_result is None else None,waitResult=wait_result)
  return self.bound_submission(run,self.bridge._result('asset_import_url',data=data,operation=command['operationId'],location={k:outputs[0][k] for k in ['nodeId','resultVersionId','assetId']} if outputs else None))
