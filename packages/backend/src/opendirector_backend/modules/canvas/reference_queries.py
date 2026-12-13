"""Read-only reference resolution and evidence-based state projections."""
from copy import deepcopy

from opendirector_contracts import ContractError
from .references import connection_issue, incoming, owned_spec, target_issue


def find(state, collection, identity):
    value = next((r for r in state[collection] if r['id'] == identity), None)
    if value is None:
        raise ContractError('NOT_FOUND', '对象不存在于当前工程。')
    return value


def fact(source_id, role, order, asset, result_id):
    return {'sourceNodeId': source_id, 'role': role, 'order': order,
            'asset': deepcopy(asset), 'resultVersionId': result_id}


def semantic(value):
    return (value['sourceNodeId'], value['role'], value['asset'])


class Resolver:
    def __init__(self, state, publication):
        self.state, self.publication = state, publication
        self.nodes = {n['id']: n for n in state['nodes']}
        self.results = {r['id']: r for r in state['resultVersions']}
        self.assets = {a['id']: a for a in state['assets']}
        self.checked = {}

    def source(self, reference):
        node = self.nodes.get(reference['sourceNodeId'])
        result = self.results.get(node['currentResultVersionId']) if node else None
        if result is None:
            return None, 'INPUT_NOT_READY'
        asset = self.assets.get(result['asset']['assetId'])
        if asset is None:
            return None, 'REFERENCE_UNAVAILABLE'
        identity = asset['id']
        if identity not in self.checked:
            issue = None
            from ..assets.lifecycle import deletion_map
            if identity in deletion_map(self.state):
                value=fact(node['id'], reference['role'], reference['order'], result['asset'], result['id'])
                return value,'REFERENCE_ASSET_DELETED'
            try:
                if self.publication is None:
                    issue = 'REFERENCE_UNAVAILABLE'
                else:
                    content = self.publication.open_content(self.state['project']['id'], identity)
                    try:
                        if content.fingerprint != result['asset']['fingerprint']:
                            issue = 'REFERENCE_UNAVAILABLE'
                        elif asset['kind'] == 'text' and not content.handle.read().decode('utf-8-sig').strip():
                            issue = 'INPUT_NOT_READY'
                    finally:
                        content.close()
            except ContractError as error:
                if error.code not in {'ASSET_FILE_MISSING', 'ASSET_FILE_CORRUPT', 'INVALID_ASSET_PATH', 'ASSET_NOT_FOUND','ASSET_DELETED'}:
                    raise
                issue = 'REFERENCE_ASSET_DELETED' if error.code=='ASSET_DELETED' else 'REFERENCE_UNAVAILABLE'
            except (OSError, UnicodeError):
                issue = 'REFERENCE_UNAVAILABLE'
            self.checked[identity] = issue
        value = fact(node['id'], reference['role'], reference['order'], result['asset'], result['id'])
        return value, self.checked[identity]

    def evidence(self, result):
        """Only an attributable generation snapshot can establish a solid line."""
        snapshot = next((s for s in self.state['inputSnapshots'] if s['id'] == result['inputSnapshotId']), None)
        job = next((j for j in self.state['jobs'] if j['id'] == result['jobId']), None)
        if not snapshot or not job:
            return None
        if (snapshot['jobKind'] != 'generation' or job['kind'] != 'generation' or snapshot['configuration']['type'] != 'generation'
                or snapshot['targetNode']['nodeId'] != result['nodeId']
                or snapshot['configuration']['spec']['ownerNodeId'] != result['nodeId']
                or snapshot['configuration']['spec']['kind'] != snapshot['targetNode']['kind']
                or job['operationId'] != snapshot['operationId']
                or job['inputSnapshotId'] != snapshot['id'] or job['targetNodeId'] != result['nodeId']):
            return None
        if not any(o['resultVersionId'] == result['id'] and o['asset'] == result['asset']
                   and o['outputIndex'] == result['outputIndex'] for o in job['outputs']):
            return None
        tokens = {p['referenceId'] for p in snapshot['configuration']['spec']['promptParts'] if p['type'] == 'reference'}
        if not tokens.issubset({i['referenceId'] for i in snapshot['resolvedInputs']}):
            return None
        return snapshot['resolvedInputs']

    def generation_origin(self,result):
        """Same-node local edits retain the attributable generation ancestry.

        A source media input is not a prompt reference. Cross-node frame extraction
        cannot inherit its video's generation references into a new image node.
        """
        seen=set()
        while result and result['kind']=='edited':
            if result['id'] in seen:return None
            seen.add(result['id'])
            snapshot=next((s for s in self.state['inputSnapshots'] if s['id']==result['inputSnapshotId']),None)
            job=next((j for j in self.state['jobs'] if j['id']==result['jobId']),None)
            parent=self.results.get(result['sourceResultVersionId'])
            config=snapshot['configuration'] if snapshot else {}
            if (not parent or parent['nodeId']!=result['nodeId'] or parent['asset']['kind']!=result['asset']['kind']
                    or not snapshot or not job or job['kind']!='media_edit' or job['targetNodeId']!=result['nodeId']
                    or job['inputSnapshotId']!=snapshot['id'] or job['operationId']!=snapshot['operationId']
                    or config.get('type')!='media_edit' or config.get('operation',{}).get('key') not in {'image.transform','media.trim'}
                    or config.get('sourceResultVersionId')!=parent['id']
                    or snapshot['targetNode']['nodeId']!=result['nodeId']
                    or not any(row['sourceTrace']['resultVersionId']==parent['id'] and row['asset']==parent['asset'] for row in snapshot['resolvedInputs'])
                    or not any(o['resultVersionId']==result['id'] and o['asset']==result['asset'] and o['outputIndex']==result['outputIndex'] for o in job['outputs'])):
                return None
            result=parent
        return result if result and result['kind']=='generated' else None

    def status(self, reference, target):
        value = {'reference': reference, 'targetNodeId': target['id'], 'currentInput': None, 'usedInput': None}
        current, issue = self.source(reference)
        value['currentInput'] = current
        result = self.results.get(target['currentResultVersionId'])
        origin=self.generation_origin(result)
        proof=self.evidence(origin) if origin else None
        if proof is not None:
            # Prefer semantic identity over historical reference IDs: remove/add and
            # history selection can restore an identical input without regeneration.
            candidates = [i for i in proof if i['sourceTrace']['nodeId'] == reference['sourceNodeId']
                          and i['role'] == reference['role']]
            used = next((i for i in candidates if i['referenceId'] == reference['id']), None)
            used = used or (candidates[0] if candidates else None)
            if used:
                value['usedInput'] = fact(used['sourceTrace']['nodeId'], used['role'], used['order'],
                                          used['asset'], used['sourceTrace']['resultVersionId'])
        if issue:
            value.update(state='unavailable', reason=issue)
        elif result is None:
            value.update(state='pending', reason='NOT_USED')
        elif origin is None:
            value.update(state='pending', reason='NO_GENERATION_EVIDENCE')
        elif proof is None:
            value.update(state='unknown', reason='GENERATION_EVIDENCE_UNAVAILABLE')
        elif value['usedInput'] is None:
            value.update(state='pending', reason='NOT_USED')
        elif semantic(current) == semantic(value['usedInput']):
            value.update(state='matched', reason='INPUT_MATCHED')
        else:
            value.update(state='stale', reason='INPUT_CHANGED')
        return value


