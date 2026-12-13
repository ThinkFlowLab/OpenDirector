"""Agent timeline tools against public M6 documents, actual files and history."""
from copy import deepcopy
import pytest
from opendirector_contracts import ContractError
from opendirector_backend.modules.assistant.timeline_tools import seconds,to_seconds
from opendirector_backend.modules.assistant.rules import DEFAULT_BUDGET
from opendirector_backend.modules.timeline.rules import TICKS,FRAME,SAMPLE
from .test_text_generation import runtime,imported
from .test_node_content import png,request,version,text_request,current
from .test_timeline_commands import make,get,edit as public_edit,source
from .test_agent_generation import agent,ok,invoke


def test_get_and_plan_are_readonly_distinct_versioned_bases(runtime):
    r=runtime;pid=r.projects.create('只读编排')['id'];nid=make(r,pid);n=imported(r,pid,'image',png(120,80),'source.png');n=current(r,pid,n['id'])
    public_edit(r,pid,nid,dict(key='add',sourceNodeId=n['id']),[version(n)]);h=agent(r,pid);before=deepcopy(r.projects.read(pid))
    read=ok(h,'timeline_get',dict(nodeId=nid));d=read['data'];assert d['durationSeconds']==3 and d['items'][0]['sourceResultVersionId']==n['currentResultVersionId']
    assert len(d['tracks'])==3 and d['history']['undoAvailable'] and not d['history']['redoAvailable']
    assert 'undoStack' not in str(d) and 'storageKey' not in str(d)
    plan=ok(h,'timeline_plan',dict(nodeId=nid));assert plan['data']['canRender'] and plan['basisRef'] and plan['data']['visualEndSeconds']==3
    assert r.projects.read(pid)==before
    args=dict(nodeId=nid,basisRef=read['basisRef']);r.agent_tools.timeline.basis(pid,h['run']['runId'],args)
    with pytest.raises(ContractError,match='AGENT_BASIS_INVALID'):r.agent_tools.timeline.basis(pid,h['run']['runId'],{**args,'basisRef':plan['basisRef']})
    with pytest.raises(ContractError,match='AGENT_BASIS_INVALID'):r.agent_tools.timeline.basis(pid,h['run']['runId'],dict(nodeId=n['id'],basisRef=read['basisRef']))


@pytest.mark.parametrize('value,quantum,expected',[(0,FRAME,0),(.05,FRAME,2*FRAME),(.1,FRAME,3*FRAME),(.00001,SAMPLE,0),(.000010416666666667,SAMPLE,SAMPLE),(1.234567,SAMPLE,59259*SAMPLE)])
def test_timeline_seconds_are_distinct_and_aligned(value,quantum,expected):assert seconds(value,quantum)==expected


def test_empty_and_locked_timeline_do_not_offer_render_basis(runtime):
    r=runtime;pid=r.projects.create('空时间线')['id'];nid=make(r,pid);h=agent(r,pid)
    p=ok(h,'timeline_plan',dict(nodeId=nid));assert not p['data']['canRender'] and p['basisRef'] is None
    n=current(r,pid,nid);r.commands.submit(request(pid,'node.set_lock',dict(nodeId=nid,locked=True),[version(n)]))
    assert ok(h,'timeline_get',dict(nodeId=nid))['basisRef'] is None


def test_paged_timeline_has_no_missing_duplicate_or_cross_scope_rows(runtime):
    r=runtime;pid=r.projects.create('长时间线')['id'];nid=make(r,pid);n=imported(r,pid,'image',png(120,80),'source.png');n=current(r,pid,n['id'])
    for _ in range(13):assert public_edit(r,pid,nid,dict(key='add',sourceNodeId=n['id']),[version(n)])['outcome']=='applied'
    h=agent(r,pid);first=ok(h,'timeline_get',dict(nodeId=nid,limit=5));items=first['data']['items'];cursor=first['data']['nextCursor']
    while cursor:
        page=ok(h,'timeline_get',dict(nodeId=nid,cursor=cursor,limit=5));items+=page['data']['items'];cursor=page['data']['nextCursor']
    assert len(items)==len({v['clipId'] for v in items})==13 and [i['index'] for i in items]==list(range(13))
    bad=invoke(h,'timeline_plan',dict(nodeId=nid,cursor=first['data']['nextCursor']));assert bad['error']['code']=='AGENT_CURSOR_INVALID'
    public_edit(r,pid,nid,dict(key='track.add'))
    bad=invoke(h,'timeline_get',dict(nodeId=nid,cursor=first['data']['nextCursor']));assert bad['error']['code']=='SNAPSHOT_CHANGED'
    one=ok(h,'timeline_get',dict(nodeId=nid,clipId=items[8]['clipId']));assert len(one['data']['items'])==1 and one['data']['items'][0]['index']==8


