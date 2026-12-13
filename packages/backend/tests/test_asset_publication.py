from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import sys
from uuid import uuid4
import wave
import zlib

import pytest

from opendirector_contracts import ContractError
from opendirector_local.bootstrap import create_runtime
from opendirector_backend.kernel.commands import ReceiptUnknown


def png():
    def chunk(kind,content):
        body=kind+content
        return struct.pack('!I',len(content))+body+struct.pack('!I',zlib.crc32(body))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!2I5B',16,12,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\xff\0\0'*16)*12))+chunk(b'IEND',b'')


def wav():
    output=BytesIO()
    with wave.open(output,'wb') as handle:
        handle.setparams((1,2,48000,0,'NONE','not compressed'))
        handle.writeframes(b'\0\0'*4800)
    return output.getvalue()


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    directory=tmp_path_factory.mktemp('real-media')
    path=directory/'short.mp4'
    result=subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=blue:s=16x12:r=25:d=0.24',
        '-c:v','libx264','-pix_fmt','yuv420p','-threads','1','-movflags','+faststart',str(path)],capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr.decode()
    return {'text':'你好，OpenDirector\n'.encode(),'image':png(),'audio':wav(),'video':path.read_bytes()}


@pytest.fixture
def runtime(tmp_path,monkeypatch):
    monkeypatch.setenv('XDG_DATA_HOME',str(tmp_path))
    runtime=create_runtime()
    yield runtime
    runtime.projects.close_all()


def setup(runtime,kind='text'):
    project=runtime.projects.create('素材工程')
    identity=str(uuid4())
    node={'id':identity,'projectId':project['id'],'schemaVersion':2,'revision':1,'createdAt':project['createdAt'],'updatedAt':project['updatedAt'],
        'kind':kind,'title':kind,'presentation':{'x':0,'y':0,'width':200,'height':100,'zIndex':0,'groupId':None,'visible':True},
        'locked':False,'binding':{'role':'text' if kind=='text' else 'empty','generationSpecId':None},'currentResultVersionId':None,'selectionRevision':0,'runEpoch':0}
    with runtime.projects.open(project['id']).transaction() as transaction:transaction.insert('nodes',node)
    return project,node


def registration(project,node,upload):
    return {'contractVersion':1,'projectId':project['id'],'operationId':str(uuid4()),'command':'asset.register_file',
        'expectedVersions':[{'objectType':'node','id':node['id'],'revision':node['revision']}],
        'payload':{'nodeId':node['id'],'importToken':upload['importToken'],'name':'内容'}}


@pytest.mark.parametrize('kind',['text','image','video','audio'])
def test_real_files_are_probed_registered_reopened_and_read(runtime,media,kind):
    project,node=setup(runtime,kind)
    upload=runtime.assets.upload(project['id'],kind,BytesIO(media[kind]))
    assert upload['metadata']['sizeBytes']==len(media[kind])
    if kind=='image':assert (upload['metadata']['width'],upload['metadata']['height'])==(16,12)
    if kind=='video':assert upload['metadata']['frameRate']=={'numerator':25,'denominator':1}
    if kind=='audio':assert upload['metadata']['sampleRate']==48000
    request=registration(project,node,upload)
    receipt=runtime.commands.submit(request)
    assert receipt['outcome']=='applied'
    asset_id=receipt['changes'][0]['id']
    assert runtime.commands.submit(request)==receipt
    state=runtime.projects.read(project['id'])
    assert len(state['assets'])==1 and state['assets'][0]['provenance']['originNode']['nodeId']==node['id']
    assert state['nodes'][0]['currentResultVersionId'] is None  # File registration is not result adoption.
    assert not list(runtime.assets.layout(project['id'])['publications'].glob('*.json'))
    runtime.projects.close_all()
    assert b''.join(runtime.assets.open_content(project['id'],asset_id).chunks())==media[kind]
    assert not runtime.projects._sessions  # Reading content must not implicitly open a write session.


@pytest.mark.parametrize('kind,body',[('text',b'bad\xff'),('text',b'\0binary'),('image',b'not an image'),('video',png()),('audio',png())])
def test_invalid_or_wrong_kind_upload_never_creates_a_ready_token(runtime,kind,body):
    project,_=setup(runtime,kind)
    with pytest.raises(ContractError,match='INVALID_MEDIA'):
        runtime.assets.upload(project['id'],kind,BytesIO(body))
    layout=runtime.assets.layout(project['id'])
    assert not list(layout['uploads'].glob('*.json')) and not list(layout['uploads'].glob('*.part'))
    assert runtime.projects.read(project['id'])['assets']==[]


