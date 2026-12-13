from copy import deepcopy
from io import BytesIO
import json
import subprocess
import sys
from uuid import uuid4

import pytest
from opendirector_contracts import ContractError
from opendirector_backend.kernel.commands import ReceiptUnknown
from opendirector_backend.infrastructure.project_store import SQLiteProjectTransaction
from opendirector_backend.modules.assets.import_policy import POLICY
from opendirector_local.bootstrap import create_runtime
from .test_asset_publication import png,wav
from .test_node_content import create,request,text_request,current,version


@pytest.fixture
def runtime():
    r=create_runtime();yield r;r.processes.shutdown();r.projects.close_all()


@pytest.fixture(scope='module')
def formats(tmp_path_factory):
    folder=tmp_path_factory.mktemp('file-import-formats')
    image=folder/'image.png';image.write_bytes(png());sound=folder/'sound.wav';sound.write_bytes(wav())
    result={'txt':'正文\n'.encode(),'md':'# 标题\n'.encode(),'png':png(),'wav':wav()}
    def ffmpeg(args,path):
        out=subprocess.run(['ffmpeg','-v','error',*args,'-threads','1',str(path)],capture_output=True,timeout=30)
        assert out.returncode==0,out.stderr;return path.read_bytes()
    for ext in ['jpg','webp']:result[ext]=ffmpeg(['-i',str(image)],folder/('image.'+ext))
    result['jpeg']=result['jpg']
    for ext in ['mp3','ogg','flac']:result[ext]=ffmpeg(['-i',str(sound)],folder/('sound.'+ext))
    for ext,codec in [('mp4','libx264'),('webm','libvpx-vp9')]:
        result[ext]=ffmpeg(['-f','lavfi','-i','color=c=teal:s=32x24:r=25:d=0.24','-c:v',codec,'-pix_fmt','yuv420p'],folder/('video.'+ext))
    result['unsupported.mp4']=ffmpeg(['-f','lavfi','-i','color=c=blue:s=32x24:r=25:d=0.24','-c:v','mpeg4'],folder/'unsupported.mp4')
    return result


def stage(r,pid,name,body):
    writer=r.assets.start_file_upload(pid,name)
    try:writer.write(body);return writer.finish()
    except BaseException:writer.abort();raise


def batch(pid,uploads):
    return request(pid,'nodes.import_files',{'items':[{'name':name,'importToken':u['importToken'],'position':{'x':index*500,'y':200}} for index,(name,u) in enumerate(uploads)]})


def setup(r):
    pid=r.projects.create('批量导入')['id']
    uploads=[('正文.txt',stage(r,pid,'正文.txt',b'original')),('图片.png',stage(r,pid,'图片.png',png()))]
    return pid,uploads,batch(pid,uploads)


@pytest.mark.parametrize('extension',['txt','md','png','jpg','jpeg','webp','mp4','webm','wav','mp3','ogg','flac'])
def test_supported_real_files_are_classified_and_owned(runtime,formats,extension):
    r=runtime;pid=r.projects.create('导入格式')['id'];name='原文件.'+extension
    upload=stage(r,pid,name,formats[extension]);command=batch(pid,[(name,upload)])
    out=r.commands.submit(command);assert out['outcome']=='applied',out
    state=r.projects.read(pid);asset=state['assets'][0];node=state['nodes'][0]
    assert asset['name']==name and asset['provenance']['sourceKind']=='upload' and 'importSource' not in asset['provenance']
    assert asset['provenance']['originNode']['nodeId']==node['id'] and asset['provenance']['operationId']==command['operationId']
    assert state['resultVersions'][0]['kind']=='uploaded' and state['resultVersions'][0]['sourceResultVersionId'] is None
    assert node['title']=={'text':'文本','image':'图片','video':'视频','audio':'音频'}[asset['kind']]+' 1'
    if asset['kind'] in {'image','video'}:
        assert node['presentation']['width']==pytest.approx(asset['metadata']['displaySize']['width']*.4)
        assert node['presentation']['height']==pytest.approx(asset['metadata']['displaySize']['height']*.4)
    else:assert node['presentation']['width']==node['presentation']['height']==300
    assert b''.join(r.assets.open_content(pid,asset['id']).chunks())==formats[extension]
    assert asset['metadata']==upload['metadata']
    if extension=='md':assert asset['metadata']['format']=='markdown'
    assert not list(r.assets.layout(pid)['uploads'].iterdir())
    assert not list(r.assets.layout(pid)['imports'].glob('*.json'))
    r.projects.close(pid);assert r.projects.read(pid)==state and r.commands.submit(command)==out


