from copy import deepcopy
from io import BytesIO
import struct
import zlib
from uuid import uuid4

import pytest
from opendirector_local.bootstrap import create_runtime
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.modules.projects.service import utc_now


def png(width=16,height=9):
    def chunk(kind,data):
        value=kind+data;return struct.pack('!I',len(data))+value+struct.pack('!I',zlib.crc32(value))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\x50\x90\x60'*width)*height))+chunk(b'IEND',b'')


@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.projects.close_all()


def request(pid,key,payload,versions=()):return {'contractVersion':1,'projectId':pid,'operationId':str(uuid4()),'command':key,'payload':payload,'expectedVersions':list(versions)}
def version(n,kind='node'):return {'objectType':kind,'id':n['id'],'revision':n['revision']}
def create(r,kind='text',pid=None):
    pid=pid or r.projects.create('内容测试')['id']
    out=r.commands.submit(request(pid,'node.create',{'kind':kind,'title':kind,'position':{'x':20,'y':30}}))
    return pid,next(n for n in r.projects.read(pid)['nodes'] if n['id']==out['location']['nodeId'])
def current(r,pid,nid):return next(n for n in r.projects.read(pid)['nodes'] if n['id']==nid)
def text_request(pid,n,text,token=None,fmt='plain'):
    return request(pid,'node.save_text',{'nodeId':n['id'],'text':text,'format':fmt,'importToken':token,
        'baseResultVersionId':n['currentResultVersionId'],'baseSelectionRevision':n['selectionRevision']},[version(n)])


@pytest.mark.parametrize('origin',['ui','cli','agent'])
def test_text_versions_no_change_selection_and_reopen(runtime,origin):
    r=runtime;pid,n=create(r);before=r.projects.read(pid)
    empty=text_request(pid,n,'');unchanged=r.commands.submit(empty,origin=origin)
    assert unchanged['outcome']=='applied' and unchanged['changes']==[]
    assert unchanged['location']['resultVersionId'] is None and r.projects.read(pid)==before
    assert r.commands.submit(empty,origin=origin)==unchanged
    one=text_request(pid,n,'第一版\n')
    out=r.commands.submit(one,origin=origin);assert out['outcome']=='applied',out
    assert r.commands.submit(one,origin=origin)==out
    first=current(r,pid,n['id']);state=r.projects.read(pid)
    same=r.commands.submit(text_request(pid,first,'第一版\n'),origin=origin)
    assert same['changes']==[] and r.projects.read(pid)==state
    two=r.commands.submit(text_request(pid,first,''),origin=origin);assert two['outcome']=='applied'
    latest=current(r,pid,n['id']);assert latest['selectionRevision']==2
    cleared=r.projects.read(pid)
    assert r.commands.submit(text_request(pid,latest,''),origin=origin)['changes']==[]
    assert r.projects.read(pid)==cleared
    chosen=r.commands.submit(request(pid,'node.select_result',{'nodeId':n['id'],'resultVersionId':first['currentResultVersionId']},[version(latest)]),origin=origin)
    assert chosen['outcome']=='applied'
    state=r.projects.read(pid);assert len(state['resultVersions'])==2 and len(state['adoptionRecords'])==3
    assert current(r,pid,n['id'])['currentResultVersionId']==first['currentResultVersionId']
    r.projects.close_all();assert r.projects.open(pid).snapshot()==state


@pytest.mark.parametrize('fmt',['plain','markdown'])
def test_empty_text_import_does_not_create_first_result(runtime,fmt):
    r=runtime;pid,n=create(r);upload=r.assets.upload(pid,'text',BytesIO(b''))
    before=r.projects.read(pid)
    out=r.commands.submit(text_request(pid,n,'',upload['importToken'],fmt))
    assert out['outcome']=='applied' and out['changes']==[]
    assert out['location']['resultVersionId'] is None and r.projects.read(pid)==before


