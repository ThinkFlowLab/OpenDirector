"""Project-level import tasks own immutable inputs and formal result links."""
def validate_job(record,view):
    view.require(record['targetNodeId'] is None and record['inputSnapshotId'] is None,'IMPORT_TARGET_INVALID',record['id'])
    indices=set()
    for output in record['outputs']:
        result=view.get('resultVersions',output['resultVersionId']);asset=view.get('assets',output['asset']['assetId'])
        view.require(output['outputIndex']==0 and output['outputIndex'] not in indices and result['jobId']==record['id'] and result['asset']==output['asset'] and asset['provenance']['sourceKind']=='downloaded','IMPORT_OUTPUT_INVALID',record['id']);indices.add(output['outputIndex'])
    if record['status']=='succeeded':view.require(len(record['outputs'])==1 and record['phase']=='completed','IMPORT_OUTPUT_MISSING',record['id'])
