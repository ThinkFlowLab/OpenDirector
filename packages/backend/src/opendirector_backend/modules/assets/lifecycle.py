"""Asset facts remain immutable when their owned content is deleted."""
def deletion_map(state):return {r['assetId']:r for r in state.get('assetDeletions',[])}


def require_available(state,asset_id):
    from opendirector_contracts import ContractError
    if asset_id in deletion_map(state):raise ContractError('ASSET_DELETED','素材已删除。')