def test_budget_shrinks_timeline_page_without_silent_omission(runtime):
    from .test_agent_tools import start
    r=runtime;pid=r.projects.create('有界编排')['id'];nid=make(r,pid);n=source(r,pid,'字幕'*20)
    for _ in range(8):assert public_edit(r,pid,nid,dict(key='add',sourceNodeId=n['id']),[version(n)])['outcome']=='applied'
    h=dict(r=r,pid=pid,s=r.assistant,session=r.assistant.create_session(pid),bridge=r.agent_tools);start(h,budget={**DEFAULT_BUDGET,'toolResultBytes':3000})
    result=ok(h,'timeline_get',dict(nodeId=nid,limit=40));assert 0<len(result['data']['items'])<8 and result['data']['nextCursor']
    assert result['data']['totalItems']==8 and len(str(result))<3500


def make_agent(h,title='Agent 时间线'):
    result=ok(h,'timeline_create',dict(title=title));return result['data']['nodeId']


def change(h,nid,operation,**read_options):
    base=ok(h,'timeline_get',dict(nodeId=nid,**read_options))
    return ok(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=operation))


def add_node(h,nid,source_id,**options):
    source=ok(h,'node_read',dict(nodeId=source_id))
    return change(h,nid,dict(key='add',sourceNodeId=source_id,sourceBasisRef=source['basisRef'],**options))


def test_agent_create_four_kind_intake_repeat_fixed_versions_and_no_source_mutation(runtime,tmp_path):
    from .test_agent_media_edit import av_source
    r=runtime;pid=r.projects.create('编排来源')['id'];image=imported(r,pid,'image',png(120,80),'image.png');video=av_source(r,pid,tmp_path,'video');audio=av_source(r,pid,tmp_path,'audio');text=source(r,pid,'这是字幕')
    before=deepcopy(r.projects.read(pid));h=agent(r,pid);nid=make_agent(h)
    for n in [image,video,audio,text]:add_node(h,nid,n['id'])
    value=get(r,pid,nid);assert len(value['document']['data']['visualTrack']['clips'])==2
    assert len(value['document']['data']['audioTracks'])==1 and value['subtitle']['data']['cues'][0]['text']=='这是字幕'
    assert value['document']['data']['output']['width']==120 and value['document']['data']['output']['height']==80
    image_row=ok(h,'timeline_get',dict(nodeId=nid))['data']['items'][0]
    change(h,nid,dict(key='add_asset',assetId=image_row['assetId'],index=1))
    assert len(get(r,pid,nid)['document']['data']['visualTrack']['clips'])==3
    assert all(n in r.projects.read(pid)['nodes'] for n in before['nodes'])
    assert r.projects.read(pid)['assets']==before['assets'] and not r.projects.read(pid)['jobs']
    r.commands.submit(text_request(pid,current(r,pid,text['id']),'外部新字幕'))
    assert get(r,pid,nid)['subtitle']['data']['cues'][0]['text']=='这是字幕'
    assert image_row['sourceUseCount']==1
    duplicate=ok(h,'timeline_get',dict(nodeId=nid,clipId=image_row['clipId']))['data']['items'][0];assert duplicate['sourceUseCount']==2


def test_source_references_stale_basis_and_invalid_content_never_rebase(runtime):
    r=runtime;pid=r.projects.create('来源冲突')['id'];text=source(r,pid);long=source(r,pid,'长'*61);h=agent(r,pid);nid=make_agent(h)
    base=ok(h,'timeline_get',dict(nodeId=nid));ref=ok(h,'node_read',dict(nodeId=text['id']))
    r.commands.submit(text_request(pid,text,'用户新正文'))
    out=invoke(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='add',sourceNodeId=text['id'],sourceBasisRef=ref['basisRef'])))
    assert out['error']['code']=='VERSION_CONFLICT' and not get(r,pid,nid)['subtitle']['data']['cues']
    badref=ok(h,'node_read',dict(nodeId=long['id']));before=deepcopy(get(r,pid,nid))
    bad=invoke(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='add',sourceNodeId=long['id'],sourceBasisRef=badref['basisRef'])))
    assert bad['error']['code']=='SUBTITLE_TOO_LONG' and get(r,pid,nid)==before
    add_node(h,nid,text['id']);cue=get(r,pid,nid)['subtitle']['data']['cues'][0]
    fresh=ok(h,'node_read',dict(nodeId=text['id']));change(h,nid,dict(key='source.update',clipId=cue['id'],sourceBasisRef=fresh['basisRef']),clipId=cue['id'])
    assert get(r,pid,nid)['subtitle']['data']['cues'][0]['text']=='用户新正文'


