"""Minimal owned-file registration; result creation/adoption belongs to creation use cases."""
from ...kernel.commands import CommandDefinition,CommandResult,COMMANDS


def definitions(publication):
    def register(transaction,command,asset):
        owner=transaction.get('nodes',command['payload']['nodeId'])
        from opendirector_contracts import ContractError
        if owner['locked']:raise ContractError('NODE_LOCKED','Origin node content is locked')
        if asset is None:raise RuntimeError('A new registration must have prepared content')
        if asset['provenance']['originNode']['nodeId']!=owner['id']:
            raise ContractError('INVALID_PUBLICATION','Prepared asset belongs to another node')
        if asset['kind'] not in publication.nodes.get(owner['kind'])['resultKinds']:
            raise ContractError('ASSET_KIND_MISMATCH','Asset does not match its origin node')
        transaction.insert('assets',asset)
        return CommandResult(location={'nodeId':owner['id'],'resultVersionId':None,'jobId':None})
    return [CommandDefinition('asset.register_file',COMMANDS+'AssetRegisterCommand',register,
        lambda command,_tx:{('node',command['payload']['nodeId'])},prepare=publication.prepare,after_commit=publication.finalize)]
