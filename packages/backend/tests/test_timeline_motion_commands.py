"""Step 5B uses identical public transactions on desktop and Harmony runtimes."""
from copy import deepcopy

from opendirector_backend.modules.timeline.rules import FRAME, TICKS
from .test_motion import runtime, new_node, edit as motion_edit, sample, query, submit
from .test_timeline_commands import make, get, edit, assert_ok


def setup(r):
    pid, source = new_node(r)
    motion_edit(r, pid, source, {'key': 'save', 'bundle': sample()})
    return pid, source, make(r, pid)


def add(r, pid, source, timeline, **options):
    node = query(r, pid, 'node.get', nodeId=source)['node']
    result = edit(r, pid, timeline, {'key': 'add', 'sourceNodeId': source, **options},
                  [{'objectType': 'node', 'id': source, 'revision': node['revision']}])
    assert_ok(result)
    return get(r, pid, timeline)['document']['data']['motionTrack']['clips'][-1]


def test_motion_add_transform_split_trim_reopen_and_history(runtime):
    r = runtime; pid, source, nid = setup(r)
    clip = add(r, pid, source, nid)
    assert clip['transform'] == {'x': 0, 'y': 0, 'scale': 1}
    assert get(r, pid, nid)['document']['data']['outputInitialized']
    pose = {'x': -12.5, 'y': 64.25, 'scale': .5}
    assert_ok(edit(r, pid, nid, {'key': 'transform', 'clipId': clip['id'], 'transform': pose}))
    assert_ok(edit(r, pid, nid, {'key': 'move', 'clipId': clip['id'], 'start': TICKS}))
    assert_ok(edit(r, pid, nid, {'key': 'trim_left', 'clipId': clip['id'], 'position': 2*TICKS}))
    assert_ok(edit(r, pid, nid, {'key': 'split', 'clipId': clip['id'], 'position': 4*TICKS}))
    data = get(r, pid, nid)['document']['data']; rows = data['motionTrack']['clips']
    assert [(c['start'], c['sourceIn'], c['sourceOut']) for c in rows] == [(2*TICKS, TICKS, 3*TICKS), (4*TICKS, 3*TICKS, 8*TICKS)]
    assert all(c['transform'] == pose and c['asset'] == clip['asset'] for c in rows)
    plan = query(r, pid, 'timeline.plan', nodeId=nid)['plan']
    assert plan['duration'] == 9*TICKS and len(plan['motion']) == 2
    assert_ok(edit(r, pid, nid, {'key': 'remove', 'clipId': rows[1]['id']}))
    assert_ok(edit(r, pid, nid, {'key': 'undo'}))
    r.projects.close(pid)
    assert get(r, pid, nid)['document']['data']['motionTrack']['clips'] == rows
    assert_ok(edit(r, pid, nid, {'key': 'redo'}))
    assert len(get(r, pid, nid)['document']['data']['motionTrack']['clips']) == 1
    # Shared assistant facts include the fixed source and editable transform.
    from opendirector_backend.modules.assistant.timeline_tools import projection
    summary, facts = projection(get(r, pid, nid))
    assert summary['tracks'][1]['kind'] == 'motion'
    assert facts[0]['transform'] == pose and facts[0]['kind'] == 'motion'


def test_motion_rejections_are_atomic_and_append_uses_motion_tail(runtime):
    r = runtime; pid, source, nid = setup(r)
    first = add(r, pid, source, nid)
    second = add(r, pid, source, nid)
    assert second['start'] == 8*TICKS
    for op, code in [
        ({'key': 'move', 'clipId': second['id'], 'start': FRAME}, 'MOTION_TRACK_OVERLAP'),
        ({'key': 'move', 'clipId': second['id'], 'start': 8*TICKS+1}, 'TIMELINE_TIME_ALIGNMENT'),
        ({'key': 'trim', 'clipId': first['id'], 'sourceIn': 0, 'sourceOut': 9*TICKS}, 'SOURCE_OUT_OF_BOUNDS'),
        ({'key': 'volume', 'clipId': first['id'], 'volume': .5, 'muted': False}, 'TIMELINE_OPERATION_UNSUPPORTED'),
        ({'key': 'reorder', 'clipId': first['id'], 'index': 0}, 'TIMELINE_OPERATION_UNSUPPORTED'),
    ]:
        before = deepcopy(get(r, pid, nid)['document'])
        result = edit(r, pid, nid, op)
        assert result['outcome'] == 'rejected' and result['error']['code'] == code, result
        assert get(r, pid, nid)['document'] == before