def test_text_import_bom_format_and_changed_import_is_manual(runtime):
    r=runtime;pid,n=create(r);upload=r.assets.upload(pid,'text',BytesIO(b'\xef\xbb\xbf# title\r\n'))
    before=r.projects.read(pid)
    query={'contractVersion':1,'projectId':pid,'query':'text.import_preview','payload':{'nodeId':n['id'],'importToken':upload['importToken'],'fileName':'a.md'}}
    preview=r.queries.execute(query);assert preview['text']=='# title\r\n' and preview['format']=='markdown'
    assert r.projects.read(pid)==before
    assert r.commands.submit(text_request(pid,n,preview['text'],upload['importToken'],'markdown'))['outcome']=='applied'
    state=r.projects.read(pid);assert state['assets'][0]['metadata']['format']=='markdown' and state['resultVersions'][0]['kind']=='uploaded'
    n=current(r,pid,n['id']);assert r.commands.submit(text_request(pid,n,'edited',upload['importToken'],'markdown'))['outcome']=='applied'
    assert next(x for x in r.projects.read(pid)['resultVersions'] if x['sequence']==2)['kind']=='manual'


def test_media_import_replacement_aspect_history_and_missing_file(runtime):
    r=runtime;pid,n=create(r,'image')
    for w,h in [(16,9),(9,16)]:
        upload=r.assets.upload(pid,'image',BytesIO(png(w,h)))
        check=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.import_file_preview',
            'payload':{'nodeId':n['id'],'importToken':upload['importToken'],'name':'image.png'}})
        cmd=request(pid,'node.import_file',{'nodeId':n['id'],'importToken':upload['importToken'],'name':'image.png',
            'incomingPolicy':'reject','impactFingerprint':None},check['expectedVersions'])
        out=r.commands.submit(cmd);assert out['outcome']=='applied',out
        assert r.commands.submit(cmd)==out
        n=current(r,pid,n['id']);assert n['binding']['role']=='material'
        assert n['presentation']['width']==pytest.approx(w*.4)
        assert n['presentation']['height']==pytest.approx(h*.4)
    state=r.projects.read(pid);assert len(state['assets'])==len(state['resultVersions'])==2
    assert n['presentation']['height']>n['presentation']['width']
    old=next(x for x in state['resultVersions'] if x['sequence']==1)
    select=request(pid,'node.select_result',{'nodeId':n['id'],'resultVersionId':old['id']},[version(n)])
    assert r.commands.submit(select)['outcome']=='applied'
    assert current(r,pid,n['id'])['presentation']['width']==pytest.approx(16*.4)
    asset=old['asset']['assetId'];(r.projects.store.directory(pid)/'assets'/asset).unlink()
    n=current(r,pid,n['id']);out=r.commands.submit(request(pid,'node.select_result',{'nodeId':n['id'],'resultVersionId':old['id']},[version(n)]))
    assert out['error']['code']=='ASSET_FILE_MISSING'


def test_content_conflicts_locked_nodes_and_foreign_result(runtime):
    r=runtime;pid,n=create(r);cmd=text_request(pid,n,'draft')
    r.commands.submit(request(pid,'node.set_lock',{'nodeId':n['id'],'locked':True},[version(n)]))
    assert r.commands.submit(cmd)['outcome']=='rejected';assert not r.projects.read(pid)['resultVersions']
    locked=current(r,pid,n['id']);assert r.commands.submit(text_request(pid,locked,'draft'))['error']['code']=='NODE_LOCKED'
    _pid,other=create(r,pid=pid)
    out=r.commands.submit(text_request(pid,other,'other'));assert out['outcome']=='applied'
    n=current(r,pid,n['id']);r.commands.submit(request(pid,'node.set_lock',{'nodeId':n['id'],'locked':False},[version(n)]))
    n=current(r,pid,n['id']);assert r.commands.submit(request(pid,'node.select_result',{'nodeId':n['id'],
        'resultVersionId':out['location']['resultVersionId']},[version(n)]))['outcome']=='rejected'