def test_stream_limits_and_cancellation_remove_partial_uploads(runtime):
    project,_=setup(runtime)
    runtime.assets.max_upload_bytes=3
    writer=runtime.assets.start_upload(project['id'],'text')
    writer.write(b'ab')
    with pytest.raises(ContractError,match='UPLOAD_TOO_LARGE'):writer.write(b'cd')
    writer.abort()
    assert not writer.path.exists()
    with pytest.raises(ContractError,match='UPLOAD_CLOSED'):writer.finish()


@pytest.mark.parametrize('failure',['stale','locked','wrong_kind','missing_owner'])
def test_registration_rejections_keep_project_facts_unchanged(runtime,failure):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'hello'))
    request=registration(project,node,upload)
    if failure=='stale':request['expectedVersions'][0]['revision']=7
    if failure=='missing_owner':request['payload']['nodeId']=str(uuid4())
    if failure in ['locked','wrong_kind']:
        with runtime.projects.open(project['id']).transaction() as tx:
            value=tx.get('nodes',node['id'])
            if failure=='locked':value['locked']=True
            else:
                # Use another valid node, rather than mutate the immutable node kind.
                other_project,other_node=setup(runtime,'image')
                request['projectId']=other_project['id']
                request['payload']['nodeId']=other_node['id']
                request['expectedVersions']=[{'objectType':'node','id':other_node['id'],'revision':1}]
                image_upload=runtime.assets.upload(other_project['id'],'text',BytesIO(b'hello'))
                request['payload']['importToken']=image_upload['importToken']
            if failure=='locked':
                value['revision']+=1
                tx.update('nodes',value,1)
                request['expectedVersions'][0]['revision']=2
    before=runtime.projects.read(request['projectId'])
    receipt=runtime.commands.submit(request)
    assert receipt['outcome']=='rejected'
    assert runtime.projects.read(request['projectId'])==before
    assert runtime.commands.submit(request)==receipt


def test_file_published_but_sql_failed_reuses_original_asset_id_on_recovery(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'original bytes'))
    request=registration(project,node,upload)
    session=runtime.projects.open(project['id'])
    before=session.snapshot()
    session.connection.execute("CREATE TEMP TRIGGER inject_failure BEFORE INSERT ON operations BEGIN SELECT RAISE(ABORT,'fault'); END")
    with pytest.raises(ReceiptUnknown):runtime.commands.submit(request)
    layout=runtime.assets.layout(project['id'])
    manifest=json.loads((layout['publications']/(request['operationId']+'.json')).read_text())
    asset_id=manifest['asset']['id']
    assert (layout['assets']/asset_id).read_bytes()==b'original bytes'
    assert session.snapshot()==before and session.operation(request['operationId']) is None
    assert runtime.assets.recover(project['id'],runtime.commands)['items'][0]['status']=='pending'
    runtime.projects.close_all()  # Closing removes the injected TEMP trigger, as a restart would.
    recovered=runtime.assets.recover(project['id'],runtime.commands,resume=True)
    assert recovered['items'][0]['status']=='resumed'
    assert runtime.commands.submit(request)['changes'][0]['id']==asset_id
    assert len(runtime.projects.read(project['id'])['assets'])==1
    assert not list(layout['publications'].glob('*.json'))


def test_post_commit_cleanup_failure_preserves_success_and_recovery_cleans_it(runtime,monkeypatch):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'cleanup'))
    request=registration(project,node,upload)
    remove=runtime.assets.files.remove
    def fail(_path):raise OSError('injected unlink failure')
    monkeypatch.setattr(runtime.assets.files,'remove',fail)
    receipt=runtime.commands.submit(request)
    assert receipt['outcome']=='applied'
    assert runtime.projects.open(project['id']).operation(request['operationId']) is not None
    monkeypatch.setattr(runtime.assets.files,'remove',remove)
    report=runtime.assets.recover(project['id'],runtime.commands)
    assert report['items'][0]['status']=='committed'
    assert runtime.commands.submit(request)==receipt