def test_creation_host_placement_and_replay_retains_one_node(runtime):
    from .test_agent_tools import records
    r=runtime;pid=r.projects.create('创建交接')['id'];anchor=source(r,pid);h=agent(r,pid);ref=ok(h,'node_read',dict(nodeId=anchor['id']))
    made=ok(h,'timeline_create',dict(anchor=dict(nodeId=anchor['id'],basisRef=ref['basisRef'])))
    node=current(r,pid,made['data']['nodeId']);assert node['presentation']['x']>anchor['presentation']['x']+anchor['presentation']['width']
    state=r.projects.read(pid);call=records(h,'tool_call')[-1]
    assert h['bridge'].execute(pid,h['run']['runId'],call['id'])==made and r.projects.read(pid)==state
    assert node['kind']=='timeline' and node['binding']['role']=='editor'


def test_subsecond_duration_reorder_delete_and_first_visual_output_replacement(runtime):
    r=runtime;pid=r.projects.create('画面剪辑')['id'];a=imported(r,pid,'image',png(120,80),'landscape.png');b=imported(r,pid,'image',png(80,120),'portrait.png');h=agent(r,pid);nid=make_agent(h)
    add_node(h,nid,a['id']);add_node(h,nid,b['id']);rows=ok(h,'timeline_get',dict(nodeId=nid))['data']['items'];first,second=rows
    out=change(h,nid,dict(key='duration',clipId=first['clipId'],durationSeconds=.05));assert out['data']['actualTimes']['durationSeconds']==2/30
    change(h,nid,dict(key='reorder',clipId=second['clipId'],index=0));value=get(r,pid,nid);assert value['document']['data']['output']['width']==80
    change(h,nid,dict(key='remove',clipId=second['clipId']));value=get(r,pid,nid);assert value['duration']==2*FRAME and value['document']['data']['output']['width']==120
    assert current(r,pid,a['id'])['currentResultVersionId'] and len(r.projects.read(pid)['resultVersions'])==2


def test_video_split_trim_actual_intervals_do_not_create_media_edits(runtime,tmp_path):
    from .test_agent_media_edit import av_source
    r=runtime;pid=r.projects.create('视频编排剪辑')['id'];v=av_source(r,pid,tmp_path,'video');h=agent(r,pid);nid=make_agent(h);add_node(h,nid,v['id']);before=current(r,pid,v['id']);row=ok(h,'timeline_get',dict(nodeId=nid))['data']['items'][0]
    change(h,nid,dict(key='trim',clipId=row['clipId'],sourceInSeconds=.2,sourceOutSeconds=2.2))
    change(h,nid,dict(key='split',clipId=row['clipId'],positionSeconds=.5));clips=get(r,pid,nid)['document']['data']['visualTrack']['clips'];assert len(clips)==2
    assert clips[0]['sourceIn']==int(.2*TICKS) and clips[0]['sourceOut']==clips[1]['sourceIn']==int(.7*TICKS)
    change(h,nid,dict(key='trim_right',clipId=clips[1]['id'],positionSeconds=1.5));assert get(r,pid,nid)['duration']==int(1.5*TICKS)
    assert current(r,pid,v['id'])==before and not r.projects.read(pid)['jobs'] and len(r.projects.read(pid)['assets'])==1


