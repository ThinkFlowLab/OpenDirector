"""Derived geometry is identical for commands, undo and backed-up project reopen."""
import sqlite3
import pytest
from opendirector_backend.infrastructure.project_store import encode
from opendirector_contracts.catalog import loads
from .test_timeline_commands import runtime,make,get,edit,assert_ok,source
from .test_node_content import current,png
from .test_text_generation import imported


def test_tracks_determine_height_and_commands_undo_reopen_keep_origin(runtime):
    r=runtime;pid=r.projects.create('展开轨道')['id'];nid=make(r,pid)
    initial=get(r,pid,nid)['node']['presentation'];assert initial['height']==150
    text=source(r,pid);assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':text['id']},[{'objectType':'node','id':text['id'],'revision':text['revision']}]))
    assert get(r,pid,nid)['node']['presentation']['height']==150 # single subtitle row keeps minimum height
    image=current(r,pid,imported(r,pid,'image',png(160,90),'wide.png')['id'])
    assert_ok(edit(r,pid,nid,{'key':'add','sourceNodeId':image['id']},[{'objectType':'node','id':image['id'],'revision':image['revision']}]))
    assert get(r,pid,nid)['node']['presentation']['height']==182 # visual + subtitle
    for count in range(1,4):
        assert_ok(edit(r,pid,nid,{'key':'track.add'}))
        p=get(r,pid,nid)['node']['presentation']
        assert p['height']==182+32*count
        for key in ['x','y','width','initialSize']:assert p[key]==initial[key]
    last=get(r,pid,nid)['document']['data']['audioTracks'][-1]['id']
    assert_ok(edit(r,pid,nid,{'key':'track.remove','trackId':last}))
    assert get(r,pid,nid)['node']['presentation']['height']==246
    assert_ok(edit(r,pid,nid,{'key':'undo'}))
    assert get(r,pid,nid)['node']['presentation']['height']==278
    state=r.projects.read(pid);r.projects.close(pid)
    assert r.projects.open(pid).snapshot()==state
    assert_ok(edit(r,pid,nid,{'key':'redo'}))
    assert get(r,pid,nid)['node']['presentation']['height']==246


@pytest.mark.parametrize('old_version,old_height,old_initial',[(4,180,180),(5,206,108)])
def test_old_layout_migration_only_reflows_timeline_geometry_and_keeps_backup(runtime,old_version,old_height,old_initial):
    r=runtime;pid=r.projects.create('旧画布')['id'];nid=make(r,pid)
    for _ in range(3):assert_ok(edit(r,pid,nid,{'key':'track.add'}))
    expected=r.projects.read(pid);r.projects.close(pid)
    path=r.projects.store._database(pid)
    with sqlite3.connect(path) as connection:
        n=loads(connection.execute('SELECT payload FROM records_nodes WHERE id=?',(nid,)).fetchone()[0])
        n['presentation']['height']=old_height;n['presentation']['initialSize']['height']=old_initial
        connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(n),nid))
        connection.execute(f'PRAGMA user_version={old_version}')
        ledger=connection.execute('SELECT * FROM operations ORDER BY operation_id').fetchall()
    expected['nodes'][0]['presentation']['initialSize']['height']=old_initial
    assert expected['nodes'][0]['presentation']['height']==184
    reopened=r.projects.open(pid).snapshot();assert reopened==expected
    assert len(list(path.parent.glob(f'backup-v{old_version}-*.sqlite3')))==1
    with sqlite3.connect(path) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0]==r.projects.store.target_version
        assert connection.execute('SELECT * FROM operations ORDER BY operation_id').fetchall()==ledger
    backup=next(path.parent.glob(f'backup-v{old_version}-*.sqlite3'))
    with sqlite3.connect(backup) as connection:
        original=loads(connection.execute('SELECT payload FROM records_nodes WHERE id=?',(nid,)).fetchone()[0])
        assert original['presentation']['height']==old_height
    r.projects.close(pid);assert r.projects.open(pid).snapshot()==reopened
