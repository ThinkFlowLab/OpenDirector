"""Real CLI processes and HTTP host, using the same library and project commands."""
import json
from uuid import uuid4

from .test_cli_commands import host, run
from opendirector_cli.client import LocalClient


def test_cli_library_pages_exact_copy_save_replay_update_delete_and_restart(host):
    _,page=run('motion-library','list','--source','builtin','--limit','1')
    assert page['total']==2 and len(page['items'])==1 and page['nextCursor']
    _,second=run('motion-library','list','--source','builtin','--after',json.dumps(page['nextCursor']))
    assert len(second['items'])==1 and second['items'][0]['libraryId']!=page['items'][0]['libraryId']
    item=page['items'][0]
    _,original=run('motion-library','show',item['libraryId'],'--version','1')
    _,created=run('project','create','--name','动效库 CLI 验收');pid=created['projectId'];op=str(uuid4())
    args=('motion-library','add',item['libraryId'],'--version','1','--project',pid,'--operation-id',op)
    _,added=run(*args);_,again=run(*args);assert added==again
    client=LocalClient();state=client.snapshot(pid);nid=added['location']['nodeId']
    assert len(state['nodes'])==1 and len(state['resultVersions'])==1
    value=client.query(dict(contractVersion=1,projectId=pid,query='motion.get',payload=dict(nodeId=nid)))
    assert value['bundle']==original['bundle']
    node=state['nodes'][0]
    request=dict(contractVersion=1,operationId=str(uuid4()),projectId=pid,nodeId=nid,
                 resultVersionId=node['currentResultVersionId'],selectionRevision=node['selectionRevision'],
                 name='CLI 保存的动效',description='独立库内容',libraryId=None,expectedVersion=None)
    _,saved=run('motion-library','save','--file','-',input=json.dumps(request));_,replay=run('motion-library','save','--file','-',input=json.dumps(request))
    assert saved==replay and saved['item']['version']==1
    _,check=run('motion-library','check-name',request['name']);assert check['match']==saved['item']
    update={**request,'operationId':str(uuid4()),'libraryId':saved['item']['libraryId'],'expectedVersion':1,'description':'更新'}
    _,new=run('motion-library','save','--file','-',input=json.dumps(update));assert new['item']['version']==2
    host.stop(timeout=20);host.start(timeout=25)
    _,old=run('motion-library','show',saved['item']['libraryId'],'--version','1');assert old['item']==saved['item']
    args=('motion-library','delete',saved['item']['libraryId'],'--expected-version','2','--operation-id',str(uuid4()))
    _,deleted=run(*args);_,replay=run(*args);assert replay==deleted
    _,rest=run('motion-library','list','--source','user');assert rest['items']==[]
    assert len(LocalClient().snapshot(pid)['nodes'])==1
    run('motion-library','show',saved['item']['libraryId'],'--version','1',code=3)
    _,refused=run('motion-library','add',saved['item']['libraryId'],'--version','2','--project',pid,code=3)
    assert refused['outcome']=='rejected' and refused['error']['code']=='MOTION_LIBRARY_NOT_FOUND'