def test_audio_absolute_move_source_trim_and_source_remove_do_not_shift_other_audio(runtime,tmp_path):
    from .test_agent_media_edit import av_source
    r=runtime;pid=r.projects.create('音频位置')['id'];a=av_source(r,pid,tmp_path,'audio');h=agent(r,pid);nid=make_agent(h);add_node(h,nid,a['id']);row=ok(h,'timeline_get',dict(nodeId=nid))['data']['items'][0]
    change(h,nid,dict(key='trim',clipId=row['clipId'],sourceInSeconds=.5,sourceOutSeconds=1.5,startSeconds=2))
    change(h,nid,dict(key='move',clipId=row['clipId'],startSeconds=4))
    updated=ok(h,'timeline_get',dict(nodeId=nid))['data']['items'][0];assert updated['startSeconds']==4 and updated['endSeconds']==5
    change(h,nid,dict(key='add_asset',assetId=updated['assetId'],startSeconds=8));before=get(r,pid,nid)['document']['data']['audioTracks'][0]['clips'];assert len(before)==2
    change(h,nid,dict(key='remove',clipId=row['clipId']));remaining=get(r,pid,nid)['document']['data']['audioTracks'][0]['clips'];assert len(remaining)==1 and remaining[0]['start']==8*TICKS
    change(h,nid,dict(key='source.remove',sourceNodeId=a['id'],confirmedCount=1));assert not get(r,pid,nid)['document']['data']['audioTracks']


def test_unread_clip_invalid_split_boundary_and_stale_document_are_rejected(runtime):
    r=runtime;pid=r.projects.create('片段编辑边界')['id'];a=imported(r,pid,'image',png(120,80),'image.png');h=agent(r,pid);nid=make_agent(h);add_node(h,nid,a['id']);base=ok(h,'timeline_get',dict(nodeId=nid));cid=base['data']['items'][0]['clipId']
    for operation,code in [(dict(key='split',clipId=cid,positionSeconds=1),'TIMELINE_SPLIT_UNSUPPORTED'),(dict(key='trim_left',clipId=cid,positionSeconds=0),'PLAYHEAD_OUTSIDE_CLIP'),(dict(key='duration',clipId=cid,durationSeconds=0),'TIMELINE_TOO_SHORT'),(dict(key='duration',clipId=a['id'],durationSeconds=2),'AGENT_BASIS_INVALID')]:
        out=invoke(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=operation));assert out['error']['code']==code,out
    public_edit(r,pid,nid,dict(key='duration',clipId=cid,duration=2*TICKS))
    out=invoke(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='remove',clipId=cid)))
    assert out['error']['code']=='VERSION_CONFLICT' and get(r,pid,nid)['duration']==2*TICKS


def test_subtitle_edit_time_and_black_tail_keep_source_text_unchanged(runtime):
    r=runtime;pid=r.projects.create('字幕与尾段')['id'];n=source(r,pid,'原字幕');h=agent(r,pid);nid=make_agent(h);add_node(h,nid,n['id']);cue=ok(h,'timeline_get',dict(nodeId=nid))['data']['items'][0];before=current(r,pid,n['id'])
    change(h,nid,dict(key='subtitle.edit',clipId=cue['clipId'],text='修改后的字幕'))
    out=change(h,nid,dict(key='subtitle.time',clipId=cue['clipId'],startSeconds=2,endSeconds=5));assert out['data']['actualTimes']==dict(startSeconds=2,endSeconds=5)
    plan=ok(h,'timeline_plan',dict(nodeId=nid));assert plan['data']['durationSeconds']==5 and plan['data']['visualEndSeconds']==0 and plan['data']['canRender']
    assert get(r,pid,nid)['subtitle']['data']['cues'][0]['text']=='修改后的字幕' and current(r,pid,n['id'])==before
    base=ok(h,'timeline_get',dict(nodeId=nid))
    for text,code in [('长'*61,'SUBTITLE_TOO_LONG'),('第一行\n第二行\n第三行','SUBTITLE_LAYOUT_OVERFLOW')]:
        out=invoke(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='subtitle.edit',clipId=cue['clipId'],text=text)));assert out['error']['code']==code,out
    assert get(r,pid,nid)['duration']==5*TICKS