@pytest.mark.parametrize('name,body,code',[
    ('document.pdf',b'%PDF-1.4','UNSUPPORTED_FILE_TYPE'),('archive.zip',b'PK\x03\x04','UNSUPPORTED_FILE_TYPE'),
    ('document.docx',b'PK\x03\x04','UNSUPPORTED_FILE_TYPE'),('animation.gif',b'GIF89a','UNSUPPORTED_FILE_TYPE'),
    ('vector.svg',b'<svg/>','UNSUPPORTED_FILE_TYPE'),('video.mov',b'fake','UNSUPPORTED_FILE_TYPE'),
    ('../escape.png',b'fake','INVALID_FILE_NAME'),('fake.txt',b'%PDF-1.4\n','ASSET_KIND_MISMATCH'),
    ('binary.txt',b'\xff\xfe\0\0','INVALID_MEDIA'),('broken.png',b'not an image','INVALID_MEDIA')])
def test_invalid_or_disguised_files_never_leave_formal_objects(runtime,name,body,code):
    r=runtime;pid=r.projects.create('拒绝文件')['id']
    with pytest.raises(ContractError,match=code):stage(r,pid,name,body)
    assert r.projects.read(pid)['nodes']==r.projects.read(pid)['assets']==[]
    assert not list(r.assets.layout(pid)['uploads'].glob('*.part'))


def test_unsupported_codec_is_rejected_even_through_explicit_typed_upload(runtime,formats):
    r=runtime;pid=r.projects.create('编码校验')['id']
    with pytest.raises(ContractError,match='UNSUPPORTED_MEDIA_CODEC'):stage(r,pid,'video.mp4',formats['unsupported.mp4'])
    upload=r.assets.upload(pid,'video',BytesIO(formats['unsupported.mp4']))
    out=r.commands.submit(batch(pid,[('video.mp4',upload)]))
    assert out['outcome']=='rejected' and out['error']['violations'][0]['code']=='UNSUPPORTED_MEDIA_CODEC'
    assert r.projects.read(pid)['nodes']==r.projects.read(pid)['assets']==[]


@pytest.mark.parametrize('body',[b'RIFF is a container name.',b'ID3 tags are metadata.',b'fLaC is a file signature.'])
def test_ordinary_utf8_prose_is_not_confused_with_binary_headers(runtime,body):
    r=runtime;pid=r.projects.create('文本内容')['id'];upload=stage(r,pid,'body.txt',body)
    out=r.commands.submit(batch(pid,[('body.txt',upload)]));assert out['outcome']=='applied',out
    assert b''.join(r.assets.open_content(pid,out['location']['items'][0]['assetId']).chunks())==body


