"""Atomic timeline use cases, durable undo and fixed source intake."""
from copy import deepcopy
from contextlib import ExitStack
from uuid import uuid4

from opendirector_contracts import ContractError
from ...kernel.commands import COMMANDS, CommandDefinition
from ..canvas.commands import location, update
from ..canvas.naming import NodeNames
from ..projects.records import ProjectView
from ..projects.service import utc_now
from ..media.document_history import record_version as _version
from .rules import (FRAME, SAMPLE, TICKS, DEFAULT_DURATION, MAX_AUDIO_TRACKS, capabilities, default_output,
                    edit_interval, media_span, normalize_text, reconcile_output, require,
                    source_ticks, ticks, validate_source, motion_span, fit_motion, validate_motion_transform)
from .storage import timeline_duration


def owned(state, node_id):
    node = next((n for n in state['nodes'] if n['id'] == node_id), None)
    require(node is not None and node['kind'] == 'timeline', 'NOT_FOUND', '时间线节点不存在。')
    document = next(d for d in state['editorDocuments'] if d['id'] == node['binding']['documentId'])
    subtitle = next(d for d in state['editorDocuments'] if d['id'] in document['data']['subtitleDocumentIds'])
    return node, document, subtitle


def entries(data, sub):
    start = 0
    for clip in data['visualTrack']['clips']:
        yield clip, data['visualTrack']['clips'], clip['kind'], start
        start += clip.get('durationFrames', 0)*FRAME if clip['kind'] in ('image', 'color') else ((clip['sourceOut']-clip['sourceIn']+FRAME-1)//FRAME)*FRAME
    for track in data['audioTracks']:
        for clip in track['clips']:
            yield clip, track['clips'], 'audio', clip['start']
    for clip in data['motionTrack']['clips']:
        yield clip, data['motionTrack']['clips'], 'motion', clip['start']
    for cue in sub['cues']:
        yield cue, sub['cues'], 'text', cue['start']


def reconcile_audio_tracks(data, before, *, remove_emptied=False):
    if remove_emptied:
        occupied = {track['id'] for track in before['audioTracks'] if track['clips']}
        data['audioTracks'] = [track for track in data['audioTracks'] if track['clips'] or track['id'] not in occupied]
    for index, track in enumerate(data['audioTracks'], 1):
        track['name'] = f'音频{index}'


def source_relations(state, document, subtitle):
    present = {n['id'] for n in state['nodes']}
    grouped = {}
    for clip, _, _, _ in entries(document['data'], subtitle['data']):
        source = clip.get('source')
        if source and source['nodeId'] in present:
            grouped.setdefault(source['nodeId'], []).append(clip['id'])
    return grouped


def _bookmark(state, doc, sub):
    def find(d):
        return next(v['id'] for v in state['documentVersions'] if v['documentId'] == d['id'] and v['documentRevision'] == d['revision'])
    return {'timelineVersionId': find(doc), 'subtitleVersionId': find(sub)}


class Timelines:
    def __init__(self, projects, assets, types):
        self.projects, self.assets, self.types = projects, assets, types

    def versions(self, command, tx):
        n, d, s = owned(tx.snapshot(), command['payload']['nodeId'])
        result = {('node', n['id']), ('editor_document', d['id']), ('editor_document', s['id'])}
        op = command['payload']['operation']
        if op['key'] == 'add': result.add(('node', op['sourceNodeId']))
        if op['key'] == 'source.update':
            clip = next((c for c, _, _, _ in entries(d['data'], s['data']) if c['id'] == op['clipId']), None)
            require(clip is not None and 'source' in clip, 'NOT_FOUND', '来源不存在。')
            result.add(('node', clip['source']['nodeId']))
        return result

    def create(self, tx, command, *, source_node_id=None):
        p = command['payload']; size = deepcopy(self.types.get('timeline')['sizing']['initialSize']); now = utc_now(); nid, did, sid = (str(uuid4()) for _ in range(3))
        title = NodeNames(tx.snapshot()['nodes']).take(self.types.get('timeline'), p.get('title'))
        node = {'id': nid, 'projectId': command['projectId'], 'schemaVersion': 1, 'revision': 1,
            'createdAt': now, 'updatedAt': now, 'kind': 'timeline', 'title': title,
            'presentation': {**p['position'], **size, 'initialSize':deepcopy(size),'zIndex': 0, 'groupId': None, 'visible': True},
            'locked': False, 'binding': {'role': 'editor', 'documentId': did},
            'currentResultVersionId': None, 'selectionRevision': 0, 'runEpoch': 0}
        common = {'projectId': command['projectId'], 'schemaVersion': 1, 'revision': 1,
                  'ownerNodeId': nid, 'createdAt': now, 'updatedAt': now}
        doc = {**common, 'id': did, 'kind': 'timeline', 'data': {'ticksPerSecond': TICKS,
            'output': default_output(), 'visualTrack': {'id': str(uuid4()), 'clips': [], 'volume': 1, 'muted': False},
            'motionTrack': {'id': str(uuid4()), 'clips': []}, 'outputInitialized': False,
            'audioTracks': [], 'subtitleDocumentIds': [sid], 'burnSubtitleDocumentId': sid,
            'undoStack': [], 'redoStack': []}}
        from .fonts import default_style
        sub = {**common, 'id': sid, 'kind': 'subtitle', 'data': {'ticksPerSecond': TICKS,
            'language': 'zh-CN', 'defaultStyle': default_style(), 'cues': []}}
        if source_node_id:
            self.add(tx.snapshot(), doc['data'], sub['data'], {'key': 'add', 'sourceNodeId': source_node_id})
            doc['data'] = reconcile_output(doc['data'], {a['id']: a for a in tx.snapshot()['assets']})
        from .layout import overview_height
        node['presentation']['height']=overview_height(doc['data'],[sub],self.types.get('timeline')['sizing']['timelineLayout'])
        tx.insert('nodes', node)
        for d in [doc, sub]:
            tx.insert('editorDocuments', d); _version(tx, d, command['operationId'])
        return location(nid)

    def read(self, state, node_id):
        n, d, s = owned(state, node_id)
        return {'nodeId': n['id'], 'node': n, 'document': d, 'subtitle': s,
            'expectedVersions': [{'objectType': kind, 'id': value['id'], 'revision': value['revision']}
                for kind, value in [('node', n), ('editor_document', d), ('editor_document', s)]],
            'duration': timeline_duration(d, ProjectView(state)), 'capabilities': capabilities()}

    def plan(self,state,node_id):
        from .plan import compile_plan
        _,document,subtitle=owned(state,node_id)
        assets={a['id']:a for a in state['assets']}
        availability={}
        for identity in {c['asset']['assetId'] for c,_,_,_ in entries(document['data'],subtitle['data']) if 'asset' in c}:
            try:
                content=self.assets.open_content(state['project']['id'],identity,state=state);content.close()
                with self.motion_dependencies(state, assets[identity]): pass
            except ContractError as error:availability[identity]=error.code
        return compile_plan(document,subtitle,assets,availability=availability)

    def prepare(self, command, _fingerprint):
        op=command['payload']['operation'];key=op['key']
        if key not in {'add','add_asset','source.update'}:return None
        state=self.projects.read(command['projectId'])
        if key=='source.update':
            _,doc,sub=owned(state,command['payload']['nodeId'])
            clip=next((c for c,_,_,_ in entries(doc['data'],sub['data']) if c['id']==op['clipId']),None)
            require(clip is not None and 'source' in clip,'NOT_FOUND','来源不存在。')
            op={'sourceNodeId':clip['source']['nodeId']}
        if key=='add_asset':
            asset,content=self.asset(state,op['assetId']);source=None
        else:asset,content,source=self.source(state,op)
        try: resources = self.motion_dependencies(state, asset)
        except BaseException: content.close(); raise
        return {'asset':asset,'content':content,'source':source,'resources':resources}

    def release(self, prepared):
        if prepared:
            prepared['content'].close(); prepared['resources'].close()

    def motion_dependencies(self, state, asset):
        resources = ExitStack()
        try:
            if asset['kind'] == 'motion':
                for ref in asset['metadata']['dependencies']:
                    content = self.assets.open_content(state['project']['id'], ref['assetId'], state=state)
                    resources.callback(content.close)
                    require(content.fingerprint == ref['fingerprint'], 'INPUT_CHANGED', '动效依赖素材身份已变化。')
            return resources
        except BaseException: resources.close(); raise

    def asset(self, state, identity, prepared=None):
        if prepared and prepared['asset']['id']==identity:return prepared['asset'],prepared['content']
        asset = next((a for a in state['assets'] if a['id'] == identity), None)
        require(asset is not None, 'NOT_FOUND', '素材不存在。')
        content = self.assets.open_content(state['project']['id'], identity, state=state)
        return asset, content

    def source(self, state, op, prepared=None):
        node = next((n for n in state['nodes'] if n['id'] == op['sourceNodeId']), None)
        require(node is not None, 'NOT_FOUND', '来源节点不存在。')
        result = next((r for r in state['resultVersions'] if r['id'] == node['currentResultVersionId']), None)
        validate_source(node, next((a for a in state['assets'] if result and a['id'] == result['asset']['assetId']), None))
        if op.get('sourceResultVersionId'):
            require(result['id'] == op['sourceResultVersionId'], 'VERSION_CONFLICT', '来源当前版本已变化。')
        if prepared:
            require(prepared['source']['resultVersionId']==result['id'],'VERSION_CONFLICT','来源当前版本已变化。')
        asset, content = self.asset(state, result['asset']['assetId'],prepared)
        return asset, content, {'nodeId': node['id'], 'resultVersionId': result['id'], 'title': node['title'], 'kind': node['kind']}

    def track(self, data, identity=None):
        if identity:
            track = next((t for t in data['audioTracks'] if t['id'] == identity), None)
            require(track is not None, 'NOT_FOUND', '音频轨不存在。')
            return track
        if not data['audioTracks']:
            data['audioTracks'].append({'id': str(uuid4()), 'name': '音频1', 'muted': False, 'volume': 1, 'clips': []})
        return data['audioTracks'][0]

    def add(self, state, data, sub, op, prepared=None):
        if op['key'] == 'add': asset, content, source = self.source(state, op,prepared)
        else:
            asset, content = self.asset(state, op['assetId'],prepared)
            old = next((c for c, _, _, _ in entries(data, sub) if c.get('asset', {}).get('assetId') == asset['id']), None)
            require(old is not None, 'TIMELINE_SOURCE_UNAVAILABLE', '只能重复加入当前时间线已使用的素材版本。')
            source = deepcopy(old.get('source'))
        try: text = content.handle.read().decode('utf-8') if asset['kind'] == 'text' else None
        finally: content.close()
        fixed = {'assetId': asset['id'], 'kind': asset['kind'], 'fingerprint': asset['fingerprint']}
        clip = {'id': str(uuid4()), 'asset': fixed}
        if source: clip['source'] = source
        kind = asset['kind']
        require(not ('trackId' in op and kind != 'audio') and not ('index' in op and kind not in ('image', 'video'))
                and not ('start' in op and kind in ('image', 'video')), 'TIMELINE_OPERATION_UNSUPPORTED', '来源不支持指定的轨道或时间参数。')
        if kind == 'image':
            clip.update(kind=kind, durationFrames=DEFAULT_DURATION//FRAME, fit='contain')
        elif kind in ('video', 'audio'):
            end = int(source_ticks(asset['metadata']))
            if kind == 'audio': end = end//SAMPLE*SAMPLE
            clip.update(sourceIn=0, sourceOut=end, speed={'numerator': 1, 'denominator': 1}, volume=1, muted=False)
            media_span(clip, asset['metadata'], audio=kind == 'audio')
            if kind == 'video': clip.update(kind=kind, fit='contain')
        if kind in ('image', 'video'):
            data['visualTrack']['clips'].insert(min(op.get('index', len(data['visualTrack']['clips'])), len(data['visualTrack']['clips'])), clip)
        elif kind == 'audio':
            track = self.track(data, op.get('trackId'))
            end = max((c['start'] + c['sourceOut'] - c['sourceIn'] for c in track['clips']), default=0)
            clip['start'] = op.get('start', end)
            track['clips'].append(clip)
        elif kind == 'motion':
            with self.motion_dependencies(state, asset): pass
            clip.update(sourceIn=0, sourceOut=int(source_ticks(asset['metadata'])),
                        start=op.get('start', max((c['start'] + c['sourceOut'] - c['sourceIn'] for c in data['motionTrack']['clips']), default=0)),
                        transform={'x': 0, 'y': 0, 'scale': 1})
            motion_span(clip, asset['metadata'])
            data['motionTrack']['clips'].append(clip)
            # Initialize the output before the once-only intake fit.
            initialized = reconcile_output(data, {a['id']: a for a in state['assets']})
            data.update(output=initialized['output'], outputInitialized=initialized['outputInitialized'])
            clip['transform'] = fit_motion(data['output'], asset['metadata'])
        else:
            end = max((c['end'] for c in sub['cues']), default=0)
            start = op.get('start', end)
            clip.update(start=start, end=start+DEFAULT_DURATION, text=normalize_text(text))
            from .fonts import layout
            layout(clip['text'],data['output'],sub['defaultStyle'])
            sub['cues'].append(clip)

    def apply(self, tx, command, prepared=None):
        state = tx.snapshot(); n, doc, subtitle = owned(state, command['payload']['nodeId'])
        require(not n['locked'], 'NODE_LOCKED', '时间线已锁定。')
        op = command['payload']['operation']; key = op['key']
        data, sub = deepcopy(doc['data']), deepcopy(subtitle['data'])
        bookmark = _bookmark(state, doc, subtitle)
        if key in ('undo', 'redo'):
            stack = data.get('undoStack' if key == 'undo' else 'redoStack', [])
            require(bool(stack), 'TIMELINE_HISTORY_EMPTY', '没有可撤销或重做的操作。')
            target = stack[-1]; versions = {v['id']: v for v in state['documentVersions']}
            restored = deepcopy(versions[target['timelineVersionId']]['data'])
            sub = deepcopy(versions[target['subtitleVersionId']]['data'])
            if key == 'undo': restored.update(undoStack=stack[:-1], redoStack=[*data.get('redoStack', []), bookmark][-100:])
            else: restored.update(redoStack=stack[:-1], undoStack=[*data.get('undoStack', []), bookmark][-100:])
            data = restored
        else:
            self.mutate(state, data, sub, op,prepared)
        reconcile_audio_tracks(data, doc['data'], remove_emptied=key in ('remove', 'source.remove'))
        if key not in ('undo', 'redo'):
            if data==doc['data'] and sub==subtitle['data']:return location(n['id'])
            data.update(undoStack=[*data.get('undoStack', []), bookmark][-100:], redoStack=[])
        if key in ('subtitle.edit','source.update'):
            from .fonts import layout
            for cue in sub['cues']:layout(cue['text'],data['output'],sub['defaultStyle'])
        sub['cues'].sort(key=lambda c: (c['start'], c['id']))
        for track in data['audioTracks']: track['clips'].sort(key=lambda c: (c['start'], c['id']))
        data['motionTrack']['clips'].sort(key=lambda c: (c['start'], c['id']))
        data = reconcile_output(data, {a['id']: a for a in state['assets']})
        for original, value in [(doc, data), (subtitle, sub)]:
            updated = {**original, 'data': value, 'revision': original['revision']+1, 'updatedAt': utc_now()}
            tx.update('editorDocuments', updated, original['revision']); _version(tx, updated, command['operationId'])
        normalized=self.projects.store.registry.normalize_record('nodes',n,ProjectView(tx.snapshot()))
        update(tx, 'nodes', n, {'runEpoch': n['runEpoch']+1,'presentation':normalized['presentation']})
        return location(n['id'])

    def mutate(self, state, data, sub, op, prepared=None):
        key = op['key']
        if key in ('add', 'add_asset'): return self.add(state, data, sub, op,prepared)
        if key == 'source.remove':
            found = [(c, rows) for c, rows, _, _ in entries(data, sub) if c.get('source', {}).get('nodeId') == op['sourceNodeId']]
            require(len(found) == op['confirmedCount'], 'IMPACT_CHANGED', '来源使用数量已变化，请重新确认。')
            for c, rows in found: rows.remove(c)
            return
        if key.startswith('track.'):
            if key == 'track.add':
                require(len(data['audioTracks']) < MAX_AUDIO_TRACKS, 'AUDIO_TRACK_LIMIT', '最多支持3条音轨。')
                data['audioTracks'].append({'id': str(uuid4()), 'name': f'音频{len(data["audioTracks"])+1}', 'volume': 1, 'muted': False, 'clips': []})
                return
            track = self.track(data, op['trackId'])
            if key == 'track.remove':
                require(not track['clips'] or op.get('confirmed'), 'CONFIRMATION_REQUIRED', '该音轨包含片段，请确认删除。')
                data['audioTracks'].remove(track)
            else:
                data['audioTracks'].remove(track); data['audioTracks'].insert(min(op['index'], len(data['audioTracks'])), track)
            return
        if key == 'volume' and op.get('trackId'):
            require(not op.get('clipId'), 'INVALID_ARGUMENT', '只能选择一个音量操作对象。')
            track = data['visualTrack'] if op['trackId'] == data['visualTrack']['id'] else self.track(data, op['trackId'])
            track.update(volume=op['volume'], muted=op['muted']); return
        found = next((row for row in entries(data, sub) if row[0]['id'] == op.get('clipId')), None)
        require(found is not None, 'NOT_FOUND', '片段不存在。')
        clip, rows, kind, start = found
        span = (clip['end']-start if kind == 'text' else clip['durationFrames']*FRAME if kind == 'image' else clip['sourceOut']-clip['sourceIn'])
        if kind == 'video': span = ((span+FRAME-1)//FRAME)*FRAME
        if key == 'remove': rows.remove(clip)
        elif key == 'reorder':
            require(kind in ('image', 'video'), 'TIMELINE_OPERATION_UNSUPPORTED', '此排序操作只适用于画面轨。')
            rows.remove(clip); rows.insert(min(op['index'], len(rows)), clip)
        elif key == 'move':
            require(kind in ('audio', 'text', 'motion'), 'TIMELINE_OPERATION_UNSUPPORTED', '画面片段请使用排序。')
            ticks(op['start'])
            if kind == 'motion':
                require('trackId' not in op, 'TIMELINE_OPERATION_UNSUPPORTED', '动效使用固定的独立轨道。')
                clip['start'] = op['start']
            elif kind == 'text': clip.update(start=op['start'], end=op['start']+span)
            else:
                target = self.track(data, op.get('trackId')) if op.get('trackId') else next(t for t in data['audioTracks'] if clip in t['clips'])
                rows.remove(clip); clip['start'] = op['start']; target['clips'].append(clip)
        elif key == 'duration':
            require(kind in ('image', 'text'), 'TIMELINE_OPERATION_UNSUPPORTED', '只有图片和字幕使用持续时间。')
            require(op['duration'] >= FRAME and op['duration'] % FRAME == 0, 'TIMELINE_TOO_SHORT', '持续时间须为至少一个完整输出帧。')
            if kind == 'image': clip['durationFrames'] = op['duration']//FRAME
            else: clip['end'] = start+op['duration']
        elif key == 'trim':
            require(kind in ('video', 'audio', 'motion'), 'TIMELINE_OPERATION_UNSUPPORTED', '该操作只接受视频、音频或动效。')
            clip.update(sourceIn=op['sourceIn'], sourceOut=op['sourceOut'])
            if 'start' in op:
                require(kind in ('audio','motion'),'TIMELINE_OPERATION_UNSUPPORTED','只有独立音频或动效裁剪可以同时调整开始时间。')
                clip['start']=op['start']
        elif key in ('split', 'trim_left', 'trim_right'):
            left, right = edit_interval(kind, start, start+span, op['position'], key)
            if key == 'split':
                other = deepcopy(clip); other['id'] = str(uuid4())
                cut = clip['sourceIn']+left
                other['sourceIn'] = cut; clip['sourceOut'] = cut
                if kind in ('audio', 'motion'): other['start'] = op['position']
                rows.insert(rows.index(clip)+1, other)
            elif kind == 'text':
                clip['start' if key == 'trim_left' else 'end'] = op['position']
            elif kind == 'image': clip['durationFrames'] = (right if key == 'trim_left' else left)//FRAME
            elif key == 'trim_left':
                clip['sourceIn'] += left
                if kind in ('audio', 'motion'): clip['start'] = op['position']
            else: clip['sourceOut'] = clip['sourceIn']+left
        elif key == 'subtitle.edit':
            require(kind == 'text', 'TIMELINE_OPERATION_UNSUPPORTED', '请选择字幕。'); clip['text'] = normalize_text(op['text'])
        elif key == 'subtitle.time':
            require(kind == 'text', 'TIMELINE_OPERATION_UNSUPPORTED', '请选择字幕。'); clip.update(start=op['start'], end=op['end'])
        elif key == 'volume':
            require(kind in ('video', 'audio'), 'TIMELINE_OPERATION_UNSUPPORTED', '该片段没有可调声音。'); clip.update(volume=op['volume'], muted=op['muted'])
        elif key == 'transform':
            require(kind == 'motion', 'TIMELINE_OPERATION_UNSUPPORTED', '整体变换只适用于动效片段。')
            validate_motion_transform(op['transform'])
            clip['transform'] = deepcopy(op['transform'])
        elif key == 'source.update':
            require('source' in clip, 'TIMELINE_SOURCE_UNAVAILABLE', '片段没有可更新的节点来源。')
            asset, content, source = self.source(state, {'sourceNodeId': clip['source']['nodeId']},prepared)
            try:
                require(asset['kind'] == ('text' if kind == 'text' else kind), 'TIMELINE_SOURCE_KIND', '新来源类型不匹配。')
                if kind in ('video', 'audio'): media_span(clip, asset['metadata'], audio=kind == 'audio')
                if kind == 'motion': motion_span(clip, asset['metadata'])
                if kind == 'text': clip['text'] = normalize_text(content.handle.read().decode('utf-8'))
            finally: content.close()
            clip.update(asset={'assetId': asset['id'], 'kind': asset['kind'], 'fingerprint': asset['fingerprint']}, source=source)
        else: raise ContractError('TIMELINE_OPERATION_UNSUPPORTED', '不支持该编辑操作。')

    def definitions(self):
        return [CommandDefinition('timeline.create', COMMANDS+'TimelineCreateCommand', self.create),
                CommandDefinition('timeline.edit', COMMANDS+'TimelineEditCommand', self.apply, self.versions,prepare=self.prepare,release_prepared=self.release)]
