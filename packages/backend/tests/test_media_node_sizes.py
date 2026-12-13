"""Forecasts never replace actual media, even after parameter/history changes."""
from copy import deepcopy
from math import isclose
from uuid import uuid4

from .test_text_generation import runtime
from .test_image_generation import configure,save
from .test_references import create
from opendirector_backend.infrastructure.media_probe import display_dimensions


def test_blank_parameters_normalize_without_moving_or_adopting_content(runtime):
    r=runtime;model=configure(r);pid=r.projects.create('Size hints')['id'];node=create(r,pid,'image')
    assert isclose(node['presentation']['width'],409.6)
    out=save(r,pid,node,model,aspect_ratio='16:9',area='2K')
    assert out['outcome']=='applied',out.get('error')
    current=next(n for n in r.projects.read(pid)['nodes'] if n['id']==node['id'])
    assert isclose(current['presentation']['width'],2720*.4)
    assert isclose(current['presentation']['height'],1536*.4)
    assert current['presentation']['x']==node['presentation']['x'] and current['currentResultVersionId'] is None
    catalog=r.generation.catalog_for(r.projects.read(pid),current)
    hints=catalog['items'][0]['capabilities'][0]['outputSizing']
    assert any(h['selection']==['16:9','2K'] and h['width']==2720 for h in hints['presets'])
    r.projects.close_all();assert r.projects.read(pid)['nodes'][0]==current


def test_rotation_and_non_square_pixels_preserve_absolute_display_dimensions():
    stream={'width':720,'height':576,'sample_aspect_ratio':'16:15','side_data_list':[{'rotation':90}]}
    assert display_dimensions(stream)=={'width':576,'height':768}


def test_existing_result_ignores_next_generation_parameters(runtime):
    from .test_image_generation import setup,transport
    from .test_text_generation import launch
    r=runtime;pid,node,model=setup(r);transport(r,[],[])
    final,_,_=launch(r,pid,node)
    assert final['task']['job']['status']=='succeeded'
    node=next(n for n in r.projects.read(pid)['nodes'] if n['id']==node['id'])
    out=save(r,pid,node,model,aspect_ratio='9:16',area='4K')
    assert out['outcome']=='applied',out.get('error')
    current=next(n for n in r.projects.read(pid)['nodes'] if n['id']==node['id'])
    assert current['presentation']==node['presentation']
    assert current['currentResultVersionId']==node['currentResultVersionId']


def test_current_canvas_upgrade_changes_frames_only_and_keeps_backup(runtime):
    import sqlite3
    from opendirector_backend.infrastructure.project_store import encode
    from .test_node_sizing import fixture
    r=runtime;expected=fixture(r);pid=expected['project']['id'];r.projects.close_all()
    path=r.projects.store._database(pid)
    with sqlite3.connect(path) as connection:
        for node in expected['nodes']:
            if node['kind'] not in {'image','video'}:continue
            old=deepcopy(node);old['presentation'].update(width=1600/3,height=300)
            connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(old),old['id']))
        connection.execute('PRAGMA user_version=6')
        ledger=connection.execute('SELECT * FROM operations ORDER BY operation_id').fetchall()
    with sqlite3.connect(path) as connection:before=list(connection.iterdump())
    assert r.projects.open(pid).snapshot()==expected
    backups=list(path.parent.glob('backup-v6-*.sqlite3'));assert len(backups)==1
    with sqlite3.connect(backups[0]) as backup:
        assert list(backup.iterdump())==before
        assert backup.execute('PRAGMA user_version').fetchone()[0]==6
    with sqlite3.connect(path) as connection:
        assert connection.execute('SELECT * FROM operations ORDER BY operation_id').fetchall()==ledger
