"""Platform frame ports over one shipped renderer; no model source is executed."""
from contextlib import contextmanager,ExitStack
from hashlib import sha256
import base64
import json
import os
from pathlib import Path
import shutil
import struct
import rfc8785
import sys
from threading import Lock
import time

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..modules.jobs.executors import ExecutionFailure,ExecutionCancelled,ExecutionInterrupted
from ..modules.motion.program import compile_program
from ..modules.motion.timing import FrameTimings

MAX_FRAME=32*1024*1024
MAX_INPUT=128*1024*1024
CHUNK=262144


def encoded_input(context,program,encoded,font,font_fingerprint,output,fingerprint):
    font_bytes=None
    if font_fingerprint:
        if font is None:raise ExecutionFailure('MOTION_FONT_MISSING','固定动效字体不可用。')
        program['fontFingerprint']=font_fingerprint;font_bytes=base64.b64encode(font.read(font_fingerprint)).decode('ascii')
    value={'protocol':1,'projectId':context.project_id,'jobId':context.job_id,'executionId':context.execution_id,
        'fingerprint':fingerprint,'program':program,'width':output.get('width',program['scene']['width']),
        'height':output.get('height',program['scene']['height']),'resources':encoded,'font':font_bytes}
    raw=json.dumps(value,ensure_ascii=True,separators=(',',':'))
    if len(raw)>MAX_INPUT:raise ExecutionFailure('MOTION_INPUT_TOO_LARGE','供帧输入超过预算。')
    return value,raw


@contextmanager
def candidate_input(context,publication,font,bundle):
    from ..modules.motion.validation import checked_program
    from ..modules.motion.generation_contract import fingerprint
    snapshot=context.snapshot;config=snapshot['configuration']
    if config['type']=='motion_inspect':
        scene=bundle['scene']
        fixed=dict(output={k:scene[k] for k in ['width','height','duration','ticksPerSecond','frameRate']},
                   fontFingerprint=config['fontFingerprint'],resources=list(bundle['resources'].values()),
                   rendererVersion=config['rendererVersion'],spatialPolicy=bundle.get('spatialPolicy'),
                   limits=dict(maxResourceBytes=64*1024*1024))
    elif config['type']=='generation' and config['spec']['kind']=='motion':
        fixed=config['motionGeneration']
    else:
        raise ExecutionFailure('MOTION_INPUT_CHANGED','候选试绘必须属于固定的动效生成任务。')
    program=checked_program(bundle,fixed,publication.catalog)
    with ExitStack() as leases:
        handles={};rows={}
        # Check every frozen input, even if a malformed candidate drops a resource.
        for row in snapshot['resolvedInputs']:
            context.check_stop();ref=row['asset'];aid=ref['assetId']
            if aid in handles:continue
            content=publication.open_content(context.project_id,aid);leases.callback(content.close)
            if content.fingerprint!=ref['fingerprint'] or content.metadata!=row['metadata']:
                raise ExecutionFailure('MOTION_INPUT_CHANGED','固定生成参考或资源已变化。')
            handles[aid]=content;rows[aid]=row
        encoded={};total=0
        for ref in fixed['resources']:
            context.check_stop();content=handles.get(ref['assetId'])
            if content is None or rows[ref['assetId']]['asset']!=ref:
                raise ExecutionFailure('MOTION_INPUT_CHANGED','生成资源不在固定输入中。')
            body=content.handle.read(fixed['limits']['maxResourceBytes']+1);total+=len(body)
            if total>fixed['limits']['maxResourceBytes'] or 'sha256:'+sha256(body).hexdigest()!=ref['fingerprint']:
                raise ExecutionFailure('MOTION_RESOURCE_INVALID','生成资源超出预算或固定字节不符。')
            if any(a==ref for a in program['resources'].values()):encoded[ref['assetId']]=base64.b64encode(body).decode('ascii')
        identity=fingerprint({'input':snapshot['inputFingerprint'],'candidate':program['sourceFingerprint'],'configuration':fixed})
        yield encoded_input(context,program,encoded,font,fixed['fontFingerprint'],fixed['output'],identity)


@contextmanager
def frame_input(context,publication,font,source=None,candidate=None):
    if candidate is not None:
        if source is not None:raise ExecutionFailure('MOTION_INPUT_CHANGED','候选与正式分镜来源不能混用。')
        with candidate_input(context,publication,font,candidate) as value:yield value
    else:
        with frozen_input(context,publication,font,source) as value:yield value


