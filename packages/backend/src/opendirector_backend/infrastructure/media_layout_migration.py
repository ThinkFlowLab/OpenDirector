"""Explicit backed-up upgrade of current node frames; media/history stay intact."""
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..modules.projects.records import ProjectView


def migrate_media_layout(connection,registry,encode,table):
    raw,cursor=connection.execute('SELECT payload,change_cursor FROM project_header').fetchone()
    state=registry.empty(loads(raw));state['changeCursor']=cursor
    for name,definition in connection.execute('SELECT name,definition FROM collection_manifest'):
        if loads(definition)!=registry.definition(name):raise ContractError('UNSUPPORTED_COLLECTION_VERSION',name)
        state[name]=[loads(row[0]) for row in connection.execute('SELECT payload FROM '+table(name)+' ORDER BY id')]
    for node in state['nodes']:registry.validate_record('nodes',node)
    view=ProjectView(state)
    state['nodes']=[registry.normalize_record('nodes',node,view) if node['kind'] in {'image','video'} else node for node in state['nodes']]
    registry.validate(state)
    for node in state['nodes']:
        if node['kind'] in {'image','video'}:
            connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(node),node['id']))
