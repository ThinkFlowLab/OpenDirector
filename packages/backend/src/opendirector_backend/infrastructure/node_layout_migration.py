"""Backed-up store migration: retain body origins and text layouts, normalize registered fixed sizes."""
from copy import deepcopy
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..modules.projects.records import ProjectView


def migrate_node_layout(connection,registry,encode,table):
    raw,cursor=connection.execute('SELECT payload,change_cursor FROM project_header').fetchone()
    state=registry.empty(loads(raw));state['changeCursor']=cursor
    for name,definition in connection.execute('SELECT name,definition FROM collection_manifest'):
        expected=registry.definition(name);permitted=[expected]
        if name=='nodes':
            legacy=deepcopy(expected);legacy.update(storageVersion=2,immutableFields=['kind']);permitted.append(legacy)
        if loads(definition) not in permitted:raise ContractError('UNSUPPORTED_COLLECTION_VERSION',name)
        state[name]=[loads(row[0]) for row in connection.execute('SELECT payload FROM '+table(name))]
    # Validate legacy facts first; normalization must never hide an invalid record.
    for node in state['nodes']:registry.validate_record('nodes',node)
    view=ProjectView(state)
    state['nodes']=[registry.normalize_record('nodes',node,view) for node in state['nodes']]
    registry.validate(state)
    for node in state['nodes']:
        connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(node),node['id']))
    connection.execute('UPDATE collection_manifest SET definition=? WHERE name=?',(encode(registry.definition('nodes')),'nodes'))