def atomic_json(path,value):
    temporary=path.with_suffix('.tmp')
    with temporary.open('w',encoding='utf-8') as file:json.dump(value,file,ensure_ascii=True,separators=(',',':'))
    temporary.replace(path)


def png_frame(raw,width,height):
    if (len(raw)<33 or len(raw)>MAX_FRAME or raw[:8]!=b'\x89PNG\r\n\x1a\n'
        or raw[12:16]!=b'IHDR' or struct.unpack('>II',raw[16:24])!=(width,height)
        or raw[24]!=8 or raw[25] not in {2,6}):
        raise ExecutionFailure('MOTION_FRAME_FORMAT','宿主返回的 PNG 尺寸或格式不符。')
    return raw


@contextmanager
def frozen_input(context,publication,font=None,source=None):
    snapshot=context.snapshot;config=snapshot['configuration'];rows=snapshot['resolvedInputs']
    if source is None:
        source=next(r for r in rows if r['role']=='motion.source')
        fingerprint=snapshot['inputFingerprint'];font_fingerprint=config.get('fontFingerprint')
    else:
        if config['type']!='timeline_render':raise ExecutionFailure('MOTION_INPUT_CHANGED','显式分镜来源须归属时间线任务。')
        source=next((r for r in rows if r['role']=='motion' and r['asset']==source),None)
        if source is None:raise ExecutionFailure('MOTION_INPUT_CHANGED','分镜不在冻结任务输入中。')
        refs=[source['asset'],*source['metadata']['dependencies']]
        selected=[]
        for ref in refs:
            row=next((r for r in rows if r['asset']==ref),None)
            if row is None:raise ExecutionFailure('MOTION_INPUT_CHANGED','分镜依赖不在冻结任务输入中。')
            selected.append(row)
        rows=selected
        fingerprint='sha256:'+sha256(rfc8785.dumps({'input':snapshot['inputFingerprint'],'source':source['asset']})).hexdigest()
        font_fingerprint=config['motionFontFingerprint']
    with ExitStack() as resources:
        handles={}
        for row in rows:
            context.check_stop();ref=row['asset'];content=publication.open_content(context.project_id,ref['assetId'])
            resources.callback(content.close)
            if content.fingerprint!=ref['fingerprint'] or content.metadata!=row['metadata']:
                raise ExecutionFailure('MOTION_INPUT_CHANGED','固定动效或资源身份已变化。')
            handles[ref['assetId']]=content
        raw=handles[source['asset']['assetId']].handle.read(1024*1024+1)
        bundle=loads(raw);program=compile_program(bundle,publication.catalog)
        if config['type']=='timeline_render' and config['motionRendererVersion']!=program['rendererVersion']:
            raise ExecutionFailure('MOTION_RENDERER_CHANGED','冻结的动效绘制器版本不可用。')
        if program['sourceFingerprint']!=source['asset']['fingerprint']:
            raise ExecutionFailure('MOTION_INPUT_CHANGED','分镜内容与固定指纹不符。')
        encoded={};total=0
        for ref in program['resources'].values():
            if ref['assetId'] in encoded:continue
            context.check_stop();body=handles[ref['assetId']].handle.read(64*1024*1024+1);total+=len(body)
            if total>64*1024*1024 or 'sha256:'+sha256(body).hexdigest()!=ref['fingerprint']:
                raise ExecutionFailure('MOTION_RESOURCE_INVALID','固定资源超出预算或内容不符。')
            encoded[ref['assetId']]=base64.b64encode(body).decode('ascii')
        output=config.get('output',{})
        size=program['scene'] if output.get('padToEven') else output
        yield encoded_input(context,program,encoded,font,font_fingerprint,size,fingerprint)


