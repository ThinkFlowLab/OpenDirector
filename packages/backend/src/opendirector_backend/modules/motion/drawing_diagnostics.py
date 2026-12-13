"""Bounded read-only geometry diagnostics reusing the production compiler."""
from copy import deepcopy
import json
from opendirector_contracts import ContractError
from .program import compile_program,read_source,FRAME


def drawing_diagnostics(bundle,maximum=16):
    """Inspect independent leaf drawing calls; never repair or publish a bundle.

    The real candidate still has to pass the full scene checks. This projection
    only supplies all nearby local-coordinate errors to one bounded model repair.
    """
    rows=[];layers={v['id']:v for v in bundle['scene']['layers']}
    for index,(op,args) in enumerate(read_source(bundle['source'],validate_arity=False,validate_structures=False)):
        if op not in {'rect','oval','text','line','image','rayburst','path'} or not args or args[0] not in layers:continue
        layer=deepcopy(layers[args[0]]);layer.update(parentId=None,start=0,sourceIn=0,sourceOut=FRAME,sourceDuration=FRAME,anchors={})
        resources={args[1]:bundle['resources'][args[1]]} if op=='image' and len(args)>1 and isinstance(args[1],str) and args[1] in bundle['resources'] else {}
        isolated={'formatVersion':bundle['formatVersion'],'rendererVersion':bundle['rendererVersion'],
            'scene':{**bundle['scene'],'layers':[layer]},'resources':resources,
            'source':'export default function motion(api) {api.background("transparent");api.'+op+'('+','.join(json.dumps(v,ensure_ascii=False) for v in args)+');}'}
        try:compile_program(isolated)
        except ContractError as error:
            message=error.message.replace('源动画帧范围为 0–1。',f'源动画帧范围为 0–{layers[args[0]]["sourceDuration"]//FRAME}。')
            suffix=error.path.split('/source/calls/1',1)[-1] if error.path.startswith('/source/calls/1') else ''
            rows.append(dict(code=error.code,message=message,path=f'/source/calls/{index}'+suffix,
                             **getattr(error,'details',{})))
            if len(rows)>=maximum:break
    return rows
