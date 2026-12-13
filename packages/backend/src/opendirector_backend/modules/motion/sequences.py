"""Finite source shorthand expands to the existing checked tween instructions."""
from opendirector_contracts import ContractError


def expanded_calls(calls,layers):
    result=[];indices=[]
    for index,(op,args) in enumerate(calls):
        rows=[(op,args)]
        if op=='sequence':
            owner,spec=args;targets=spec.get('targets',[owner]);rows=[]
            if owner not in layers or len(set(targets))!=len(targets) or any(
                target not in layers or ('targets' in spec and layers[target]['parentId']!=owner) for target in targets):
                raise ContractError('MOTION_SOURCE_ARGUMENT','错峰目标须为当前编组的不同直接子层。',f'/source/calls/{index}')
            for order,target in enumerate(targets):
                for cycle in range(spec.get('repeat',1)):
                    offset=order*spec.get('stagger',0)+cycle*(spec['end']-spec['start']+spec.get('delay',0))
                    initial,final=spec['from'],spec['to']
                    if spec.get('yoyo',False) and cycle%2:initial,final=final,initial
                    rows.append(('tween',[target,spec['property'],initial,final,spec['start']+offset,spec['end']+offset,spec['ease']]))
        for row in rows:
            result.append(row);indices.append(index)
            if len(result)>512:raise ContractError('MOTION_SOURCE_BUDGET','展开后的调用超过 512 项。',f'/source/calls/{index}')
    return result,indices
