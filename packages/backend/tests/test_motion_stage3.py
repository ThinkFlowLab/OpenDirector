"""Asset-identity preview reads keep history and orphaned assets usable on both hosts."""
from copy import deepcopy
import pytest

from opendirector_contracts import ContractError
from .test_motion import runtime,new_node,query,edit,sample,submit
from .test_node_content import png
from .test_text_generation import imported


def test_motion_asset_preview_is_readonly_and_independent_of_current_or_deleted_node(runtime):
    r=runtime;pid,nid=new_node(r)
    first=edit(r,pid,nid,{'key':'save','bundle':sample()})['location']['resultVersionId']
    asset=next(a for a in r.projects.read(pid)['assets'] if a['kind']=='motion')
    second=deepcopy(sample());second['scene']['layers'][0]['pose']['x']=350
    edit(r,pid,nid,{'key':'save','bundle':second})
    before=r.projects.read(pid)
    value=query(r,pid,'motion.asset',assetId=asset['id'])
    assert value['assetId']==asset['id'] and value['fingerprint']==asset['fingerprint']==value['program']['sourceFingerprint']
    assert value['program']['scene']==sample()['scene'] and 'source' not in value['program']
    assert r.projects.read(pid)==before
    assert query(r,pid,'node.get',nodeId=nid)['node']['currentResultVersionId']!=first
    impact=query(r,pid,'nodes.delete_preview',nodeIds=[nid])['impact']
    assert submit(r,pid,'nodes.delete',{'nodeIds':[nid],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])['outcome']=='applied'
    before=r.projects.read(pid)
    assert query(r,pid,'motion.asset',assetId=asset['id'])['program']==value['program']
    assert query(r,pid,'asset.list',kind='motion')['total']==2
    assert query(r,pid,'asset.summary')['cover']['asset']['kind']=='motion'
    assert r.projects.read(pid)==before and not before['jobs']
    foreign=r.projects.create('其他工程')['id']
    with pytest.raises(ContractError,match='ASSET_NOT_FOUND'):query(r,foreign,'motion.asset',assetId=asset['id'])


def test_motion_asset_preview_validates_asset_kind_and_fixed_dependencies(runtime):
    r=runtime;pid,nid=new_node(r)
    image=imported(r,pid,'image',png(),'固定图片.png')
    state=r.projects.read(pid);image=next(n for n in state['nodes'] if n['id']==image['id'])
    result=next(v for v in state['resultVersions'] if v['id']==image['currentResultVersionId'])
    ref=result['asset'];bundle=deepcopy(sample());bundle['resources']['picture']=ref
    bundle['source']=bundle['source'].replace(' }',' api.image("card","picture",10,10,32,20); }')
    edit(r,pid,nid,{'key':'save','bundle':bundle})
    asset=next(a for a in r.projects.read(pid)['assets'] if a['kind']=='motion')
    assert query(r,pid,'motion.asset',assetId=asset['id'])['program']['resources']['picture']==ref
    with pytest.raises(ContractError,match='ASSET_KIND_MISMATCH'):query(r,pid,'motion.asset',assetId=ref['assetId'])
    impact=query(r,pid,'assets.delete_preview',assetIds=[ref['assetId']])['impact']
    assert submit(r,pid,'assets.delete',{'assetIds':[ref['assetId']],'impactFingerprint':impact['impactFingerprint']},impact['expectedVersions'])['outcome']=='applied'
    before=r.projects.read(pid)
    with pytest.raises(ContractError,match='ASSET_DELETED'):query(r,pid,'motion.asset',assetId=asset['id'])
    assert r.projects.read(pid)==before