def test_three_tracks_cross_track_move_order_and_volume_are_public_facts(runtime,tmp_path):
    from .test_agent_media_edit import av_source
    r=runtime;pid=r.projects.create('三轨混音')['id'];a=av_source(r,pid,tmp_path,'audio');h=agent(r,pid);nid=make_agent(h);add_node(h,nid,a['id'])
    change(h,nid,dict(key='track.add'));change(h,nid,dict(key='track.add'))
    base=ok(h,'timeline_get',dict(nodeId=nid));tracks=[t for t in base['data']['tracks'] if t['kind']=='audio'];assert len(tracks)==3
    bad=invoke(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='track.add')));assert bad['error']['code']=='AUDIO_TRACK_LIMIT'
    row=base['data']['items'][0];change(h,nid,dict(key='move',clipId=row['clipId'],startSeconds=.5,trackId=tracks[1]['trackId']))
    change(h,nid,dict(key='volume',trackId=tracks[1]['trackId'],volume=.3,muted=False))
    change(h,nid,dict(key='volume',clipId=row['clipId'],volume=.5,muted=False))
    change(h,nid,dict(key='track.reorder',trackId=tracks[1]['trackId'],index=0))
    state=get(r,pid,nid)['document']['data'];assert len(state['audioTracks'])==3 and state['audioTracks'][0]['name']=='音频1' and state['audioTracks'][0]['volume']==.3
    plan=ok(h,'timeline_plan',dict(nodeId=nid));assert plan['data']['durationSeconds']==3.5
    raw=r.queries.execute(dict(contractVersion=1,projectId=pid,query='timeline.plan',payload=dict(nodeId=nid)))['plan'];assert raw['audio'][0]['volume']==.15


def test_visual_mute_and_nonempty_audio_track_delete_require_explicit_confirmation(runtime,tmp_path):
    from .test_agent_media_edit import av_source
    r=runtime;pid=r.projects.create('轨道删除与静音')['id'];a=av_source(r,pid,tmp_path,'audio');h=agent(r,pid);nid=make_agent(h);add_node(h,nid,a['id']);base=ok(h,'timeline_get',dict(nodeId=nid));visual=base['data']['tracks'][0];audio=next(t for t in base['data']['tracks'] if t['kind']=='audio')
    change(h,nid,dict(key='volume',trackId=visual['trackId'],volume=.4,muted=True))
    base=ok(h,'timeline_get',dict(nodeId=nid));bad=invoke(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='track.remove',trackId=audio['trackId'])))
    assert bad['error']['code']=='CONFIRMATION_REQUIRED'
    change(h,nid,dict(key='track.remove',trackId=audio['trackId'],confirmed=True))
    data=get(r,pid,nid)['document']['data'];assert not data['audioTracks'] and data['visualTrack']['volume']==.4 and data['visualTrack']['muted']
    assert current(r,pid,a['id'])['currentResultVersionId'] is not None


def test_timeline_history_is_independent_ordered_and_persists_after_reopen(runtime):
    r=runtime;pid=r.projects.create('两条历史链')['id'];a=imported(r,pid,'image',png(120,80),'image.png');h=agent(r,pid);nid=make_agent(h);add_node(h,nid,a['id']);row=ok(h,'timeline_get',dict(nodeId=nid))['data']['items'][0]
    head=ok(h,'history_status',{})['data'];assert head['undo']['nodeIds']==[nid]
    change(h,nid,dict(key='duration',clipId=row['clipId'],durationSeconds=1))
    assert ok(h,'history_status',{})['data']['undo']['actionId']==head['undo']['actionId']
    change(h,nid,dict(key='undo'));assert get(r,pid,nid)['duration']==3*TICKS
    r.projects.close(pid);change(h,nid,dict(key='redo'));assert get(r,pid,nid)['duration']==TICKS
    change(h,nid,dict(key='undo'));change(h,nid,dict(key='duration',clipId=row['clipId'],durationSeconds=2));assert not get(r,pid,nid)['document']['data']['redoStack']


def test_canvas_history_only_next_action_and_foreign_change_refuses_old_basis(runtime):
    r=runtime;pid=r.projects.create('公共顺序历史')['id'];h=agent(r,pid);nid=make_agent(h);base=ok(h,'history_status',{})
    wrong=invoke(h,'history_undo',dict(basisRef=base['basisRef'],actionId=nid));assert wrong['error']['code']=='HISTORY_ORDER'
    first=ok(h,'history_undo',dict(basisRef=base['basisRef'],actionId=base['data']['undo']['actionId']));assert not r.projects.read(pid)['nodes']
    base=ok(h,'history_status',{});ok(h,'history_redo',dict(basisRef=base['basisRef'],actionId=base['data']['redo']['actionId']));assert len(r.projects.read(pid)['nodes'])==1
    old=ok(h,'history_status',{});node=current(r,pid,nid);r.commands.submit(request(pid,'node.rename',dict(nodeId=nid,title='人工修改'),[version(node)]))
    bad=invoke(h,'history_undo',dict(basisRef=old['basisRef'],actionId=old['data']['undo']['actionId']));assert bad['error']['code'] in {'HISTORY_CHANGED','HISTORY_ORDER'} and current(r,pid,nid)['title']=='人工修改'
    plain=ok(h,'node_read',dict(nodeId=nid));bad=invoke(h,'history_undo',dict(basisRef=plain['basisRef'],actionId=old['data']['undo']['actionId']));assert bad['error']['code']=='AGENT_BASIS_INVALID'