@pytest.mark.parametrize('failure',['missing','corrupt','foreign','duplicate','total-limit','file-limit','type'])
def test_one_invalid_item_rejects_entire_batch_with_item_location(runtime,monkeypatch,failure):
    r=runtime;pid,uploads,command=setup(r);layout=r.assets.layout(pid)
    token=uploads[1][1]['importToken'];path=layout['uploads']/(token+'.part')
    if failure=='missing':path.unlink()
    elif failure=='corrupt':path.write_bytes(b'bad')
    elif failure=='foreign':
        other=r.projects.create('其他工程')['id'];command['payload']['items'][1]['importToken']=stage(r,other,'other.txt',b'other')['importToken']
    elif failure=='duplicate':command['payload']['items'][1]=deepcopy(command['payload']['items'][0])
    elif failure=='total-limit':monkeypatch.setitem(POLICY,'maxBatchBytes',10)
    elif failure=='file-limit':monkeypatch.setitem(POLICY,'maxFileBytes',10)
    else:command['payload']['items'][1]['name']='fake.txt'
    before=r.projects.read(pid);out=r.commands.submit(command)
    assert out['outcome']=='rejected' and out['error']['code']=='FILE_BATCH_INVALID'
    assert any(v['path']=='/payload/items/1' for v in out['error']['violations'])
    assert r.projects.read(pid)==before and not list(layout['assets'].iterdir()) and not list(layout['imports'].glob('*.json'))
    assert r.commands.submit(command)==out


def test_mixed_batch_empty_text_markdown_edit_and_repeat_are_independent(runtime,formats):
    r=runtime;pid=r.projects.create('混合导入')['id']
    uploads=[(name,stage(r,pid,name,body)) for name,body in [('empty.txt',b''),('body.md',formats['md']),('same.png',png()),('same.png',png()),('movie.mp4',formats['mp4']),('sound.wav',wav())]]
    command=batch(pid,uploads);out=r.commands.submit(command);assert out['outcome']=='applied',out
    state=r.projects.read(pid);assert len(state['assets'])==len(state['nodes'])==len(state['resultVersions'])==len(state['adoptionRecords'])==6
    assert state['references']==state['generationSpecs']==state['jobs']==[]
    ids=[item['nodeId'] for item in out['location']['items']]
    assert [current(r,pid,n)['title'] for n in ids]==['文本 1','文本 2','图片 1','图片 2','视频 1','音频 1']
    assert r.commands.submit(text_request(pid,current(r,pid,ids[0]),'independent'))['outcome']=='applied'
    assert r.commands.submit(command)==out


@pytest.mark.parametrize('phase',['copy','publish','database','cleanup'])
def test_interrupted_import_keeps_identity_and_restores_whole_batch(runtime,monkeypatch,phase):
    r=runtime;pid,uploads,command=setup(r);before=r.projects.read(pid);calls=[];layout=r.assets.layout(pid)
    with monkeypatch.context() as patch:
        if phase=='copy':
            original=r.assets.files.create
            def fail(path):
                if path.parent==layout['imports'] and path.suffix=='.part':
                    calls.append(path)
                    if len(calls)==2:raise OSError('copy interrupted')
                return original(path)
            patch.setattr(r.assets.files,'create',fail)
        elif phase=='publish':
            original=r.assets.files.publish
            def fail(src,dst):
                calls.append(dst)
                if len(calls)==2:raise OSError('publish interrupted')
                return original(src,dst)
            patch.setattr(r.assets.files,'publish',fail)
        elif phase=='database':
            original=SQLiteProjectTransaction.insert
            def fail(tx,collection,value):
                if collection=='nodes':
                    calls.append(value['id'])
                    if len(calls)==2:raise OSError('transaction interrupted')
                return original(tx,collection,value)
            patch.setattr(SQLiteProjectTransaction,'insert',fail)
        else:
            original=r.assets.files.remove
            def fail(path):
                if path.parent==layout['uploads']:raise OSError('cleanup interrupted')
                return original(path)
            patch.setattr(r.assets.files,'remove',fail)
        if phase=='cleanup':assert r.commands.submit(command)['outcome']=='applied'
        else:
            with pytest.raises(ReceiptUnknown):r.commands.submit(command)
            assert r.projects.read(pid)==before
    manifest=layout['imports']/(command['operationId']+'.json');planned=json.loads(manifest.read_text())
    assert not r.recycle.check(pid)['allowed']
    changed=deepcopy(command);changed['payload']['items'][0]['name']='changed.txt'
    with pytest.raises(ContractError,match='OPERATION_ID_REUSED'):r.commands.submit(changed)
    r.projects.close(pid);report=r.assets.recover(pid,r.commands,resume=True)
    assert not any(item['status']=='issue' for item in report['items']),report
    out=r.commands.submit(command);assert out['outcome']=='applied'
    assert [m['assetId'] for m in out['location']['items']]==[e['targetAssetId'] for e in planned['entries']]
    assert len(r.projects.read(pid)['nodes'])==2 and not manifest.exists() and not list(layout['uploads'].iterdir())
    assert r.recycle.check(pid)['allowed'] and r.commands.submit(command)==out


