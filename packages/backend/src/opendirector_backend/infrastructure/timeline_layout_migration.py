"""Backed-up layout-only migration for existing M6 canvases and their history."""
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..modules.projects.records import ProjectView


def migrate_timeline_layout(connection,registry,encode,table):
    raw,cursor=connection.execute('SELECT payload,change_cursor FROM project_header').fetchone()
    state=registry.empty(loads(raw));state['changeCursor']=cursor
    for name,definition in connection.execute('SELECT name,definition FROM collection_manifest'):
        if loads(definition)!=registry.definition(name):raise ContractError('UNSUPPORTED_COLLECTION_VERSION',name)
        state[name]=[loads(row[0]) for row in connection.execute('SELECT payload FROM '+table(name))]
    view=ProjectView(state)
    for i,node in enumerate(state['nodes']):
        if node['kind']!='timeline':continue
        registry.validate_record('nodes',node)
        state['nodes'][i]=registry.normalize_record('nodes',node,view)
    # Current media sizing also applies when opening earlier layout versions.
    for i,node in enumerate(state['nodes']):
        if node['kind'] in {'image','video'}:
            registry.validate_record('nodes',node)
            state['nodes'][i]=registry.normalize_record('nodes',node,view)
    registry.validate(state)
    for node in state['nodes']:
        if node['kind'] in {'timeline','image','video'}:connection.execute('UPDATE records_nodes SET payload=? WHERE id=?',(encode(node),node['id']))