def test_editor_noop_has_unchanged_versions_and_no_new_history(runtime):
    r=runtime;pid=r.projects.create('无变化编排')['id'];h=agent(r,pid);nid=make_agent(h);change(h,nid,dict(key='track.add'))
    base=ok(h,'timeline_get',dict(nodeId=nid));track=next(t for t in base['data']['tracks'] if t['kind']=='audio');before=deepcopy(get(r,pid,nid))
    out=ok(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='volume',trackId=track['trackId'],volume=1,muted=False)))
    assert out['data']['noChange'] and get(r,pid,nid)==before


@pytest.mark.parametrize('kind',['create','edit','undo'])
def test_lost_timeline_receipt_reconcile_preserves_original_action_once(runtime,monkeypatch,kind):
    from .test_agent_tools import pending,records
    from opendirector_backend.modules.assistant.recovery import Reconciler
    r=runtime;pid=r.projects.create('原时间线操作恢复')['id'];h=agent(r,pid);nid=make_agent(h) if kind!='create' else None
    if kind=='create':name='timeline_create';args=dict(title='恢复时间线');public='timeline.create'
    elif kind=='edit':
        base=ok(h,'timeline_get',dict(nodeId=nid));name='timeline_edit';args=dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='track.add'));public='timeline.edit'
    else:
        base=ok(h,'history_status',{});name='history_undo';args=dict(basisRef=base['basisRef'],actionId=base['data']['undo']['actionId']);public='history.undo'
    original=r.commands.submit;sent=[]
    def lost(command,**kwargs):
        receipt=original(command,**kwargs)
        if command['command']==public:sent.append(command['operationId']);raise OSError('lost after commit')
        return receipt
    monkeypatch.setattr(r.commands,'submit',lost);call=pending(h,name,args);result=r.agent_tools.execute(pid,h['run']['runId'],call['id']);assert result['status']=='unknown'
    state=deepcopy(r.projects.read(pid));run=r.agent_tools._state(pid,h['run']['runId'],call['id'])[0];h['s'].transition(pid,run['runId'],'interrupted',expected_revision=run['revision'])
    out=Reconciler(h['s'],r.agent_tools).reconcile(pid,run['runId']);assert out['recovery']['unknown']==0,out
    fixed=next(c for c in records(h,'tool_call') if c['id']==call['id']);assert fixed['status']=='succeeded',fixed
    assert r.agent_tools.execute(pid,run['runId'],call['id'])==fixed['result'] and r.projects.read(pid)==state and len(sent)==1


def test_stop_before_dispatch_does_not_edit_or_clear_other_pending_calls(runtime):
    from .test_agent_tools import pending,records
    r=runtime;pid=r.projects.create('编辑停止边界')['id'];h=agent(r,pid);nid=make_agent(h);base=ok(h,'timeline_get',dict(nodeId=nid));call=pending(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='track.add')))
    before=deepcopy(r.projects.read(pid));h['s'].request_stop(pid,h['run']['runId']);out=r.agent_tools.execute(pid,h['run']['runId'],call['id'])
    assert out['status']=='not_executed' and r.projects.read(pid)==before


