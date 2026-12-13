"""Persisted-project repair fixture for recovery isolation tests; no maintenance CLI."""
import argparse
from contextlib import ExitStack
from copy import deepcopy
import fcntl
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile

from opendirector_contracts import ContractCatalog
from opendirector_contracts.catalog import builtin_node_definitions
from opendirector_backend.composition import create_storage_registry
from opendirector_backend.kernel.commands import request_fingerprint
from opendirector_backend.modules.canvas.types import NodeTypeRegistry
from opendirector_backend.modules.jobs.inputs import snapshot_fingerprint
from opendirector_backend.modules.jobs.render_products import video_node_id
from opendirector_backend.infrastructure.project_store import read_operation
from opendirector_connection.discovery import application_paths,ownership_directory


def encoded(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'))




def read_state(db,registry):
    raw,cursor=db.execute('SELECT payload,change_cursor FROM project_header WHERE singleton=1').fetchone()
    state=registry.empty(json.loads(raw));state['changeCursor']=cursor
    for name,definition in db.execute('SELECT name,definition FROM collection_manifest'):
        assert json.loads(definition)==registry.definition(name),name
        state[name]=[json.loads(raw) for raw, in db.execute(f'SELECT payload FROM records_{name} ORDER BY id')]
    identities={r[0]:r[1:] for r in db.execute('SELECT id,collection,last_revision,deleted FROM record_identities')}
    live={r['id']:(d['collection'],r.get('revision'),0) for d in registry.definitions() for r in state[d['collection']]}
    assert all(identities.get(i)==value for i,value in live.items())
    assert all(value[2] or i in live for i,value in identities.items())
    return state


def repair_project(path,registry):
    with sqlite3.connect(path) as db:
        db.execute('PRAGMA foreign_keys=ON');db.execute('BEGIN IMMEDIATE')
        before=read_state(db,registry);state=deepcopy(before);snapshots=set();jobs=0;operations=0
        for row in state['inputSnapshots']:
            config=row['configuration']
            if config['type']=='timeline_render' and 'delivery' not in config:
                config['delivery']='video_node';row['inputFingerprint']=snapshot_fingerprint(row)
                snapshots.add(row['id'])
                db.execute('UPDATE records_inputSnapshots SET payload=? WHERE id=?',(encoded(row),row['id']))
        for row in state['jobs']:
            if row['inputSnapshotId'] in snapshots:
                # Historical completed exports retain their existing products, no new nodes.
                assert row['status']=='succeeded' and 'outputNodeId' not in row,row['id']
                row['outputNodeId']=video_node_id(row['id'],'timeline_render');jobs+=1
                db.execute('UPDATE records_jobs SET payload=? WHERE id=?',(encoded(row),row['id']))
        for oid,raw in db.execute('SELECT operation_id,payload FROM operations').fetchall():
            row=json.loads(raw);command=row['request']
            if command['command']=='timeline.render' and 'delivery' not in command['payload']:
                command['payload']['delivery']='video_node'
                row['requestFingerprint']=request_fingerprint(command);operations+=1
                db.execute('UPDATE operations SET request_fingerprint=?,payload=? WHERE operation_id=?',
                           (row['requestFingerprint'],encoded(row),oid))
        dependencies=registry.validate(state)
        assert all(before[k]==state[k] for k in before if k not in {'inputSnapshots','jobs'})
        if snapshots:
            db.execute('DELETE FROM record_dependencies')
            db.executemany('INSERT INTO record_dependencies VALUES(?,?,?,?,?,?,?)',
                [(c,i,d.field,d.target_collection,d.target_id,int(d.required),d.usage) for c,i,d in dependencies])
        assert read_state(db,registry)==state
        for oid, in db.execute('SELECT operation_id FROM operations').fetchall():
            row=read_operation(db,registry.catalog,oid)
            assert request_fingerprint(row['request'])==row['requestFingerprint'],oid
        assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
        return dict(projectId=state['project']['id'],snapshots=len(snapshots),jobs=jobs,operations=operations)






