"""Validation shared by finite change queries and the CLI's streaming observer."""
from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads

SYNC = 'urn:opendirector:contracts:v1:sync#/$defs/'


def validate_batch(catalog, value, project_id, after):
    batch = catalog.validate(SYNC + 'ChangeBatch', value)
    if (batch['projectId'] != project_id or batch['after'] != after
            or batch['floorCursor'] > batch['headCursor'] or batch['cursor'] > batch['headCursor']):
        raise ContractError('CHANGE_RESPONSE_MISMATCH', 'Change response identity or cursor mismatch')
    if batch['status'] == 'ok':
        if (not batch['floorCursor'] <= after <= batch['headCursor']
                or batch['cursor'] != after + len(batch['changes'])
                or any(c['projectId'] != project_id or c['cursor'] != after + i + 1 for i, c in enumerate(batch['changes']))
                or not batch['changes'] and batch['headCursor'] != after):
            raise ContractError('CHANGE_RESPONSE_MISMATCH', 'Change history is not contiguous')
    elif batch['cursor'] != batch['headCursor']:
        raise ContractError('CHANGE_RESPONSE_MISMATCH', 'Reset cursor mismatch')
    return batch


def sse_batches(response, catalog, project_id, after, stop):
    data, event, identity, size = [], '', None, 0
    while not stop.is_set():
        raw = response.readline(8 * 1024 * 1024 + 1)
        if not raw:
            return  # Discard an incomplete final event and resume the last complete cursor.
        size += len(raw)
        if size > 8 * 1024 * 1024:
            raise ContractError('INVALID_CHANGE_STREAM', 'SSE frame is too large')
        line = raw.decode('utf-8').rstrip('\r\n')
        if not line:
            if data:
                if event not in {'changes', 'resync_required'}:
                    raise ContractError('INVALID_CHANGE_STREAM', 'Unknown SSE event')
                value = loads('\n'.join(data))
                catalog.validate(SYNC + 'ChangeBatch', value)
                batch = validate_batch(catalog, value, project_id, value['after'])
                if (event != ('changes' if batch['status'] == 'ok' else 'resync_required')
                        or identity is not None and identity != str(batch['cursor'])):
                    raise ContractError('INVALID_CHANGE_STREAM', 'SSE event identity mismatch')
                if batch['status'] == 'ok' and batch['cursor'] <= after and batch['after'] < after:
                    data, event, identity, size = [], '', None, 0
                    continue
                if batch['after'] != after:
                    raise ContractError('CHANGE_RESPONSE_MISMATCH', 'SSE cursor gap')
                yield batch
                if batch['status'] == 'resync_required':
                    return
                after = batch['cursor']
            data, event, identity, size = [], '', None, 0
        elif not line.startswith(':'):
            field, separator, value = line.partition(':')
            if value.startswith(' '):
                value = value[1:]
            if field == 'data': data.append(value if separator else '')
            elif field == 'event': event = value
            elif field == 'id' and '\0' not in value: identity = value