def test_pending_id_reuse_and_token_claim_are_rejected(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'claim'))
    request=registration(project,node,upload)
    from opendirector_backend.kernel.commands import request_fingerprint
    asset=runtime.assets.prepare(request,request_fingerprint(request))
    changed=deepcopy(request)
    changed['payload']['name']='other'
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):runtime.commands.submit(changed)
    another=registration(project,node,upload)
    receipt=runtime.commands.submit(another)
    assert receipt['outcome']=='rejected' and receipt['error']['code']=='IMPORT_TOKEN_IN_USE'
    assert runtime.commands.submit(request)['changes'][0]['id']==asset['id']


def test_two_concurrent_identical_publications_register_once(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'concurrent'))
    request=registration(project,node,upload)
    # Concurrent attempts may return RECEIPT_UNKNOWN while a file lock is held; the original identity is retryable.
    def submit(_):
        try:return runtime.commands.submit(request)
        except ReceiptUnknown:return None
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(submit,range(2)))
    final=runtime.commands.submit(request)
    assert all(result is None or result==final for result in results)
    assert len(runtime.projects.read(project['id'])['assets'])==1


@pytest.mark.parametrize('failure',['missing','corrupt','symlink'])
def test_content_errors_never_return_fake_or_outside_bytes(runtime,tmp_path,failure):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'original'))
    receipt=runtime.commands.submit(registration(project,node,upload))
    asset_id=receipt['changes'][0]['id']
    assert b''.join(runtime.assets.open_content(project['id'],asset_id).chunks())==b'original'
    path=runtime.assets.layout(project['id'])['assets']/asset_id
    if failure=='missing':path.unlink()
    if failure=='corrupt':path.write_bytes(b'changed!')
    if failure=='symlink':
        outside=tmp_path/'outside'
        outside.write_bytes(b'original')
        path.unlink();path.symlink_to(outside)
    with pytest.raises(ContractError):runtime.assets.open_content(project['id'],asset_id)
    report=runtime.assets.recover(project['id'],runtime.commands)
    assert any(item['status']=='issue' for item in report['items'])


def test_recovery_reports_untracked_and_incomplete_files_without_deleting_them(runtime):
    project,_=setup(runtime)
    layout=runtime.assets.layout(project['id'])
    foreign=layout['assets']/'unknown'
    foreign.write_bytes(b'keep')
    partial=layout['uploads']/(str(uuid4())+'.part')
    partial.write_bytes(b'incomplete')
    report=runtime.assets.recover(project['id'],runtime.commands)
    assert {i['code'] for i in report['items']}=={'UNREGISTERED_FILE','INCOMPLETE_UPLOAD'}
    assert foreign.read_bytes()==b'keep' and partial.exists()


def test_atomic_file_publication_never_overwrites_an_existing_destination(runtime,tmp_path):
    source,destination=tmp_path/'source',tmp_path/'destination'
    source.write_bytes(b'new')
    destination.write_bytes(b'existing')
    with pytest.raises(FileExistsError):runtime.assets.files.publish(source,destination)
    assert destination.read_bytes()==b'existing'


def test_new_request_can_reuse_upload_after_a_definitive_version_rejection(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'candidate'))
    stale=registration(project,node,upload)
    stale['expectedVersions'][0]['revision']=3
    refused=runtime.commands.submit(stale)
    assert refused['outcome']=='rejected'
    valid=registration(project,node,upload)
    receipt=runtime.commands.submit(valid)
    assert receipt['outcome']=='applied'
    assert runtime.commands.submit(stale)==refused
    report=runtime.assets.recover(project['id'],runtime.commands)
    assert any(item['status']=='rejected' and item['code']=='VERSION_CONFLICT' for item in report['items'])
    assert len(runtime.projects.read(project['id'])['assets'])==1


def test_recovery_does_not_recreate_deleted_origin_nodes(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'pending'))
    request=registration(project,node,upload)
    from opendirector_backend.kernel.commands import request_fingerprint
    runtime.assets.prepare(request,request_fingerprint(request))
    with runtime.projects.open(project['id']).transaction() as tx:tx.delete('nodes',node['id'],1)
    report=runtime.assets.recover(project['id'],runtime.commands,resume=True)
    assert report['items'][0]['status']=='rejected' and report['items'][0]['code']=='NOT_FOUND'
    state=runtime.projects.read(project['id'])
    assert state['nodes']==[] and state['assets']==[]