class DesktopMotionFrames:
    def __init__(self,publication):self.publication=publication;self.directory=None;self._lock=Lock();self._browser=None;self._checked=0
    def configure(self,web_directory):
        self.directory=Path(web_directory)/'motion-host' if web_directory else None
    def executable(self):
        if os.environ.get('CHROMIUM_PATH'):return os.environ['CHROMIUM_PATH'] if Path(os.environ['CHROMIUM_PATH']).is_file() else None
        if self._browser and Path(self._browser).is_file():return self._browser
        if time.monotonic()-self._checked<10:return None
        self._checked=time.monotonic()
        candidate=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium') or shutil.which('google-chrome')
        if not candidate:
            from .desktop_resources import chromium_candidates
            candidate=next((str(path) for path in chromium_candidates() if path.is_file()),None)
        if candidate and Path(candidate).is_file():self._browser=candidate;return candidate
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                candidate=p.chromium.executable_path
                expected=Path(candidate)
                managed=Path(sys.prefix)/'share/ms-playwright'/expected.parent.parent.name/expected.parent.name/expected.name
                self._browser=str(expected) if expected.is_file() else str(managed) if managed.is_file() else None
                return self._browser
        except (ImportError,OSError):return None
    def available(self):return bool(self.directory and (self.directory/'index.html').is_file() and (self.directory/'motion-host.js').is_file() and self.executable())

    @contextmanager
    def session(self,context,source=None,*,candidate=None):
        from ..modules.jobs.resources import resource_scope
        with resource_scope(context,{'frames':1}):
            with self._session(context,source,candidate=candidate) as session:yield session

    @contextmanager
    def _session(self,context,source=None,*,candidate=None):
        while not self._lock.acquire(timeout=.05):context.check_stop()
        try:
            acquired=getattr(context,'resource_acquired',None)
            if acquired:acquired()
            context.check_stop()
            if not self.available():raise ExecutionFailure('MOTION_RENDERER_UNAVAILABLE','未找到正式动效页面或受控 Chromium。')
            from playwright.sync_api import sync_playwright
            with frame_input(context,self.publication,getattr(self,'font',None),source,candidate) as (value,raw),sync_playwright() as p:
                browser=p.chromium.launch(executable_path=self.executable(),headless=True,chromium_sandbox=False,
                    args=['--disable-background-networking'])
                try:
                    page=browser.new_page();page.set_default_timeout(10000)
                    page.goto((self.directory/'index.html').resolve().as_uri(),timeout=15000)
                    page.wait_for_function('!!window.opendirectorMotionFrames')
                    session=DesktopFrameSession(context,page,value)
                    session.call('begin')
                    for offset in range(0,len(raw),CHUNK):context.check_stop();session.call('append',raw[offset:offset+CHUNK])
                    session.call('commit');session.wait('ready',45)
                    yield session
                finally:browser.close()
        except (ExecutionFailure,ExecutionCancelled,ExecutionInterrupted,ContractError):raise
        except Exception as error:raise ExecutionFailure('MOTION_HOST_FAILED','正式供帧宿主失败：'+str(error)) from error
        finally:self._lock.release()


class DesktopFrameSession:
    def __init__(self,context,page,value):
        self.context,self.page,self.value=context,page,value;self.timings=FrameTimings()
    def statistics(self):return self.timings.statistics()
    def call(self,name,*args):
        self.context.check_stop()
        return self.page.evaluate('([name,args])=>window.opendirectorMotionFrames[name](...args)',[name,list(args)])
    def wait(self,phase,timeout):
        deadline=time.monotonic()+timeout
        while True:
            state=json.loads(self.call('state'))
            if state['phase']=='error':raise ExecutionFailure('MOTION_FRAME_FAILED',state['error'],details=state.get('diagnostic'))
            if state['phase']==phase:
                if any(state.get(k)!=self.value[k] for k in ('jobId','executionId','fingerprint')):
                    raise ExecutionFailure('MOTION_FRAME_IDENTITY','供帧执行身份不符。')
                return state
            if time.monotonic()>deadline:raise ExecutionFailure('MOTION_FRAME_TIMEOUT','正式动效供帧超时。')
            self.context.wait(.02)
    def frame(self,number):
        started=time.perf_counter()
        if not self.call('prepare',number):raise ExecutionFailure('MOTION_FRAME_REJECTED','绘制实例未就绪。')
        state=self.wait('frame',15)
        if state['frame']!=number:raise ExecutionFailure('MOTION_FRAME_ORDER','目标帧身份不符。')
        raw=base64.b64decode(self.call('base64'),validate=True)
        if len(raw)!=state['size'] or 'sha256:'+sha256(raw).hexdigest()!=state['pngFingerprint']:raise ExecutionFailure('MOTION_FRAME_FORMAT','PNG 传输不完整或摘要不符。')
        png_frame(raw,self.value['width'],self.value['height']);self.call('release',number)
        self.timings.add(state,len(raw),(time.perf_counter()-started)*1000);return raw


