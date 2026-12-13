"""4B codec prerequisite checks; not formal media-edit Jobs or full 4B closure."""
import array
import json
import os
from pathlib import Path
import shutil
import sys
import time

from opendirector_contracts import ContractError
from opendirector_backend.modules.media.execution import LocalMediaExecution
from .harmony_media import MediaFoundation,uid,verified_files

ENCODERS=['libwebp','libmp3lame','libvorbis','libopus','libvpx-vp9','libx264','aac']

class CodecValidation(MediaFoundation):
    def __init__(self,runtime,bundle):
        super().__init__(runtime,bundle,stage='4B-codecs',directory='media-4b-codecs')

    def read(self):
        value=super().read();value['fixture']=(value['report'] or {}).get('fixture')
        value['scope']='codec-prerequisite-not-full-4B';return value

    def _persist(self):
        super()._persist()
        history=self.root/'reports';history.mkdir(exist_ok=True)
        path=history/(self.report['requestId']+'.json')
        temporary=path.with_suffix('.tmp')
        with temporary.open('w') as handle:
            json.dump(self.report,handle,ensure_ascii=False,indent=2);handle.flush();os.fsync(handle.fileno())
        temporary.replace(path)
        descriptor=os.open(history,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(descriptor)
        finally:os.close(descriptor)

    def start(self,request_id,work):
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',request_id)
        with self.lock:
            history=self.root/'reports'/(request_id+'.json')
            if history.exists():
                report=json.loads(history.read_text())
                return dict(stage=self.stage,report=report,fixture=report.get('fixture'),scope='codec-prerequisite-not-full-4B',userAcceptancePending=True,liveModelRequests=0)
            return super().start(request_id,work)

    def _progress(self,phase,**detail):
        with self.lock:
            self.report['activity']={**self.report.get('activity',{}),**detail,'phase':phase,'updatedAt':time.time()}
            self._persist()

    def _probe(self,path):
        return json.loads(self._command([self.bundle/'bin/ffprobe','-v','error','-show_streams','-show_format','-of','json',path]))

    def _encode(self,args):
        value=json.loads(self._command([sys.executable,'-m','tests.fixtures.harmony.legacy.opendirector_local.codec_measure',
            self.bundle/'bin/ffmpeg','-v','error','-nostdin','-y','-threads','1','-filter_threads','1',*args,'-threads','1',self.output],timeout=300))
        if value['returncode']:raise RuntimeError(value['error'])
        return value

    def _pcm(self,path):
        r=self.runtime.processes.run([str(self.bundle/'bin/ffmpeg'),'-v','error','-i',str(path),'-vn','-f','s16le','-ar','48000','-ac','1','-'],30,check=self._check_stop)
        if r.returncode:raise RuntimeError(r.stderr.decode(errors='replace')[-1000:])
        return array.array('h',r.stdout)

    def _audio(self,path,expected_duration):
        samples=self._pcm(path)
        if abs(len(samples)/48000-expected_duration)>.09:raise RuntimeError('重新解码后的音频时长不匹配')
        peak=max((abs(x) for x in samples),default=0)
        if peak<500:raise RuntimeError('重新解码音频为空或静音')
        # 20 ms windows, expected pulses at .5 and 1.5 after trimming [.5,2.5].
        active=[sum(x*x for x in samples[i:i+960])/max(1,len(samples[i:i+960]))>400**2 for i in range(0,len(samples),960)]
        starts=[round(i*.02,3) for i,on in enumerate(active) if on and (i==0 or not active[i-1])]
        if len(starts)!=2 or any(abs(a-b)>.08 for a,b in zip(starts,[.5,1.5])):raise RuntimeError('提示音定位不匹配：'+str(starts))
        return dict(decodedSeconds=len(samples)/48000,audioPeak=peak,pulseStartsSeconds=starts)

    def _publish(self,path,kind):
        self._check_stop();pid=self.report['fixture']['projectId'];runtime=self.runtime
        def command(name,payload,versions=()):
            receipt=runtime.commands.submit(dict(contractVersion=1,projectId=pid,operationId=uid(),command=name,payload=payload,expectedVersions=list(versions)),origin='system')
            if receipt['outcome']!='applied':raise RuntimeError(str(receipt))
            return receipt
        nid=command('node.create',dict(kind=kind,title=path.name,position=dict(x=len(self.report['fixture']['items'])*80,y=0)))['location']['nodeId']
        # Persist the created node before import; an interrupted import never repeats it.
        item=dict(name=path.name,kind=kind,nodeId=nid,assetId=None,status='importing')
        with self.lock:self.report['fixture']['items'].append(item);self._persist()
        self._progress('upload-write',file=path.name,nodeId=nid)
        upload=runtime.assets.start_file_upload(pid,path.name)
        try:
            with path.open('rb') as handle:
                while block:=handle.read(1024*1024):self._check_stop();upload.write(block)
            self._progress('upload-probe',file=path.name,nodeId=nid)
            staged=upload.finish(check=self._check_stop)
            self._progress('import-preview',file=path.name,nodeId=nid)
            preview=runtime.queries.execute(dict(contractVersion=1,projectId=pid,query='node.import_file_preview',payload=dict(nodeId=nid,importToken=staged['importToken'],name=path.name)))
            self._progress('import-command',file=path.name,nodeId=nid)
            result=command('node.import_file',dict(nodeId=nid,importToken=staged['importToken'],name=path.name,incomingPolicy='reject',impactFingerprint=None),preview['expectedVersions'])
            self._progress('import-readback',file=path.name,nodeId=nid)
            state=runtime.projects.read(pid);rv=next(v for v in state['resultVersions'] if v['id']==result['location']['resultVersionId'])
            with self.lock:item.update(assetId=rv['asset']['assetId'],status='available');self._persist()
        finally:upload.abort()

    def _run(self):
        def check(name,fn,fatal=False):
            self._check_stop();started=time.monotonic()
            self._progress('processing',check=name,file=None,nodeId=None)
            try:detail=fn();value=dict(name=name,status='passed',detail=detail)
            except InterruptedError:raise
            except Exception as error:value=dict(name=name,status='failed',detail=str(error)[:3000])
            value['elapsedMs']=round(1000*(time.monotonic()-started))
            with self.lock:self.report['checks'].append(value);self.report['activity'].update(phase=value['status'],updatedAt=time.time());self._persist()
            if fatal and value['status']!='passed':raise RuntimeError(value['detail'])
        check('bundle-integrity',lambda:verified_files(self.bundle,json.loads((self.bundle/'manifest.json').read_text())) or 'all files matched',True)
        def capabilities():
            enc=self._command([self.bundle/'bin/ffmpeg','-hide_banner','-encoders'])
            tokens=enc.split()
            if any(name not in tokens for name in ENCODERS):raise RuntimeError('Missing encoders: '+str([n for n in ENCODERS if n not in tokens]))
            return dict(encoders=ENCODERS,executionRequired=True)
        check('required-encoders',capabilities,True)
        pid=self.runtime.projects.create('4B 编码器专项 · '+self.report['requestId'][:8])['id']
        with self.lock:
            self.report['fixture']=dict(projectId=pid,items=[],status='preparing')
            self.report['scopeDetail']='real encode/edit/decode and formal file import; no media-edit Jobs or timeline render'
            self._persist()
        work=self.root/self.report['requestId'];work.mkdir(exist_ok=True)
        try:
            for name,kind in [('alpha.webp','image'),('tone.mp3','audio'),('tone-vorbis.ogg','audio'),('tone-opus.ogg','audio'),('flash.webm','video'),('flash.mp4','video')]:
                source=self.bundle/'codec-fixtures'/name
                def edit(source=source,name=name,kind=kind):
                    self.output=work/('edited-'+name)
                    args=['-i',source];measurement={}
                    if kind=='image':args+=['-vf','crop=96:64:16:8:exact=1','-frames:v','1','-c:v','libwebp','-lossless','1']
                    elif kind=='audio':
                        streams=self._probe(source)['streams'];stream=next(s for s in streams if s['codec_type']=='audio')
                        mime='audio/mpeg' if source.suffix=='.mp3' else 'audio/ogg'
                        args+=['-map','0:a:0','-af','atrim=start=0.5:end=2.5,asetpts=PTS-0.5/TB',*LocalMediaExecution.audio_options(None,stream,mime)]
                    else:
                        args+=['-map','0:v:0','-vf','trim=start=0.5:end=2.5,setpts=PTS-0.5/TB','-fps_mode','passthrough']
                        args+=['-c:v','libx264','-preset','medium','-crf','18','-pix_fmt','yuv420p'] if source.suffix=='.mp4' else ['-c:v','libvpx-vp9','-crf','24','-b:v','0']
                        args+=['-map','0:a:0','-af','atrim=start=0.5:end=2.5,asetpts=PTS-0.5/TB','-c:a','aac' if source.suffix=='.mp4' else 'libopus','-b:a','160k']
                    measurement=self._encode(args);facts=self._probe(self.output)
                    codec_names=[s['codec_name'] for s in facts['streams']]
                    expected={'alpha.webp':['webp'],'tone.mp3':['mp3'],'tone-vorbis.ogg':['vorbis'],'tone-opus.ogg':['opus'],'flash.webm':['vp9','opus'],'flash.mp4':['h264','aac']}[name]
                    if sorted(codec_names)!=sorted(expected):raise RuntimeError('输出编码不匹配：'+str(codec_names))
                    if kind=='image':
                        from PIL import Image,ImageChops
                        with Image.open(source) as original,Image.open(self.output) as edited:
                            expected_image=original.convert('RGBA').crop((16,8,112,72));actual=edited.convert('RGBA')
                            if actual.size!=(96,64) or ImageChops.difference(expected_image,actual).getbbox(alpha_only=False):raise RuntimeError('WebP 无损裁剪／透明度未保留')
                        detail=dict(alphaAndPixelsPreserved=True,width=96,height=64)
                    else:
                        detail=self._audio(self.output,2)
                        if kind=='video':
                            stream=next(s for s in facts['streams'] if s['codec_type']=='video')
                            if (stream['width'],stream['height'])!=(320,180):raise RuntimeError('视频尺寸错误')
                            # Actual frame decode and flash/beep alignment; inspect the white marker at .5 s.
                            r=self.runtime.processes.run([str(self.bundle/'bin/ffmpeg'),'-v','error','-i',str(self.output),'-ss','0.5','-frames:v','1','-vf','crop=20:20:0:0','-pix_fmt','rgb24','-f','rawvideo','-'],30,check=self._check_stop)
                            if r.returncode or len(r.stdout)!=1200 or sum(r.stdout)/1200<220:raise RuntimeError('重解码视频闪光标记与音频定位不匹配')
                            detail.update(width=320,height=180,flashAtSeconds=.5)
                    self._publish(source,kind);self._publish(self.output,kind)
                    return dict(codecs=codec_names,outputBytes=self.output.stat().st_size,measurement=measurement,**detail)
                check('edit-decode-'+name,edit)
            for width,height in [(1280,720),(1920,1080)]:
                def performance(width=width,height=height):
                    self.output=work/f'vp9-{height}p.webm'
                    # One second with motion; same default VP9 quality/thread policy as the editor.
                    m=self._encode(['-f','lavfi','-i',f'testsrc2=s={width}x{height}:r=30:d=1','-an','-c:v','libvpx-vp9','-crf','24','-b:v','0'])
                    self._command([self.bundle/'bin/ffmpeg','-v','error','-i',self.output,'-f','null','-'],60)
                    data=self._probe(self.output);stream=data['streams'][0]
                    if (stream['width'],stream['height'])!=(width,height):raise RuntimeError('性能样本尺寸不匹配')
                    self._publish(self.output,'video')
                    return dict(**m,frames=30,mediaSeconds=1,secondsPerMediaSecond=m['elapsedMs']/1000,thresholdApplied=False,
                                note='one-second synthetic sample; not long-form speed or memory acceptance')
                check(f'vp9-{height}p-observation',performance)
            self._check_stop()
            with self.lock:
                self.report['fixture']['status']='ready'
                self.report.update(status='finished',passed=all(c['status']=='passed' for c in self.report['checks']),finishedAt=time.time());self._persist()
        finally:shutil.rmtree(work,ignore_errors=True)