def test_unknown_manifest_version_is_reported_and_preserved(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'future'))
    request=registration(project,node,upload)
    from opendirector_backend.kernel.commands import request_fingerprint
    runtime.assets.prepare(request,request_fingerprint(request))
    path=runtime.assets.layout(project['id'])['publications']/(request['operationId']+'.json')
    manifest=json.loads(path.read_text());manifest['schemaVersion']=999
    path.write_text(json.dumps(manifest))
    before=path.read_bytes()
    report=runtime.assets.recover(project['id'],runtime.commands,resume=True)
    assert report['items'][0]['status']=='issue' and path.read_bytes()==before
    assert runtime.projects.read(project['id'])['assets']==[]


def test_content_detects_changes_during_stream_and_closes_handle(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'x'*(2*1024*1024)))
    receipt=runtime.commands.submit(registration(project,node,upload))
    identity=receipt['changes'][0]['id']
    content=runtime.assets.open_content(project['id'],identity)
    iterator=content.chunks()
    assert len(next(iterator))==1024*1024
    path=runtime.assets.layout(project['id'])['assets']/identity
    with path.open('ab') as handle:handle.write(b'x')
    with pytest.raises(ContractError,match='ASSET_FILE_CORRUPT'):next(iterator)
    assert content.handle.closed


def test_probe_is_replaceable_and_missing_tool_is_explicit(runtime):
    from opendirector_backend.infrastructure.media_probe import FFprobeMediaProbe
    project,_=setup(runtime,'image')
    runtime.assets.probe=FFprobeMediaProbe('/missing/opendirector-ffprobe')
    with pytest.raises(ContractError,match='MEDIA_TOOL_UNAVAILABLE'):
        runtime.assets.upload(project['id'],'image',BytesIO(png()))
    assert not list(runtime.assets.layout(project['id'])['uploads'].glob('*.part'))


def test_metadata_only_change_during_stream_is_reverified_without_false_corruption(runtime):
    project,node=setup(runtime)
    body=b'x'*(2*1024*1024)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(body))
    receipt=runtime.commands.submit(registration(project,node,upload))
    identity=receipt['changes'][0]['id']
    content=runtime.assets.open_content(project['id'],identity)
    iterator=content.chunks()
    first=next(iterator)
    (runtime.assets.layout(project['id'])['assets']/identity).chmod(0o400)
    assert first+b''.join(iterator)==body


def test_shared_publication_plan_reuses_stable_identity_and_rejects_inconsistent_facts(runtime):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'plan'))
    request=registration(project,node,upload)
    from opendirector_backend.kernel.commands import request_fingerprint
    asset=runtime.assets.prepare(request,request_fingerprint(request))
    path=runtime.assets.layout(project['id'])['publications']/(request['operationId']+'.json')
    plan=json.loads(path.read_text())
    plan['asset']['id']=str(uuid4())
    plan['asset']['storageKey']='assets/'+plan['asset']['id']
    assert runtime.assets.publish_plan(plan)['id']==asset['id']
    other_upload=runtime.assets.upload(project['id'],'text',BytesIO(b'other'))
    other_request=registration(project,node,other_upload)
    plan.update(request=other_request,requestFingerprint=request_fingerprint(other_request),importToken=other_upload['importToken'])
    plan['asset']['provenance']['operationId']=other_request['operationId']
    with pytest.raises(ContractError,match='INVALID_PUBLICATION'):runtime.assets.publish_plan(plan)


@pytest.mark.parametrize('extension,kind,codec,mime',[
    ('jpg','image','mjpeg','image/jpeg'),('webp','image','libwebp','image/webp'),
    ('webm','video','libvpx-vp9','video/webm'),('mp3','audio','libmp3lame','audio/mpeg'),
    ('ogg','audio','libopus','audio/ogg'),('flac','audio','flac','audio/flac')])
