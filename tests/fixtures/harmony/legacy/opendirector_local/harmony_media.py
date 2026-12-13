"""4A diagnostics over real tools and formal fixture imports; no model calls."""
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
from threading import Event, RLock, Thread
import time
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_backend.modules.media.video_frames import VideoFrames


def uid():return str(uuid4())

def verified_files(bundle, manifest):
    for item in manifest['files']:
        relative=Path(item['path'])
        if relative.is_absolute() or '..' in relative.parts:raise ValueError('Unsafe media inventory')
        path=bundle/relative
        if path.is_symlink() or not path.is_file() or path.stat().st_size!=item['size'] or sha256(path.read_bytes()).hexdigest()!=item['sha256']:
            raise ContractError('MEDIA_BUNDLE_CHANGED','媒体制品与固定清单不一致：'+item['path'])


class MediaFoundation:
    def __init__(self,runtime,bundle,*,stage="4A",directory="media-4a"):
        self.stage=stage
        self.runtime=runtime;self.bundle=Path(bundle).resolve();self.lock=RLock();self.cancel=Event();self.thread=None
        self.root=runtime.paths.application_paths().data/directory;self.root.mkdir(parents=True,exist_ok=True)
        self.report_path=self.root/'report.json';self.fixture_path=self.root/'fixture.json'
        self.report=json.loads(self.report_path.read_text()) if self.report_path.exists() else None
        if self.report and self.report['status']=='running':
            self.report.update(status='interrupted',passed=False);self._persist()
        self.frames=VideoFrames(runtime.assets,runtime.processes,runtime.paths.cache/'media-4a',
            ffprobe=str(self.bundle/'bin/ffprobe'),ffmpeg=str(self.bundle/'bin/ffmpeg'))

    def _persist(self):
        temporary=self.report_path.with_suffix('.tmp')
        with temporary.open('w') as f:json.dump(self.report,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        temporary.replace(self.report_path)

    def read(self):
        with self.lock:return dict(stage=self.stage,report=deepcopy(self.report),fixture=json.loads(self.fixture_path.read_text()) if self.fixture_path.exists() else None,
            userAcceptancePending=True,liveModelRequests=0)

    def start(self,request_id,work):
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',request_id)
        with self.lock:
            if self.report and self.report['requestId']==request_id:return self.read()
            if self.thread and self.thread.is_alive():raise ContractError('MEDIA_CHECK_BUSY','媒体检查正在运行，请先停止或等待。')
            self.cancel.clear();self.report=dict(stage=self.stage,requestId=request_id,status='running',passed=False,
                scope='device' if platform.system()=='HarmonyOS' else 'development-host',checks=[],startedAt=time.time(),
                userAcceptancePending=True,liveModelRequests=0,formalRenderJobs=0)
            self._persist()
            run_id=request_id
            def run():
                try:work(self._run)
                except BaseException as error:
                    with self.lock:
                        self.report.update(status='stopped' if self.cancel.is_set() else 'failed',passed=False,error=str(error)[:1500]);self._persist()
                finally:
                    output=self.root/(run_id+'.mp4')
                    if output.exists():output.unlink()
            self.thread=Thread(target=run,name='opendirector-media-4a',daemon=True);self.thread.start();return self.read()

    def stop(self,request_id):
        with self.lock:
            if not self.report or request_id!=self.report['requestId']:raise ContractError('INVALID_ARGUMENT','原媒体检查编号不匹配。')
            self.cancel.set();return self.read()

    def _check_stop(self):
        if self.cancel.is_set():raise InterruptedError('用户停止媒体检查')

    def _command(self,args,timeout=30):
        self._check_stop();r=self.runtime.processes.run([str(x) for x in args],timeout,check=self._check_stop)
        if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace')[-3000:])
        return r.stdout.decode(errors='replace')

    def _run(self):
        bundle=self.bundle;ff=bundle/'bin/ffmpeg';fp=bundle/'bin/ffprobe';output=self.root/(self.report['requestId']+'.mp4')
        def check(name,fn):
            self._check_stop();start=time.monotonic()
            try:detail=fn();result=dict(name=name,status='passed',detail=detail)
            except InterruptedError:raise
            except Exception as e:result=dict(name=name,status='failed',detail=str(e)[:3000])
            result['elapsedMs']=round((time.monotonic()-start)*1000)
            with self.lock:self.report['checks'].append(result);self._persist()
            if name=='bundle-integrity' and result['status']!='passed':raise ContractError('MEDIA_BUNDLE_CHANGED','媒体制品校验失败，拒绝执行。')
        check('bundle-integrity',lambda: (verified_files(bundle,json.loads((bundle/'manifest.json').read_text())) or 'all files matched'))
        for name,tool in [('ffmpeg-version',ff),('ffprobe-version',fp)]:check(name,lambda tool=tool:self._command([tool,'-version']).splitlines()[0])
        def codecs():
            enc=self._command([ff,'-hide_banner','-encoders']);dec=self._command([ff,'-hide_banner','-decoders'])
            for name in ['libx264','aac']:
                if name not in enc:raise RuntimeError('缺少编码器 '+name)
            for name in ['h264','aac','png','mjpeg','pcm_s16le']:
                if name not in dec:raise RuntimeError('缺少解码器 '+name)
            return dict(encoders=['libx264','aac'],decoders=['h264','aac','png','mjpeg','pcm_s16le'])
        check('required-codecs',codecs)
        def filters():
            text=self._command([ff,'-hide_banner','-filters'])
            names=['scale','pad','setsar','setpts','fps','tpad','trim','premultiply','format','setparams','atrim','asetpts','aresample','aformat','apad','volume','adelay','amix','alimiter','drawtext']
            for name in names:
                if not any(name==token for token in text.split()):raise RuntimeError('缺少滤镜 '+name)
            return names
        check('required-filters',filters)
        font=bundle/'fonts/NotoSansCJKsc-Regular.otf'
        def layout():
            from PIL import ImageFont
            from opendirector_backend.modules.timeline import fonts
            from opendirector_backend.modules.timeline.fonts import default_style,layout
            if fonts.font_file().resolve()!=font:raise RuntimeError('应用未使用固定字体')
            face=ImageFont.truetype(str(font),24)
            if face.getlength('鸿蒙字幕，向星海出发。')<=0:raise RuntimeError('中文测量失败')
            return layout('鸿蒙字幕，向星海出发。',dict(width=1280,height=720),default_style())
        check('fixed-font-layout',layout)
        def render():
            caption=self.root/'caption.txt';caption.write_text('鸿蒙字幕，向星海出发。',encoding='utf8')
            # All paths are app owned. The filter parser still needs path quoting.
            from opendirector_backend.modules.timeline.execution import filter_path
            graph=f'[0:v]scale=320:180,pad=320:180:0:0,setsar=1,drawtext=fontfile=\'{filter_path(font)}\':textfile=\'{filter_path(caption)}\':expansion=none:fontsize=20:fontcolor=white:borderw=1:x=10:y=140[v];[1:a]atrim=duration=1,asetpts=PTS-STARTPTS,aresample=48000,volume=0.25[a];[2:a]atrim=duration=0.8,asetpts=PTS-STARTPTS,adelay=100:all=1,volume=0.25[b];[a][b]amix=inputs=2:normalize=0,alimiter=limit=0.98:level=disabled[m]'
            args=[ff,'-v','error','-nostdin','-y','-threads','1','-filter_complex_threads','1','-loop','1','-i',bundle/'fixtures/image.png','-i',bundle/'fixtures/bgm.wav','-i',bundle/'fixtures/voice.wav','-filter_complex',graph,'-map','[v]','-map','[m]','-t','1','-c:v','libx264','-preset','fast','-pix_fmt','yuv420p','-r','30','-c:a','aac','-ar','48000','-threads','1',output]
            self._command(args,60);facts=self.runtime.assets.probe.describe(output,'video',output.stat().st_size,browser_only=True,check=self._check_stop)
            if facts['width']!=320 or facts['height']!=180 or not facts['hasAudio']:raise RuntimeError('实际输出与小检查规格不符')
            raw=json.loads(self._command([fp,'-v','error','-show_streams','-of','json',output]))
            if set(s['codec_name'] for s in raw['streams'])!={'h264','aac'}:raise RuntimeError('实际编码不符合 H.264/AAC')
            pcm=self.runtime.processes.run([str(ff),'-v','error','-i',str(output),'-vn','-f','s16le','-ac','1','-ar','48000','-'],20,check=self._check_stop)
            import array
            samples=array.array('h',pcm.stdout)
            if pcm.returncode or not samples or max(abs(n) for n in samples)<100:raise RuntimeError('混音输出为空或静音')
            return dict(metadata=facts,scope='tool-smoke-only-not-formal-timeline-job',audioPeak=max(abs(n) for n in samples))
        check('real-encode-mix-subtitle',render)
        def timeout():
            try:self.runtime.processes.run([str(ff),'-v','error','-re','-f','lavfi','-i','anullsrc','-f','null','-'],.4,check=self._check_stop)
            except subprocess.TimeoutExpired:return 'timeout killed and reaped child'
            raise RuntimeError('预期超时没有发生')
        check('process-timeout-reap',timeout)
        self._check_stop()
        with self.lock:
            self.report.update(status='finished',passed=all(c['status']=='passed' for c in self.report['checks']),finishedAt=time.time());self._persist()
        if output.exists():output.unlink()

    def fixture(self):
        """Explicitly import controlled files through existing commands, retain the project."""
        with self.lock:
            if self.fixture_path.exists():
                prior=json.loads(self.fixture_path.read_text())
                if prior.get('status')!='ready':raise ContractError('MEDIA_FIXTURE_INCOMPLETE','受控素材准备曾中断，原项目保留，请核对后处理；不会重新创建项目。')
                return prior
            manifest=json.loads((self.bundle/'manifest.json').read_text());verified_files(self.bundle,manifest)
            pid=self.runtime.projects.create('4A 媒体能力验证')['id'];items=[]
            self.fixture_path.write_text(json.dumps(dict(projectId=pid,status='preparing',items=[])))
            def command(name,payload,versions=()):
                receipt=self.runtime.commands.submit(dict(contractVersion=1,projectId=pid,operationId=uid(),command=name,payload=payload,expectedVersions=list(versions)),origin='system')
                if receipt['outcome']!='applied':raise RuntimeError(str(receipt))
                return receipt
            for name,kind,title in [('clip-a.mp4','video','4A 视频 A'),('clip-b.mp4','video','4A 视频 B'),('image.png','image','4A 图片'),('bgm.wav','audio','4A BGM 提示音'),('voice.wav','audio','4A 旁白占位提示音')]:
                nid=command('node.create',dict(kind=kind,title=title,position=dict(x=len(items)*80,y=0)))['location']['nodeId']
                upload=self.runtime.assets.start_file_upload(pid,name)
                try:
                    with (self.bundle/'fixtures'/name).open('rb') as f:
                        while block:=f.read(1024*1024):upload.write(block)
                    staged=upload.finish()
                    preview=self.runtime.queries.execute(dict(contractVersion=1,projectId=pid,query='node.import_file_preview',payload=dict(nodeId=nid,importToken=staged['importToken'],name=name)))
                    result=command('node.import_file',dict(nodeId=nid,importToken=staged['importToken'],name=name,incomingPolicy='reject',impactFingerprint=None),preview['expectedVersions'])
                    rv=result['location']['resultVersionId'];state=self.runtime.projects.read(pid);version=next(v for v in state['resultVersions'] if v['id']==rv)
                    items.append(dict(name=name,kind=kind,nodeId=nid,assetId=version['asset']['assetId']))
                finally:upload.abort()
            value=dict(projectId=pid,status='ready',items=items,scope='controlled-playback-fixture-not-formal-timeline-document',createdAt=time.time())
            temp=self.fixture_path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2));temp.replace(self.fixture_path)
            return value