def test_uncommitted_unknown_edit_resumes_frozen_command_and_rejects_foreign_change(runtime,monkeypatch):
    from .test_agent_tools import pending,records
    from opendirector_backend.modules.assistant.recovery import Reconciler
    r=runtime;pid=r.projects.create('未提交编辑恢复')['id'];h=agent(r,pid);nid=make_agent(h);base=ok(h,'timeline_get',dict(nodeId=nid));original=r.commands.submit
    def lost(command,**kwargs):
        if command['command']=='timeline.edit':raise OSError('failed before acceptance')
        return original(command,**kwargs)
    monkeypatch.setattr(r.commands,'submit',lost);call=pending(h,'timeline_edit',dict(nodeId=nid,basisRef=base['basisRef'],operation=dict(key='track.add')))
    assert r.agent_tools.execute(pid,h['run']['runId'],call['id'])['status']=='unknown'
    h['s'].interrupt_active();checked=Reconciler(h['s'],r.agent_tools).reconcile(pid,h['run']['runId']);assert checked['recovery']['canResume']
    frozen=deepcopy(records(h,'operation_link')[-1]['envelope']);monkeypatch.setattr(r.commands,'submit',original)
    public_edit(r,pid,nid,dict(key='track.add'));run=checked['run'];h['s'].transition(pid,run['runId'],'reconciling',expected_revision=run['revision'])
    run=r.agent_tools._state(pid,run['runId'],call['id'])[0];h['s'].transition(pid,run['runId'],'running',expected_revision=run['revision'])
    out=r.agent_tools.execute(pid,run['runId'],call['id']);assert out['error']['code']=='VERSION_CONFLICT'
    assert records(h,'operation_link')[-1]['envelope']==frozen and len(get(r,pid,nid)['document']['data']['audioTracks'])==1


def render_agent(h,nid,**options):
    plan=ok(h,'timeline_plan',dict(nodeId=nid));return ok(h,'timeline_render',dict(nodeId=nid,basisRef=plan['basisRef'],**options))


def small_timeline(r,pid,h):
    n=imported(r,pid,'image',png(120,80),'source.png');nid=make_agent(h);add_node(h,nid,n['id']);return nid,n


