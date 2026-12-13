"""Atomic compatibility migration; SQL transaction and backups belong to the store."""
from copy import deepcopy
import json

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads

CORE='urn:opendirector:contracts:v1:core#/$defs/'
LEGACY={'text':'Text','image':'Image','video':'Video','audio':'Audio','subject':'Subject','timeline':'Timeline'}


def migrate_nodes(connection,registry,encode,table):
    manifest={name:loads(raw) for name,raw in connection.execute('SELECT name,definition FROM collection_manifest')}
    for name,definition in manifest.items():
        expected=registry.definition(name)
        permitted=[expected]
        if name=='nodes':
            for version in [1,2]:
                old=deepcopy(expected);old['storageVersion']=version
                old['immutableFields']=[f for f in old['immutableFields'] if f!='presentation.initialSize']
                permitted.append(old)
        if definition not in permitted:
            raise ContractError('UNSUPPORTED_COLLECTION_VERSION',name)
    for identity,raw in connection.execute('SELECT id,payload FROM records_nodes').fetchall():
        node=loads(raw)
        if node['schemaVersion']==1 and node['kind'] in LEGACY:
            registry.catalog.validate(CORE+'Legacy'+LEGACY[node['kind']]+'Node',node)
            if node['kind'] in {'text','image','video','audio'}:
                node['schemaVersion']=2
                node['binding']={'role':'text' if node['kind']=='text' else node['binding']['role'],
                                 'generationSpecId':node['binding'].get('generationSpecId')}
                connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(node),identity))
        elif manifest['nodes']['storageVersion']==1 and node['kind'] in {'text','image','video','audio'}:
            raise ContractError('UNSUPPORTED_RECORD_VERSION',identity)
    connection.execute('UPDATE collection_manifest SET definition=? WHERE name=?',
                       (encode(registry.definition('nodes')),'nodes'))
    # Rebuild relationship facts with the new ownership semantics, without rewriting history or receipts.
    header,cursor=connection.execute('SELECT payload,change_cursor FROM project_header').fetchone()
    state=registry.empty(loads(header));state['changeCursor']=cursor
    for name in manifest:
        state[name]=[loads(raw) for raw, in connection.execute('SELECT payload FROM '+table(name))]
    dependencies=registry.validate(state)
    connection.execute('DELETE FROM record_dependencies')
    connection.executemany('INSERT INTO record_dependencies VALUES(?,?,?,?,?,?,?)',
        [(c,i,d.field,d.target_collection,d.target_id,int(d.required),d.usage) for c,i,d in dependencies])
