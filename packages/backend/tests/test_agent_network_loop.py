import json
from .test_agent_loop import h,request,wait,script,frames,call,records
from .test_network_import import Transfer,png

def test_sdk_import_waits_for_file_then_uses_real_node_for_timeline(h):
 r=h['r'];url='https://example.com/image.png';fake=Transfer(png());r.downloads.http=fake;r.jobs.start()
 def respond(body,n):
  if n==1:return call('asset_import_url',dict(url=url,title='网络参考图'))
  receipt=json.loads(body['messages'][-1]['content']);assert receipt['tool']=='asset_import_url' and receipt['data']['outputs'][0]['nodeId']
  return frames({'content':'图片已下载并作为素材节点加入画布。'})
 seen=script(h,respond);run=r.agent_engine.submit(request(h,'请下载图片到画布 '+url))['run'];out=wait(h,run,20);assert out['status']=='succeeded',out
 assert len(seen)==2 and fake.calls==1 and len(r.projects.read(h['pid'])['nodes'])==1 and out['usage']['jobs']==0
 assert len(records(h,run,'job_wait'))==1 and records(h,run,'job_wait')[0]['result']['outcome']=='completed'
