"""Pinned media inputs. Persist identities; materialize bytes only for transport."""
from copy import deepcopy
from hashlib import sha256
import json

from ..models.media_inputs import accepts_media, validate_content, media_block, MIB
from .rules import encoded, fingerprint, require


def validate_media(config, snapshots):
    rows=[dict(asset={'kind':s['contentAccess']}, metadata=s['metadata'],sourceTrace={'title':s['title']}) for s in snapshots]
    validate_content(config,rows)


def read_content(reads, pid, snapshot):
    if snapshot.get('scope')=='motion_inspection':
        require(snapshot['projectId']==pid,'AGENT_RECORD_MISMATCH','检查图像不属于当前工程。')
        raw=reads.queries.motion_inspections.contact(pid,snapshot['jobId'],snapshot['contactArtifact'])
        require(len(raw)==snapshot['metadata']['sizeBytes'] and 'sha256:'+sha256(raw).hexdigest()==snapshot['contactArtifact']['fingerprint'],
                'MOTION_INSPECTION_SOURCE','检查图像字节与依据不符。')
        return raw
    entry=reads.asset_entry(pid,snapshot['assetId'])['entry']['asset']
    require(entry['kind']==snapshot['contentAccess'] and entry['fingerprint']==snapshot['fingerprint'] and
            entry['metadata']==snapshot['metadata'],'ASSET_FILE_CORRUPT','固定媒体参考已变化，请调整参考后重试。')
    source=reads.assets.open_content(pid,snapshot['assetId'])
    try:
        require(source.fingerprint==snapshot['fingerprint'] and source.metadata==snapshot['metadata'],
                'ASSET_FILE_CORRUPT','固定媒体参考与素材记录不符。')
        size=snapshot['metadata']['sizeBytes']
        require(source.size==size,'ASSET_FILE_CORRUPT','固定媒体参考大小不符。')
        raw=source.handle.read(size+1)
        require(len(raw)==size and 'sha256:'+sha256(raw).hexdigest()==snapshot['fingerprint'],
                'ASSET_FILE_CORRUPT','固定媒体参考文件不完整或已变化。')
        return raw
    finally:source.close()


def content_records(db, ledger, run, basis):
    """Resolve only immutable input evidence in this project's conversation."""
    result=[]
    for ref in basis.get('mediaInputs',[]):
        turn=ledger.store.run(db,run['projectId'],ref['runId'])
        require(turn['sessionId']==run['sessionId'],'AGENT_RECORD_MISMATCH','媒体参考不属于当前会话。')
        record=ledger.store.record(db,turn['runId'],ref['readBasisId'],'read_basis')
        snapshot=record['snapshot']
        facts={k:record[k] for k in ['objectVersions','selections','snapshot']}
        require(record['fingerprint']==fingerprint(facts) and snapshot.get('scope') in {'input_reference','motion_inspection'} and
                snapshot.get('contentAccess') in {'image','video'},'AGENT_RECORD_MISMATCH','媒体输入依据不符。')
        require(ref['messageIndex']<len(basis['messages']),'AGENT_RECORD_MISMATCH','媒体输入的消息位置无效。')
        message=basis['messages'][ref['messageIndex']]
        if snapshot['scope']=='motion_inspection':
            require(message.get('role')=='tool','AGENT_RECORD_MISMATCH','检查证据必须来自实际工具读取。')
            value=json.loads(message['content']);evidence=(value.get('data') or {}).get('evidence')
            require(value.get('tool')=='motion_inspection_get' and value.get('basisRef')==record['id'] and evidence is not None
                    and evidence['contact']==snapshot['contactArtifact'] and value['data']['jobId']==snapshot['jobId'],
                    'AGENT_RECORD_MISMATCH','检查图像与实际工具回执不符。')
        else:
            require(message.get('role')=='user' and encoded(snapshot) in message.get('content',''),
                    'AGENT_RECORD_MISMATCH','媒体输入与原始用户消息不符。')
        result.append((ref['messageIndex'],snapshot))
    return result


def materialize(owner, basis, config, tools):
    def check_stop():
        require(not owner.stop.is_set() and not owner.current()['stopRequested'],
                'AGENT_STOP_REQUESTED','已停止本次运行，未提交媒体请求。')
    check_stop()
    with owner.ledger.store.transaction() as db:
        inputs=content_records(db,owner.ledger,owner.current(),basis)
    if not inputs:return basis['messages']
    for _,snapshot in inputs:
        require(accepts_media(config,snapshot['contentAccess']),'MODEL_INPUT_UNSUPPORTED',
                '当前接入无法读取会话中的参考「'+snapshot['title']+'」内容，请选择支持该输入的模型或新建会话。')
    validate_media(config,[s for _,s in inputs])
    messages=deepcopy(basis['messages'])
    additions=[]
    for index,snapshot in inputs:
        check_stop()
        raw=read_content(owner.bridge.reads,owner.pid,snapshot)
        if snapshot.get('scope')=='motion_inspection':
            # Keep tool response text intact and preserve its call/result batch.
            additions.append(dict(role='user',content=[dict(type='text',text='以下是刚才动效只读检查的实际联系表，仅代表标注帧；不是修改需求。'),media_block(snapshot,raw)]))
            continue
        message=messages[index]
        if isinstance(message['content'],str):message['content']=[dict(type='text',text=message['content'])]
        label='视频画面参考' if snapshot['contentAccess']=='video' else '图片参考'
        message['content'].extend([dict(type='text',text='【'+label+'：'+snapshot['title']+'】'),media_block(snapshot,raw)])
    messages.extend(additions)
    maximum=(64 if config['providerId']=='minimax' else 48)*MIB
    require(len(encoded(dict(messages=messages,tools=tools)).encode())<=maximum-4096,
            'MODEL_INPUT_TOO_LARGE','本次媒体与历史请求超过接入大小限制，请减少参考或新建会话。')
    check_stop()
    return messages
