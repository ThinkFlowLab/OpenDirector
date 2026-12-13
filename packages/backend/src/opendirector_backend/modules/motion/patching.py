"""Fingerprint-bound local edits shared by public commands and candidate repairs."""
from copy import deepcopy
import json
from opendirector_contracts import ContractCatalog,ContractError
from .generation_contract import fingerprint
from .program import read_source,SCHEMA


def apply_patch(bundle,patch,catalog=None):
    catalog=catalog or ContractCatalog.shared_builtin();catalog.validate(SCHEMA+'Patch',patch)
    if fingerprint(bundle)!=patch['baseFingerprint']:
        raise ContractError('MOTION_PATCH_BASE','局部修改不属于当前分镜内容，请重新读取。')
    scene=bundle.get('scene')
    if not isinstance(scene,dict) or not isinstance(scene.get('layers'),list) or any(not isinstance(v,dict) or not isinstance(v.get('id'),str) for v in scene['layers']):
        raise ContractError('MOTION_PATCH_STRUCTURE','原候选缺少图层结构，请返回完整修复分镜。')
    result=deepcopy(bundle);layers={v['id']:v for v in result['scene']['layers']};seen=set()
    schema=catalog.schema(SCHEMA+'Bundle')
    for path in patch.get('removeFields',[]):
        parts=[v.replace('~1','/').replace('~0','~') for v in path[1:].split('/')]
        parent=known=None
        if len(parts)==1:parent=result;known=schema['properties']
        elif len(parts)==2 and parts[0]=='scene':parent=result['scene'];known=schema['properties']['scene']['properties']
        elif len(parts)==4 and parts[:2]==['scene','layers'] and parts[2].isdigit() and int(parts[2])<len(result['scene']['layers']):
            parent=result['scene']['layers'][int(parts[2])];known=schema['properties']['scene']['properties']['layers']['items']['properties']
        if parent is None or parts[-1] in known or parts[-1] not in parent:
            raise ContractError('MOTION_PATCH_FIELD','只能明确移除当前候选中未登记的额外字段。')
        del parent[parts[-1]]
    if 'scene' in patch:result['scene'].update(deepcopy(patch['scene']))
    for row in patch.get('layers',[]):
        identity=row['layerId']
        if identity not in layers or identity in seen:
            raise ContractError('MOTION_PATCH_LAYER','局部修改含未知或重复图层。')
        seen.add(identity);layers[identity].update(deepcopy(row['changes']))
    if 'source' in patch:result['source']=patch['source']
    if patch.get('calls'):
        calls=read_source(result['source'],validate_arity=False,validate_structures=False);seen=set()
        for row in patch['calls']:
            index=row['index']
            if index>=len(calls) or index in seen:
                raise ContractError('MOTION_PATCH_CALL','局部修改含未知或重复调用。')
            seen.add(index)
            call=row['call'];before=calls[index]
            if call['op']=='background' or not call['args'] or call['args'][0]!=before[1][0]:
                raise ContractError('MOTION_PATCH_CALL','调用修改须保留原公共图层归属。')
            calls[index]=(call['op'],deepcopy(call['args']))
        result['source']='export default function motion(api) { '+''.join('api.'+op+'('+','.join(json.dumps(v,ensure_ascii=False,separators=(',',':')) for v in args)+');' for op,args in calls)+' }'
    return result