def test_claimed_uploads_cannot_be_discarded_or_reused_by_other_commands(runtime,monkeypatch):
    r=runtime;pid,uploads,command=setup(r);layout=r.assets.layout(pid)
    with monkeypatch.context() as patch:
        patch.setattr(r.assets.files,'publish',lambda *_:(_ for _ in ()).throw(OSError('stop after claim')))
        with pytest.raises(ReceiptUnknown):r.commands.submit(command)
    token=uploads[0][1]['importToken']
    with pytest.raises(ContractError,match='IMPORT_TOKEN_IN_USE'):r.assets.discard_upload(pid,token)
    other=deepcopy(command);other['operationId']=str(uuid4())
    rejected=r.commands.submit(other);assert rejected['outcome']=='rejected' and rejected['error']['code']=='IMPORT_TOKEN_IN_USE'
    _,owner=create(r,'text',pid)
    rejected=r.commands.submit(request(pid,'asset.register_file',{'nodeId':owner['id'],'name':'other.txt','importToken':token},[version(owner)]))
    assert rejected['outcome']=='rejected' and rejected['error']['code']=='IMPORT_TOKEN_IN_USE'
    assert r.commands.submit(command)['outcome']=='applied' and not list(layout['uploads'].iterdir())


def test_discard_only_unclaimed_uploads_and_version_rejection_leaves_no_formal_files(runtime):
    r=runtime;pid,uploads,command=setup(r);layout=r.assets.layout(pid);before=r.projects.read(pid)
    command['expectedVersions']=[{'objectType':'project','id':pid,'revision':999}]
    out=r.commands.submit(command);assert out['outcome']=='rejected' and out['error']['code']=='VERSION_CONFLICT'
    assert r.projects.read(pid)==before and not list(layout['assets'].iterdir())
    for _,upload in uploads:r.assets.discard_upload(pid,upload['importToken'])
    assert not list(layout['uploads'].iterdir()) and r.recycle.check(pid)['allowed']


@pytest.mark.parametrize('phase',['manifest','prepared','published','committed'])
def test_real_process_exit_import_recovery(runtime,phase):
    r=runtime;pid,uploads,command=setup(r);r.projects.close_all()
    script=r'''
import json,os,sys
from opendirector_local.bootstrap import create_runtime
r=create_runtime();command=json.loads(sys.argv[1]);phase=sys.argv[2]
if phase in {'manifest','prepared'}:
 original=r.assets.files.write_once
 def stop(path,content):
  original(path,content)
  if path.parent.name=='file-imports' and path.suffix==('.json' if phase=='manifest' else '.ready'):os._exit(81)
 r.assets.files.write_once=stop
elif phase=='published':
 original=r.assets.files.publish
 def stop(src,dst):original(src,dst);os._exit(81)
 r.assets.files.publish=stop
else:r.commands._after_commit=lambda *_:os._exit(81)
r.commands.submit(command)
'''
    result=subprocess.run([sys.executable,'-c',script,json.dumps(command),phase],capture_output=True,timeout=30)
    assert result.returncode==81,(result.stdout,result.stderr)
    report=r.assets.recover(pid,r.commands,resume=True)
    assert not any(i['status']=='issue' for i in report['items']),report
    out=r.commands.submit(command);assert out['outcome']=='applied' and len(out['location']['items'])==2
    assert len(r.projects.read(pid)['nodes'])==2 and r.commands.submit(command)==out
