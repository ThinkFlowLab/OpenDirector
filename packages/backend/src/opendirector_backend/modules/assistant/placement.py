"""Host-owned initial placement; never reflow existing nodes or the viewport."""
from math import isfinite

from opendirector_contracts import ContractError
from ..canvas.commands import absolute_group
from ..canvas.sizing import initial_size


def position(state, profile, anchor_id=None,*,metadata=None):
    groups = {g['id']:g for g in state['groups']}
    occupied = []
    anchor = None
    for node in state['nodes']:
        p = node['presentation']
        gx, gy = absolute_group(groups, p['groupId'])
        box = (gx+p['x'], gy+p['y'], p['width'], p['height'])
        occupied.append(box)
        if node['id'] == anchor_id:anchor = box
    if anchor_id and anchor is None:
        raise ContractError('NOT_FOUND', '定位依据中的节点已不存在。')
    size = initial_size(profile)
    if metadata is not None and profile.get('sizing',{}).get('mode')=='content_aspect':
        from ..models.output_sizing import display_size
        w,h=display_size(metadata);scale=profile['sizing'].get('displayScale',.4)
        size=dict(width=w*scale,height=h*scale)
    width, height = size['width'], size['height']
    if anchor:
        x, y = anchor[0]+anchor[2]+96, anchor[1]
    else:
        x = max((box[0]+box[2]+96 for box in occupied), default=0)
        y = min((box[1] for box in occupied), default=0)
    # Same direction and padding principle as the existing connected-node UI.
    for _ in range(len(occupied)+1):
        overlaps = [b for b in occupied if x < b[0]+b[2]+48 and x+width > b[0]-48
                    and y < b[1]+b[3]+64 and y+height > b[1]-64]
        if not overlaps:break
        y = max(b[1]+b[3]+64 for b in overlaps)
    if not all(isfinite(n) and abs(n) <= 9007199254740991 for n in (x,y)):
        raise ContractError('AGENT_PLACEMENT_UNAVAILABLE', '当前画布坐标超出可用范围。')
    return dict(x=x,y=y)