def test_upload_confirms_reference_removal_and_preserves_prompt_and_outgoing(runtime):
    r=runtime;pid,target=create(r,'image');_,source=create(r,'text',pid)
    _,downstream=create(r,'text',pid)
    now=utc_now();sid,rid=str(uuid4()),str(uuid4())
    spec={'id':sid,'projectId':pid,'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
        'ownerNodeId':target['id'],'kind':'image','promptParts':[{'type':'text','text':'keep'},{'type':'reference','referenceId':rid}],
        'modelBinding':None,'parameterSchemaKey':None,'parameters':{}}
    reference={'id':rid,'projectId':pid,'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
        'sourceNodeId':source['id'],'targetSpecId':sid,'binding':'follow_current','role':'reference','order':0}
    out_sid,out_rid=str(uuid4()),str(uuid4())
    downstream_spec={**deepcopy(spec),'id':out_sid,'ownerNodeId':downstream['id'],'kind':'text','promptParts':[]}
    outgoing={**deepcopy(reference),'id':out_rid,'targetSpecId':out_sid,'sourceNodeId':target['id']}
    target['binding']['generationSpecId']=sid;target['revision']+=1
    downstream['binding']['generationSpecId']=out_sid;downstream['revision']+=1;downstream['locked']=True
    with r.projects.open(pid).transaction() as tx:
        tx.insert('generationSpecs',spec);tx.insert('references',reference);tx.update('nodes',target,target['revision']-1)
        tx.insert('generationSpecs',downstream_spec);tx.insert('references',outgoing);tx.update('nodes',downstream,downstream['revision']-1)
    upload=r.assets.upload(pid,'image',BytesIO(png()))
    check=r.queries.execute({'contractVersion':1,'projectId':pid,'query':'node.import_file_preview',
        'payload':{'nodeId':target['id'],'importToken':upload['importToken'],'name':'a.png'}})
    payload={'nodeId':target['id'],'importToken':upload['importToken'],'name':'a.png','incomingPolicy':'reject','impactFingerprint':None}
    assert r.commands.submit(request(pid,'node.import_file',payload,check['expectedVersions']))['error']['code']=='REFERENCE_IMPACT_REQUIRED'
    payload.update(incomingPolicy='remove_confirmed',impactFingerprint=check['impactFingerprint'])
    out=r.commands.submit(request(pid,'node.import_file',payload,check['expectedVersions']));assert out['outcome']=='applied',out
    state=r.projects.read(pid);assert state['references']==[outgoing]
    assert next(s for s in state['generationSpecs'] if s['id']==sid)['promptParts']==[{'type':'text','text':'keep'}]
    assert current(r,pid,target['id'])['binding']=={'role':'material','generationSpecId':sid}


@pytest.mark.parametrize('kind',['text','image'])
def test_prepared_publication_resumes_same_identity_after_database_failure(runtime,monkeypatch,kind):
    r=runtime;pid,n=create(r,kind)
    if kind=='text':cmd=text_request(pid,n,'resume me')
    else:
        upload=r.assets.upload(pid,'image',BytesIO(png()))
        cmd=request(pid,'node.import_file',{'nodeId':n['id'],'importToken':upload['importToken'],'name':'a.png',
            'incomingPolicy':'reject','impactFingerprint':None},[version(n)])
    definition=r.commands.definitions[cmd['command']];original=definition.handler
    from dataclasses import replace
    def fail(*args):raise OSError('simulated disk failure')
    r.commands.definitions[cmd['command']]=replace(definition,handler=fail)
    with pytest.raises(ReceiptUnknown):r.commands.submit(cmd)
    paths=list((r.projects.store.directory(pid)/'staging/publications').glob('*.json'));assert len(paths)==1
    import json
    identity=json.loads(paths[0].read_text())['asset']['id']
    assert not r.projects.read(pid)['resultVersions']
    r.commands.definitions[cmd['command']]=replace(definition,handler=original)
    report=r.assets.recover(pid,r.commands,resume=True);assert any(x['status']=='resumed' for x in report['items']),report
    state=r.projects.read(pid);assert len(state['assets'])==len(state['resultVersions'])==1 and state['assets'][0]['id']==identity


