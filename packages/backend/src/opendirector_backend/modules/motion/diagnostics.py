"""Bounded, read-only related failures, never a substitute for strict checking."""
from .program import FRAME, SCHEMA
from .drawing_diagnostics import drawing_diagnostics
from opendirector_contracts import ContractCatalog, ContractError
from .operations import MAX_CALLS


def author_failures(document, maximum=32, catalog=None):
    catalog = catalog or ContractCatalog.shared_builtin()
    result=[]
    for error in catalog.errors(SCHEMA+'AuthorDocument',document,limit=maximum):
        row=dict(code=error.code,message=error.message,path=error.path)
        parts=error.path.split('/')
        if len(parts)>2 and parts[1]=='layers' and parts[2].isdigit():
            layer=document.get('layers',[])[int(parts[2])]
            if isinstance(layer,dict) and isinstance(layer.get('id'),str):row['layerId']=layer['id'][:64]
        row['field']=error.path.rsplit('/',1)[-1][:64]
        row.update(getattr(error,'details',{}))
        result.append(row)
    layers=document.get('layers') if isinstance(document,dict) else None
    if isinstance(layers,list) and all(isinstance(v,dict) and isinstance(v.get('content',[]),list) for v in layers):
        count=1+sum(len(v.get('content',[])) for v in layers)
        if count>MAX_CALLS:
            result=result[:maximum-1]
            result.append(dict(code='MOTION_SOURCE_BUDGET',path='/layers',field='totalCalls',expected=str(MAX_CALLS),actual=str(count),
                message=f'作者绘制声明共 {count} 项（含背景），最多 {MAX_CALLS} 项；请合并冗余绘制，保留必要内容。'))
    return result


def related_failures(bundle, maximum=32, catalog=None):
    catalog = catalog or ContractCatalog.shared_builtin()
    # Dependent inspections only run after the container's structure is trusted.
    try:
        catalog.validate(SCHEMA + 'Bundle', bundle)
    except ContractError:
        return []
    layers = {row['id']: row for row in bundle['scene']['layers']}
    rows = []
    for index, layer in enumerate(bundle['scene']['layers']):
        parent = layers.get(layer['parentId']) if layer['parentId'] else None
        maximum_time = parent['sourceDuration'] if parent else bundle['scene']['duration']
        start, incoming, outgoing, duration = (layer[k] for k in ['start', 'sourceIn', 'sourceOut', 'sourceDuration'])
        if any(v % FRAME for v in [start, incoming, outgoing, duration]) or not (
                0 <= incoming < outgoing <= duration and start + outgoing - incoming <= maximum_time):
            rows.append(dict(code='MOTION_TIME_RANGE', layerId=layer['id'], path=f'/scene/layers/{index}',
                field='timing', message=f'父层源时长{maximum_time//FRAME}帧；本层start/in/out/duration为'+
                str([v/FRAME for v in [start,incoming,outgoing,duration]])+'帧。'))
        if len(rows) >= maximum:
            return rows
    try:
        from .program import read_source
        calls = read_source(bundle['source'], validate_arity=False, validate_structures=False)
        groups={row['parentId'] for row in layers.values() if row['parentId']}
        follow={args[0] for op,args in calls if op=='follow' and args}
        for at,(op,args) in enumerate(calls):
            if op in {'style','shadow','blur'} and args and args[0] in groups:
                rows.append(dict(code='MOTION_SOURCE_ARGUMENT',layerId=args[0],path=f'/source/calls/{at}',
                                 field=f'{op}:{at}',message=f'包含子层的编组不支持{op}；请将对应样式或效果设置到实际叶层。'))
                if len(rows)>=maximum:return rows
            if op=='tween' and len(args)>1 and args[1]=='pathProgress' and args[0] not in follow:
                rows.append(dict(code='MOTION_SOURCE_ARGUMENT',layerId=args[0],path=f'/source/calls/{at}/args/1',
                                 field=f'tween:{at}:property',message='pathProgress只用于follow路径跟随；path或line描边进度请使用progress。不是路径控制点坐标越界。'))
                if len(rows)>=maximum:return rows
        drawings = drawing_diagnostics(bundle, maximum=maximum-len(rows))
        for item in drawings:
            at = int(item['path'].split('/')[3]);op,args=calls[at]
            rows.append({'field': f'{op}:{at}', **item, 'layerId': args[0]})
    except (ContractError, ValueError, KeyError, IndexError, TypeError):
        pass
    return rows[:maximum]
