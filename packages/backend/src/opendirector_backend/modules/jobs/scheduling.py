"""Trusted stage requirements and actual write sets, never supplied by clients."""
from dataclasses import dataclass,field
from .resources import connection_key


@dataclass(frozen=True)
class Requirements:
    resources:dict=field(default_factory=dict)
    writes:tuple=()
    remote:dict=field(default_factory=dict)


def requirements(job,snapshot):
    kind=job['kind'];config=snapshot['configuration'];target=job['targetNodeId']
    writes=()
    if kind=='generation' or kind=='media_edit' and config.get('operation',{}).get('key')!='video.extract_frames':
        writes=((job['projectId'],target),)
    if kind=='media_edit':return Requirements({'heavy':1},writes)
    if kind=='asset_import':return Requirements({'transfer':1})
    if kind=='motion_inspect':return Requirements({'frames':1})
    if kind=='motion_render':
        # PNG delivery also probes its formal media during registration. Holding
        # frames while later acquiring heavy can deadlock behind an earlier
        # timeline waiter that atomically needs both. Reserve the whole chain.
        return Requirements({'frames':1,'heavy':1})
    if kind=='timeline_render':
        motion=config.get('document',{}).get('data',{}).get('motionTrack',{}).get('clips',[])
        writes=((job['projectId'],target),) if config['delivery']!='download' else ()
        return Requirements({'heavy':1,**({'frames':1} if motion else {})},writes)
    if kind=='generation' and config.get('model',{}).get('adapterKey')=='minimax-video-v2':
        return Requirements(writes=writes,remote={'remote':1,'remote:'+connection_key(config['model']):1})
    return Requirements(writes=writes)