def test_text_size_bounds_and_missing_import_do_not_change_content(runtime):
    r=runtime;pid,n=create(r)
    oversized=r.commands.submit(text_request(pid,n,'字'*(1024*1024//3+1)))
    assert oversized['error']['code']=='TEXT_TOO_LARGE' and not r.projects.read(pid)['resultVersions']
    upload=r.assets.upload(pid,'text',BytesIO(b'x'*(1024*1024+1)))
    query={'contractVersion':1,'projectId':pid,'query':'text.import_preview','payload':{'nodeId':n['id'],'importToken':upload['importToken'],'fileName':'a.txt'}}
    with pytest.raises(ContractError,match='TEXT_TOO_LARGE'):r.queries.execute(query)
    small=r.assets.upload(pid,'text',BytesIO(b'original'))
    (r.projects.store.directory(pid)/'staging/uploads'/(small['importToken']+'.part')).unlink()
    rejected=r.commands.submit(text_request(pid,n,'original',small['importToken']))
    assert rejected['error']['code']=='IMPORT_SOURCE_UNAVAILABLE' and not r.projects.read(pid)['resultVersions']


def test_large_text_and_same_result_reselection_protect_selection_intent(runtime):
    r=runtime;pid,n=create(r);body='正文\n'*20000
    out=r.commands.submit(text_request(pid,n,body));assert out['outcome']=='applied'
    n=current(r,pid,n['id']);old=n['selectionRevision'];stale=text_request(pid,n,'old draft')
    out=r.commands.submit(request(pid,'node.select_result',{'nodeId':n['id'],'resultVersionId':n['currentResultVersionId']},[version(n)]))
    assert out['outcome']=='applied';assert current(r,pid,n['id'])['selectionRevision']==old+1
    assert r.commands.submit(stale)['error']['code']=='VERSION_CONFLICT'
    assert len(r.projects.read(pid)['resultVersions'])==1


def test_wrong_media_kind_and_confirmed_generation_mode_cannot_upload(runtime):
    r=runtime;pid,n=create(r,'image');upload=r.assets.upload(pid,'text',BytesIO(b'text'))
    payload={'nodeId':n['id'],'importToken':upload['importToken'],'name':'wrong.txt','incomingPolicy':'reject','impactFingerprint':None}
    assert r.commands.submit(request(pid,'node.import_file',payload,[version(n)]))['error']['code']=='ASSET_KIND_MISMATCH'
    assert not r.projects.read(pid)['assets'] and current(r,pid,n['id'])['binding']['role']=='empty'
    now=utc_now();sid=str(uuid4())
    with r.projects.open(pid).transaction() as tx:
        tx.insert('generationSpecs',{'id':sid,'projectId':pid,'schemaVersion':1,'revision':1,'createdAt':now,'updatedAt':now,
            'ownerNodeId':n['id'],'kind':'image','promptParts':[],'modelBinding':None,'parameterSchemaKey':None,'parameters':{}})
        n['revision']+=1;n['binding']={'role':'generation','generationSpecId':sid};tx.update('nodes',n,n['revision']-1)
    image=r.assets.upload(pid,'image',BytesIO(png()));payload.update(importToken=image['importToken'],name='a.png')
    out=r.commands.submit(request(pid,'node.import_file',payload,[version(n),{'objectType':'generation_spec','id':sid,'revision':1}]))
    assert out['error']['code']=='CREATION_MODE_CONFLICT' and not r.projects.read(pid)['resultVersions']