def statuses(state, payload, publication):
    if 'referenceId' in payload:
        reference = find(state, 'references', payload['referenceId'])
        spec = find(state, 'generationSpecs', reference['targetSpecId'])
        target = find(state, 'nodes', spec['ownerNodeId'])
        refs = [reference]
    else:
        target = find(state, 'nodes', payload['targetNodeId'])
        spec = owned_spec(state, target)
        refs = incoming(state, spec)
    resolver = Resolver(state, publication)
    return {'targetNodeId': target['id'], 'specId': spec['id'] if spec else None,
            'currentResultVersionId': target['currentResultVersionId'],
            'items': [resolver.status(r, target) for r in refs]}


def candidates(state, payload, types):
    anchor = find(state, 'nodes', payload['anchorNodeId'])
    upstream = payload['direction'] == 'upstream'
    anchor_refs = incoming(state, owned_spec(state, anchor))

    def issue(kind, node=None):
        source_kind, target_kind = (kind, anchor['kind']) if upstream else (anchor['kind'], kind)
        target = anchor if upstream else node
        refs = anchor_refs if upstream else incoming(state, owned_spec(state, node)) if node else []
        source_id = node['id'] if upstream and node else anchor['id'] if not upstream and node else None
        reason=connection_issue(types, source_kind, target_kind, target=target, references=refs, source_id=source_id)
        if reason:return reason
        if target_kind=='timeline':
            source=node if upstream else anchor
            if source is None or not source['currentResultVersionId']:return 'INPUT_NOT_READY'
            result=find(state,'resultVersions',source['currentResultVersionId'])
            if any(x['assetId']==result['asset']['assetId'] for x in state['assetDeletions']):return 'REFERENCE_ASSET_DELETED'
        return None

    kinds = types.definitions()
    if payload.get('prospectiveKind'):
        kinds = [types.get(payload['prospectiveKind'])]
    type_rows = []
    for profile in kinds:
        reason = issue(profile['kind'])
        if profile.get('initialBinding') is None and not profile.get('createCommand'):
            reason = 'CAPABILITY_UNAVAILABLE'
        type_rows.append({'kind': profile['kind'], 'allowed': reason is None, 'reason': reason})
    nodes = ([find(state, 'nodes', identity) for identity in payload['candidateNodeIds']]
             if 'candidateNodeIds' in payload else sorted(state['nodes'], key=lambda n: (n['createdAt'], n['id'])))
    rows = []
    for node in nodes:
        reason = issue(node['kind'], node)
        rows.append({'nodeId': node['id'], 'kind': node['kind'], 'allowed': reason is None, 'reason': reason,
                     'hasCurrentResult': node['currentResultVersionId'] is not None})
    return {'anchorNodeId': anchor['id'], 'direction': payload['direction'], 'typeCandidates': type_rows, 'nodeCandidates': rows}


def preflight(state, payload, publication):
    node = find(state, 'nodes', payload['nodeId'])
    spec = owned_spec(state, node)
    resolver = Resolver(state, publication)
    issues, resolved = [], []
    ready = True
    for reference in incoming(state, spec):
        current, issue = resolver.source(reference)
        if issue:
            ready = False
            issues.append({'code': issue, 'nodeId': reference['sourceNodeId'], 'referenceId': reference['id']})
        else:
            resolved.append({'referenceId': reference['id'], **current})
    issue = target_issue(node)
    if issue:
        issues.append({'code': issue, 'nodeId': node['id'], 'referenceId': None})
    if spec is None:
        issues.append({'code': 'GENERATION_SPEC_MISSING', 'nodeId': node['id'], 'referenceId': None})
    elif spec['modelBinding'] is None:
        issues.append({'code': 'MODEL_NOT_CONFIGURED', 'nodeId': node['id'], 'referenceId': None})
    issues.append({'code': 'EXECUTION_NOT_IMPLEMENTED', 'nodeId': node['id'], 'referenceId': None})
    return {'nodeId': node['id'], 'specId': spec['id'] if spec else None, 'inputsReady': ready,
            'executionAvailable': False, 'resolvedInputs': resolved, 'issues': issues}
