"""Cache correctness and consistent public deltas, including failure boundaries."""
from copy import deepcopy
import json
import sqlite3
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from .test_project_queries import runtime,create,rename,snapshot


def command(r,pid,key,payload,versions=()):
    return r.commands.submit({'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),
        'command':key,'payload':payload,'expectedVersions':list(versions)})


def delta(r,pid,after):
    return r.queries.execute({'contractVersion':1,'projectId':pid,'query':'project.delta','payload':{'after':after}})


def apply(state,value):
    result=deepcopy(state)
    for key,rows in value['patch'].items():
        if isinstance(rows,list):
            updates={r['id']:r for r in rows};removed={r['id'] for r in value['removed'] if r['collection']==key}
            result[key]=[updates.pop(r['id'],r) for r in result[key] if r['id'] not in removed]+list(updates.values())
        else:result[key]=rows
    return result


def test_cached_open_state_is_detached_and_only_revalidated_after_commit_or_external_change(runtime,monkeypatch):
    r=runtime;_,out=create(r);pid=out['projectId'];session=r.projects.open(pid)
    original=r.projects.store._read;reads=[]
    def counted(*args,**kwargs):reads.append(1);return original(*args,**kwargs)
    monkeypatch.setattr(r.projects.store,'_read',counted)
    first=r.projects.read(pid);first['project']['name']='client mutation';first['nodes'].append({})
    assert r.projects.read(pid)['project']['name']=='同步工程'
    assert r.projects.read(pid)['nodes']==[] and reads==[]
    rename(r,pid,'committed');assert r.projects.read(pid)['project']['name']=='committed';assert reads
    reads.clear()
    with pytest.raises(RuntimeError):
        with session.transaction() as tx:
            tx.rename('rolled back',2);raise RuntimeError('fault')
    assert r.projects.read(pid)['project']['name']=='committed'
    # Read-only cache cannot mask a raw write from the same connection or another process.
    with sqlite3.connect(r.projects.store._database(pid)) as other:
        other.execute("UPDATE project_header SET payload=json_set(payload,'$.name','external')")
    assert r.projects.read(pid)['project']['name']=='external'
    session.connection.execute("UPDATE project_header SET payload=json_set(payload,'$.name','same connection')")
    assert r.projects.read(pid)['project']['name']=='same connection'
    session.connection.execute("UPDATE project_header SET payload=json_set(payload,'$.schemaVersion',999)")
    with pytest.raises(ContractError):r.projects.read(pid)


def test_delta_roundtrip_created_updated_removed_and_unchanged_is_read_only(runtime):
    r=runtime;_,out=create(r);pid=out['projectId'];first=snapshot(r,pid)
    created=command(r,pid,'node.create',{'kind':'text','position':{'x':0,'y':0}})
    nid=created['location']['nodeId'];value=delta(r,pid,first['changeCursor'])
    assert value['status']=='ok' and len(value['patch']['nodes'])==1
    assert apply(first,value)==snapshot(r,pid)
    state=snapshot(r,pid);n=state['nodes'][0]
    command(r,pid,'canvas.layout',{'nodes':[{'nodeId':nid,'x':120,'y':40}],'groups':[]},
        [{'objectType':'node','id':nid,'revision':n['revision']}])
    moved=delta(r,pid,state['changeCursor']);assert apply(state,moved)==snapshot(r,pid)
    before=snapshot(r,pid)
    check=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'nodes.delete_preview','payload':{'nodeIds':[nid]}})['impact']
    command(r,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':check['impactFingerprint']},check['expectedVersions'])
    removed=delta(r,pid,before['changeCursor']);assert {'collection':'nodes','id':nid} in removed['removed']
    assert apply(before,removed)==snapshot(r,pid)
    state=snapshot(r,pid);r.projects.close_all();path=r.projects.store._database(pid);raw=path.read_bytes()
    same=delta(r,pid,state['changeCursor']);assert same['status']=='ok' and apply(state,same)==state
    assert path.read_bytes()==raw and r.projects.open_ids()==[]


def test_delta_gap_cursor_ahead_and_racing_commit_require_full_read(runtime,monkeypatch):
    r=runtime;_,out=create(r);pid=out['projectId'];r.projects.store.change_retention=1
    for _ in range(3):rename(r,pid)
    for cursor in [0,100]:
        value=delta(r,pid,cursor);assert value['status']=='resync_required' and value['patch'] is None
    state=snapshot(r,pid);original=r.projects.changes
    def racing(*args,**kwargs):
        rename(r,pid);return original(*args,**kwargs)
    monkeypatch.setattr(r.projects,'changes',racing)
    assert delta(r,pid,state['changeCursor'])['status']=='resync_required'


def test_group_membership_guard_closes_read_submit_race(runtime):
    r=runtime;_,out=create(r);pid=out['projectId']
    nid=command(r,pid,'node.create',{'kind':'text','position':{'x':0,'y':0}})['location']['nodeId']
    n=r.projects.read(pid)['nodes'][0]
    command(r,pid,'group.create',{'title':'组','position':{'x':0,'y':0},'parentGroupId':None,'nodeIds':[nid]},
        [{'objectType':'node','id':nid,'revision':n['revision']}])
    state=r.projects.read(pid);g=state['groups'][0];n=state['nodes'][0]
    command(r,pid,'node.set_group',{'nodeId':nid,'groupId':None},[{'objectType':'node','id':nid,'revision':n['revision']}])
    moved=command(r,pid,'canvas.layout',{'nodes':[],'groups':[{'groupId':g['id'],'x':300,'y':200}],
        'groupContexts':[{'groupId':g['id'],'nodeIds':[nid],'childGroupIds':[]}]},
        [{'objectType':'group','id':g['id'],'revision':g['revision']}])
    assert moved['outcome']=='rejected' and moved['error']['code']=='VERSION_CONFLICT'
    assert r.projects.read(pid)['groups'][0]['position']==g['position']


def test_cached_state_does_not_hide_removed_database(runtime):
    r=runtime;_,out=create(r);pid=out['projectId'];r.projects.open(pid);r.projects.read(pid)
    r.projects.store._database(pid).unlink()
    with pytest.raises(ContractError,match='PROJECT_NOT_FOUND'):r.projects.read(pid)


def test_idle_scheduler_ticks_do_not_repeatedly_list_and_read_projects(runtime,monkeypatch):
    r=runtime;create(r);calls=[];original=r.projects.list_projects
    def listing():calls.append(1);return original()
    monkeypatch.setattr(r.projects,'list_projects',listing)
    for _ in range(40):assert r.jobs._candidates()==[]
    assert len(calls)==1
    r.projects.close_all()
    monkeypatch.setattr(r.projects,'read',lambda _pid:pytest.fail('An idle compensation scan read a full project'))
    r.jobs._next_scan=0
    assert r.jobs._candidates()==[] and len(calls)==2


def test_discovery_headers_are_read_only_and_reject_sql_paths(runtime):
    r=runtime;_,out=create(r);pid=out['projectId']
    command(r,pid,'node.create',{'kind':'text','position':{'x':0,'y':0}})
    before=r.projects.read(pid);r.projects.close_all();path=r.projects.store._database(pid);raw=path.read_bytes()
    headers=r.projects.store.record_headers(pid,'nodes',['kind','locked'])
    assert headers==[{'id':before['nodes'][0]['id'],'revision':before['nodes'][0]['revision'],'kind':'text','locked':0}]
    assert r.projects.open_ids()==[] and path.read_bytes()==raw
    with pytest.raises(ContractError,match='INVALID_ARGUMENT'):r.projects.store.record_headers(pid,'nodes',["kind') FROM records_nodes --"])
