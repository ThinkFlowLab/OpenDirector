"""Ordered user input; labels are presentation, identities remain explicit."""
from copy import deepcopy
from .rules import require, encoded


def empty_draft():
    return dict(parts=[], modelId=None, mode='write')


def resolve_parts(parts):
    text=[];references=[];skill=None;libraries=[]
    for part in parts:
        if part['type']=='text':text.append(part['text'])
        elif part['type']=='reference':
            text.append('【参考：'+part['label']+'】')
            ref=dict(nodeId=part['nodeId'],resultVersionId=None)
            if ref not in references:references.append(ref)
        elif part['type']=='motion_library':
            selected=dict(libraryId=part['libraryId'],version=part['version'])
            if selected not in libraries:libraries.append(selected)
            text.append('【动效库：'+part['label']+'】')
        else:
            require(skill is None,'AGENT_INPUT_INVALID','每次输入只能选择一个技能。')
            skill=dict(skillId=part['skillId'],version=part['version'])
            text.append('【技能：'+part['label']+'】')
    require(len(references)+len(libraries)<=64,'AGENT_INPUT_INVALID','单次最多引用 64 个节点或动效库版本。')
    return dict(text=''.join(text),references=references,skill=skill,**(dict(motionLibraries=libraries) if libraries else {}))


def check_parts(request):
    if 'parts' not in request:return
    resolved=resolve_parts(request['parts'])
    require(request['text']==resolved['text'] and request['references']==resolved['references'] and
            request.get('skill')==resolved['skill'] and request.get('motionLibraries',[])==resolved.get('motionLibraries',[]),
            'AGENT_INPUT_INVALID','正文、标签和正式引用选择不一致。')


def check_draft(value):
    resolve_parts(value['parts'])
    require(len(encoded(value).encode())<=256*1024,'AGENT_DRAFT_TOO_LARGE','助手草稿超过 256 KiB。')
    return deepcopy(value)
