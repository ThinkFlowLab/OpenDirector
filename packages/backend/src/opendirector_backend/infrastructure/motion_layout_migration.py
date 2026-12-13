"""Backed-up motion configuration/layout upgrade; immutable content is retained."""
from copy import deepcopy
from math import isclose

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..modules.projects.records import ProjectView
from ..modules.motion.parameters import DEFAULTS, KEY


def migrate_motion_layout(connection, registry, encode, table):
    legacy = connection.execute("SELECT payload FROM records_editorDocuments").fetchall()
    if any((d := loads(row[0])).get('kind') == 'motion' and 'baseResultVersionId' not in d['data'] for row in legacy):
        from .motion_working_migration import migrate_motion_working
        migrate_motion_working(connection, registry, encode, table, reindex=False)
    raw, cursor = connection.execute('SELECT payload,change_cursor FROM project_header').fetchone()
    state = registry.empty(loads(raw)); state['changeCursor'] = cursor
    for name, definition in connection.execute('SELECT name,definition FROM collection_manifest'):
        if loads(definition) != registry.definition(name):
            raise ContractError('UNSUPPORTED_COLLECTION_VERSION', name)
        state[name] = [loads(row[0]) for row in connection.execute('SELECT payload FROM ' + table(name))]
    for node in state['nodes']:
        registry.validate_record('nodes', node)
        if node['kind'] == 'motion':
            presentation = node['presentation']; initial = presentation['initialSize']
            if not all(isclose(presentation[key], initial[key], rel_tol=1e-10, abs_tol=1e-8) for key in ('width', 'height')):
                raise ContractError('MOTION_LEGACY_SIZE', '旧动效节点的固定尺寸不一致，升级已取消。')
    upgraded = []
    for spec in state['generationSpecs']:
        registry.validate_record('generationSpecs', spec)
        if spec['kind'] == 'motion' and spec['modelBinding'] is None and (spec['parameterSchemaKey'] is not None or spec['parameters']):
            raise ContractError('MOTION_LEGACY_CONFIG', '旧动效节点的未绑定参数无效，升级已取消。')
        if spec['kind'] == 'motion' and spec['modelBinding'] and spec['parameterSchemaKey'] is None and not spec['parameters']:
            spec.update(parameterSchemaKey=KEY, parameters=deepcopy(DEFAULTS))
            upgraded.append(spec)
    view = ProjectView(state)
    state['nodes'] = [registry.normalize_record('nodes', n, view) if n['kind'] == 'motion' else n for n in state['nodes']]
    registry.validate(state)
    for spec in upgraded:
        connection.execute('UPDATE records_generationSpecs SET payload=? WHERE id=?', (encode(spec), spec['id']))
    for node in state['nodes']:
        if node['kind'] == 'motion':
            connection.execute('UPDATE records_nodes SET payload=? WHERE id=?', (encode(node), node['id']))
