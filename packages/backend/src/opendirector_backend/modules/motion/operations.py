"""Contract-owned instruction signatures and scalar animation vocabulary.

Both hosts read the same packaged catalog. Runtime target relations and geometry
bounds still belong to the semantic compiler, not to these structural proofs.
"""
from opendirector_contracts import ContractCatalog

SCHEMA = 'urn:opendirector:contracts:v1:motion#/$defs/'
_catalog = ContractCatalog.shared_builtin()
_calls = _catalog.schema(SCHEMA + 'AuthorCall')['oneOf']
FIELDS = {v['properties']['op']['const']: tuple(v['x-runtime-fields']) for v in _calls}
DEFAULTS = {v['properties']['op']['const']: {k: p['default'] for k, p in v['properties'].items() if 'default' in p}
            for v in _calls}
METHODS = {**{op: len(fields) + 1 for op, fields in FIELDS.items()}, 'background': 1, 'link': 7}
RANGES = {k: tuple(v) for k, v in _catalog.schema(SCHEMA + 'TweenProperty')['x-ranges'].items()}
EASES = frozenset(_catalog.schema(SCHEMA + 'TweenEase')['enum'])
SPATIAL_RANGES = {k: tuple(v) for k, v in _catalog.schema(SCHEMA + 'SpatialProperty')['x-ranges'].items()}
VECTOR_PROPERTIES = frozenset(_catalog.schema(SCHEMA + 'SpatialProperty')['x-vector-properties'])
SPATIAL_EASES = frozenset(_catalog.schema(SCHEMA + 'SpatialEase')['enum'])
MAX_CALLS = _catalog.schema(SCHEMA + 'CompiledProgram')['properties']['calls']['maxItems']
CALL_SCHEMAS = {v['properties']['op']['const']: SCHEMA + f'AuthorCall/oneOf/{i}' for i, v in enumerate(_calls)}


def check_arguments(op, args, index, catalog):
    """Explain shape errors in runtime arguments using the author's vocabulary."""
    from opendirector_contracts import ContractError
    if op not in FIELDS:
        return
    fields = FIELDS[op]
    value = dict(op=op, **dict(zip(fields, args[1:], strict=True)))
    try:
        catalog.validate_cached(CALL_SCHEMAS[op], value)
    except ContractError:
        first = catalog.errors(CALL_SCHEMAS[op], value, limit=1)[0]
        parts = first.path.split('/')[1:]
        field = parts[0] if parts else ''
        path = f'/source/calls/{index}'
        if field in fields:
            path += '/args/' + str(fields.index(field) + 1)
            if len(parts) > 1:
                path += '/' + '/'.join(parts[1:])
        error = ContractError('MOTION_SOURCE_ARGUMENT', f'{op}.{field}: {first.message}'[:2048], path)
        error.details = {**getattr(first, 'details', {}), 'layerId': args[0], 'field': first.path.lstrip('/')[:256]}
        raise error from None