def test_agent_real_render_registers_mp4_h264_aac_fixed_history_and_replay(runtime,tmp_path):
    import json,subprocess
    from .test_agent_tools import records
    r=runtime;pid=r.projects.create('Agent 正式成片')['id'];h=agent(r,pid);nid,n=small_timeline(r,pid,h);source_before=current(r,pid,n['id']);r.jobs.start()
    out=render_agent(h,nid);assert out['data']['waitResult']['outcome']=='completed' and out['location']['resultVersionId'],out
    state=r.projects.read(pid);assert len(state['nodes'])==3 and len(state['jobs'])==1 and state['jobs'][0]['kind']=='timeline_render'
    assert out['data']['outputNodeId']==state['jobs'][0]['outputNodeId']
    result=next(v for v in state['resultVersions'] if v['id']==out['location']['resultVersionId']);assert result['kind']=='rendered' and result['nodeId']==nid
    asset=next(a for a in state['assets'] if a['id']==out['location']['assetId']);path=r.projects.store.directory(pid)/asset['storageKey']
    streams=json.loads(subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',str(path)],check=True,capture_output=True).stdout)['streams']
    assert streams[0]['codec_name']=='h264' and streams[0]['r_frame_rate']=='30/1' and streams[1]['codec_name']=='aac' and streams[1]['sample_rate']=='48000'
    assert asset['metadata']['width']==120 and asset['metadata']['height']==80 and current(r,pid,n['id'])==source_before
    call=records(h,'tool_call')[-1];assert r.agent_tools.execute(pid,h['run']['runId'],call['id'])==out and r.projects.read(pid)==state
    r.projects.close(pid);assert r.projects.read(pid)==state


def test_render_basis_is_distinct_and_stale_or_empty_plan_never_submits(runtime):
    r=runtime;pid=r.projects.create('渲染预检边界')['id'];h=agent(r,pid);nid,n=small_timeline(r,pid,h);base=ok(h,'timeline_get',dict(nodeId=nid))
    wrong=invoke(h,'timeline_render',dict(nodeId=nid,basisRef=base['basisRef']));assert wrong['error']['code']=='AGENT_BASIS_INVALID'
    plan=ok(h,'timeline_plan',dict(nodeId=nid));row=base['data']['items'][0];public_edit(r,pid,nid,dict(key='duration',clipId=row['clipId'],duration=TICKS))
    stale=invoke(h,'timeline_render',dict(nodeId=nid,basisRef=plan['basisRef']));assert stale['error']['code']=='INPUT_CHANGED' and not r.projects.read(pid)['jobs']
    asset=next(a for a in r.projects.read(pid)['assets'] if a['id']==row['assetId']);(r.projects.store.directory(pid)/asset['storageKey']).unlink()
    invalid=ok(h,'timeline_plan',dict(nodeId=nid));assert not invalid['data']['canRender'] and invalid['data']['issueCount']==1 and invalid['basisRef'] is None


@pytest.mark.parametrize('changed',['delivery','nodeId','expectedVersions'])
def test_render_recovery_rejects_changed_original_request(runtime,changed):
    from uuid import uuid4
    from .test_agent_tools import pending
    r=runtime;pid=r.projects.create('导出恢复参数核对')['id'];h=agent(r,pid);nid,_=small_timeline(r,pid,h)
    plan=ok(h,'timeline_plan',dict(nodeId=nid));args=dict(nodeId=nid,basisRef=plan['basisRef'])
    run=h['run'];call=pending(h,'timeline_render',args)
    command=r.agent_tools.timeline.envelope(pid,run['runId'],call['id'],'timeline_render',args)
    if changed=='expectedVersions':command['expectedVersions']=[]
    else:command['payload'][changed]='download' if changed=='delivery' else str(uuid4())
    r.assistant.dispatch_tool(pid,run['runId'],call['id'])
    r.assistant.prepare_operation(pid,run['runId'],call['id'],sub_index=0,envelope=command)
    with pytest.raises(ContractError,match='AGENT_RECORD_MISMATCH'):
        r.agent_tools.timeline.write(pid,run['runId'],call['id'],run,'timeline_render',args)
    assert not r.projects.read(pid)['jobs'] and len(r.projects.read(pid)['nodes'])==2


def test_render_submit_only_explicit_cancel_and_original_media_are_retained(runtime):
    r=runtime;pid=r.projects.create('导出取消')['id'];h=agent(r,pid);nid,n=small_timeline(r,pid,h);out=render_agent(h,nid,wait=False)
    assert out['data']['waitResult'] is None and out['location'] is None
    task=ok(h,'job_get',dict(jobId=out['data']['jobId']));ok(h,'job_cancel',dict(jobId=out['data']['jobId'],basisRef=task['basisRef']))
    assert r.projects.read(pid)['jobs'][0]['status']=='cancelled' and len(r.projects.read(pid)['assets'])==1


def test_inflight_render_freezes_old_document_and_keeps_output_without_adopting(runtime):
    from dataclasses import replace
    from threading import Event
    from concurrent.futures import ThreadPoolExecutor
    r=runtime;pid=r.projects.create('在途成片冻结')['id'];h=agent(r,pid);nid,n=small_timeline(r,pid,h);ready,release=Event(),Event();profile=r.jobs.executors._profiles['local.timeline']
    def held(ctx):ready.set();assert release.wait(20);profile.execute(ctx)
    r.jobs.executors._profiles['local.timeline']=replace(profile,execute=held);r.jobs.start()
    try:
        with ThreadPoolExecutor(1) as pool:
            future=pool.submit(render_agent,h,nid);assert ready.wait(15);clip=get(r,pid,nid)['document']['data']['visualTrack']['clips'][0]
            public_edit(r,pid,nid,dict(key='duration',clipId=clip['id'],duration=TICKS));release.set();out=future.result(timeout=20)
        assert out['data']['waitResult']['outcome']=='completed' and not out['data']['waitResult']['tasks'][0]['currentOutputAdopted']
        assert current(r,pid,nid)['currentResultVersionId'] is None and len(r.projects.read(pid)['assets'])==2
    finally:release.set()


def test_compact_model_id_descriptors_do_not_weaken_authoritative_arguments(runtime):
    import json
    from opendirector_backend.modules.assistant.tools import DEFINITIONS
    r=runtime;reg=r.agent_tools.registry;catalog=reg.describe()
    assert {tool['name'] for tool in catalog['tools']}=={tool[0] for tool in DEFINITIONS}
    wire=[dict(type='function',function=dict(name=t['name'],description=t['description'],parameters=t['inputSchema'])) for t in catalog['tools']]
    # The current motion and library tools add bounded arguments, not source bundles.
    # The 51 registered tools currently occupy about 38 KB after library integration.
    assert len(json.dumps(wire,ensure_ascii=False,separators=(',',':')).encode())<40000
    with pytest.raises(ContractError):reg.arguments('timeline_get',json.dumps(dict(nodeId='ABCDEF00-0000-4000-8000-000000000001')))
    with pytest.raises(ContractError):reg.arguments('timeline_get',json.dumps(dict(nodeId='00000000-0000-4000-8000-000000000001',limit=41)))