class HarmonyMotionFrames:
    """Single application-owned ArkWeb, bounded one-frame-at-a-time file handoff."""
    def __init__(self,publication,root):
        self.publication,self.root=publication,Path(root);self._lock=Lock()
        self.root.mkdir(parents=True,exist_ok=True)
        if self.root.is_symlink():raise ExecutionFailure('MOTION_FRAME_PATH','供帧目录不安全。')
    def configure(self,_web_directory):
        if getattr(self,'_configured',False):return
        self._configured=True
        # Called after the application instance owns its host; cancel a dead host's handoff.
        (self.root/'request.json').unlink(missing_ok=True)
        from uuid import UUID
        for directory in self.root.iterdir():
            try:
                if str(UUID(directory.name))!=directory.name or directory.is_symlink() or not directory.is_dir():continue
            except ValueError:continue
            deadline=time.monotonic()+2
            while (directory/'claim').exists() and not (directory/'released').exists() and time.monotonic()<deadline:time.sleep(.02)
            shutil.rmtree(directory)
    def available(self):
        try:
            value=json.loads((self.root/'host.json').read_text())
            return value.get('protocol')==1 and 0<=time.time()*1000-value['updatedAt']<5000
        except (OSError,ValueError,KeyError,TypeError):return False

    @contextmanager
    def session(self,context,source=None,*,candidate=None):
        from ..modules.jobs.resources import resource_scope
        with resource_scope(context,{'frames':1}):
            with self._session(context,source,candidate=candidate) as session:yield session

    @contextmanager
    def _session(self,context,source=None,*,candidate=None):
        while not self._lock.acquire(timeout=.05):context.check_stop()
        directory=self.root/context.execution_id
        try:
            acquired=getattr(context,'resource_acquired',None)
            if acquired:acquired()
            context.check_stop()
            if not self.available():raise ExecutionFailure('MOTION_RENDERER_UNAVAILABLE','应用供帧 ArkWeb 尚未就绪。')
            directory.mkdir(exist_ok=False)
            with frame_input(context,self.publication,getattr(self,'font',None),source,candidate) as (value,raw):
                (directory/'input.json').write_text(raw,encoding='utf-8')
                identity={k:value[k] for k in ('protocol','jobId','executionId','fingerprint')}
                atomic_json(self.root/'request.json',identity)
                session=HarmonyFrameSession(context,directory,value)
                session.wait('ready.json',identity,45)
                yield session
        finally:
            try:
                request=self.root/'request.json'
                if request.exists() and json.loads(request.read_text()).get('executionId')==context.execution_id:request.unlink()
                deadline=time.monotonic()+2
                while (directory/'claim').exists() and not (directory/'released').exists() and time.monotonic()<deadline:time.sleep(.02)
                if directory.is_dir() and not directory.is_symlink():shutil.rmtree(directory)
            finally:self._lock.release()


class HarmonyFrameSession:
    def __init__(self,context,directory,value):
        self.context,self.directory,self.value=context,directory,value;self.timings=FrameTimings()
    def statistics(self):return self.timings.statistics()
    def wait(self,name,identity,timeout):
        deadline=time.monotonic()+timeout;path=self.directory/name
        while True:
            self.context.check_stop()
            if (self.directory/'error.json').is_file():
                error=json.loads((self.directory/'error.json').read_text());raise ExecutionFailure('MOTION_FRAME_FAILED',error.get('message','ArkWeb 绘制失败。'),details=error.get('diagnostic'))
            if path.exists():
                value=json.loads(path.read_text())
                if any(value.get(k)!=v for k,v in identity.items()):raise ExecutionFailure('MOTION_FRAME_IDENTITY','ArkWeb 回执身份不符。')
                return value
            if time.monotonic()>deadline:raise ExecutionFailure('MOTION_FRAME_TIMEOUT','ArkWeb 供帧超时。')
            self.context.wait(.02)
    def frame(self,number):
        started=time.perf_counter()
        identity={k:self.value[k] for k in ('protocol','jobId','executionId','fingerprint')};identity['frame']=number
        for name in ['frame.json','frame.png']:(self.directory/name).unlink(missing_ok=True)
        atomic_json(self.directory/'next.json',identity)
        response=self.wait('frame.json',identity,15);path=self.directory/'frame.png'
        if not path.is_file() or path.is_symlink() or path.stat().st_size>MAX_FRAME:raise ExecutionFailure('MOTION_FRAME_FORMAT','ArkWeb 帧文件不可用。')
        raw=path.read_bytes()
        if len(raw)!=response.get('size') or 'sha256:'+sha256(raw).hexdigest()!=response.get('pngFingerprint'):
            raise ExecutionFailure('MOTION_FRAME_FORMAT','ArkWeb PNG 交付校验失败。')
        raw=png_frame(raw,self.value['width'],self.value['height'])
        self.timings.add(response,len(raw),(time.perf_counter()-started)*1000);return raw