def test_fixed_source_update_preserves_pose_rejects_shorter_and_source_delete(runtime):
    r = runtime; pid, source, nid = setup(r)
    clip = add(r, pid, source, nid, start=TICKS)
    pose = {'x': 3.25, 'y': -7.5, 'scale': 1.25}
    assert_ok(edit(r, pid, nid, {'key': 'transform', 'clipId': clip['id'], 'transform': pose}))
    bundle = sample(); bundle['scene'].update(width=720, height=1280)
    motion_edit(r, pid, source, {'key': 'save', 'bundle': bundle})
    assert get(r, pid, nid)['document']['data']['motionTrack']['clips'][0]['asset'] == clip['asset']
    node = query(r, pid, 'node.get', nodeId=source)['node']
    assert_ok(edit(r, pid, nid, {'key': 'source.update', 'clipId': clip['id']}, [{'objectType': 'node', 'id': source, 'revision': node['revision']}]))
    updated = get(r, pid, nid)['document']['data']['motionTrack']['clips'][0]
    assert updated['transform'] == pose and updated['start'] == TICKS and updated['asset'] != clip['asset']
    assert get(r, pid, nid)['document']['data']['output']['width'] == 1280
    bundle['scene']['duration'] = 6*TICKS
    motion_edit(r, pid, source, {'key': 'save', 'bundle': bundle})
    node = query(r, pid, 'node.get', nodeId=source)['node']
    bad = edit(r, pid, nid, {'key': 'source.update', 'clipId': clip['id']}, [{'objectType': 'node', 'id': source, 'revision': node['revision']}])
    assert bad['error']['code'] == 'SOURCE_OUT_OF_BOUNDS'
    impact = query(r, pid, 'nodes.delete_preview', nodeIds=[source])['impact']
    assert_ok(submit(r, pid, 'nodes.delete', {'nodeIds': [source], 'impactFingerprint': impact['impactFingerprint']}, impact['expectedVersions']))
    plan = query(r, pid, 'timeline.plan', nodeId=nid)['plan']
    assert plan['duration'] == 9*TICKS and not plan['issues']
    assert get(r, pid, nid)['document']['data']['motionTrack']['clips'][0] == updated


def test_agent_motion_read_add_and_transform_share_public_command(runtime):
    from .test_agent_generation import agent, ok
    r = runtime; pid, source, nid = setup(r); h = agent(r, pid)
    source_basis = ok(h, 'node_read', {'nodeId': source})
    base = ok(h, 'timeline_get', {'nodeId': nid})
    ok(h, 'timeline_edit', {'nodeId': nid, 'basisRef': base['basisRef'], 'operation': {
        'key': 'add', 'sourceNodeId': source, 'sourceBasisRef': source_basis['basisRef']}})
    base = ok(h, 'timeline_get', {'nodeId': nid}); clip = base['data']['items'][0]
    assert clip['kind'] == 'motion' and clip['transform']['scale'] == 1
    pose = {'x': 12.5, 'y': -20.25, 'scale': .5}
    ok(h, 'timeline_edit', {'nodeId': nid, 'basisRef': base['basisRef'], 'operation': {
        'key': 'transform', 'clipId': clip['clipId'], 'transform': pose}})
    assert get(r, pid, nid)['document']['data']['motionTrack']['clips'][0]['transform'] == pose
    plan = ok(h, 'timeline_plan', {'nodeId': nid})
    assert plan['data']['items'][0]['kind'] == 'motion'