def test_declared_additional_formats_are_probed_from_real_bytes(runtime,tmp_path,extension,kind,codec,mime):
    path=tmp_path/('source.'+extension)
    if kind=='audio':
        arguments=['-f','lavfi','-i','sine=frequency=440:duration=0.2','-c:a',codec]
    else:
        arguments=['-f','lavfi','-i','color=c=yellow:s=16x12:r=25:d=0.2','-c:v',codec,'-threads','1']
        if kind=='image':arguments+=['-frames:v','1']
    result=subprocess.run(['ffmpeg','-v','error',*arguments,str(path)],capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr
    project,node=setup(runtime,kind)
    with path.open('rb') as source:upload=runtime.assets.upload(project['id'],kind,source)
    assert upload['metadata']['mimeType']==mime
    receipt=runtime.commands.submit(registration(project,node,upload))
    assert receipt['outcome']=='applied'
    assert b''.join(runtime.assets.open_content(project['id'],receipt['changes'][0]['id']).chunks())==path.read_bytes()


@pytest.mark.parametrize('phase',['manifest','published','before_commit','after_commit'])
def test_process_exit_keeps_publication_identity_and_can_finish_original_request(runtime,phase):
    project,node=setup(runtime)
    upload=runtime.assets.upload(project['id'],'text',BytesIO(b'process crash'))
    request=registration(project,node,upload)
    data_root=str(runtime.paths.application_paths().data.parent)
    runtime.projects.close_all()
    code='''
import json,os,sys
os.environ['XDG_DATA_HOME']=sys.argv[1]
from opendirector_local.bootstrap import create_runtime
r=create_runtime(); c=json.loads(sys.argv[2]); phase=sys.argv[3]
publish=r.assets.files.publish
def crash(source,destination):
    if phase=='manifest':os._exit(81)
    publish(source,destination)
    if phase=='published':os._exit(82)
r.assets.files.publish=crash
s=r.projects.open(c['projectId'])
def trace(sql):
    if phase=='before_commit' and sql=='COMMIT':os._exit(83)
s.connection.set_trace_callback(trace)
r.commands.submit(c)
os._exit(84)
'''
    result=subprocess.run([sys.executable,'-c',code,data_root,json.dumps(request),phase],capture_output=True,timeout=25)
    assert result.returncode=={'manifest':81,'published':82,'before_commit':83,'after_commit':84}[phase],result.stderr
    root=runtime.projects.store.directory(project['id'])
    path=root/'staging'/'publications'/(request['operationId']+'.json')
    if path.exists():expected=json.loads(path.read_text())['asset']['id']
    else:expected=runtime.projects.store.operation(project['id'],request['operationId'])['receipt']['changes'][0]['id']
    receipt=runtime.commands.submit(request)
    assert receipt['changes'][0]['id']==expected and receipt['outcome']=='applied'
    assert b''.join(runtime.assets.open_content(project['id'],expected).chunks())==b'process crash'
    assert len(runtime.projects.read(project['id'])['assets'])==1


def test_visual_probe_publishes_display_ratio_for_rotated_video(runtime,media,tmp_path):
    path=tmp_path/'source.mp4';path.write_bytes(media['video'])
    rotated=tmp_path/'rotated.mp4'
    completed=subprocess.run(['ffmpeg','-v','error','-display_rotation','90','-i',str(path),'-c','copy',str(rotated)],capture_output=True,timeout=30)
    assert completed.returncode==0,completed.stderr
    project,_=setup(runtime,'video')
    upload=runtime.assets.upload(project['id'],'video',BytesIO(rotated.read_bytes()))
    assert (upload['metadata']['width'],upload['metadata']['height'])==(16,12)
    assert upload['metadata']['displayAspectRatio']=={'numerator':3,'denominator':4}


def test_visual_probe_uses_exif_orientation_from_decoded_image(runtime,media,tmp_path):
    path=tmp_path/'photo.jpg'
    completed=subprocess.run(['ffmpeg','-v','error','-f','image2pipe','-i','pipe:0','-frames:v','1','-threads','1',str(path)],input=media['image'],capture_output=True,timeout=30)
    assert completed.returncode==0,completed.stderr
    tiff=b'II'+struct.pack('<HI',42,8)+struct.pack('<H',1)+struct.pack('<HHI',274,3,1)+struct.pack('<H',6)+b'\0\0'+struct.pack('<I',0)
    exif=b'Exif\0\0'+tiff;body=path.read_bytes();data=body[:2]+b'\xff\xe1'+struct.pack('>H',len(exif)+2)+exif+body[2:]
    project,_=setup(runtime,'image')
    upload=runtime.assets.upload(project['id'],'image',BytesIO(data))
    assert (upload['metadata']['width'],upload['metadata']['height'])==(16,12)
    assert upload['metadata']['displayAspectRatio']=={'numerator':3,'denominator':4}
