"""Retained 4B checks through public commands, real Jobs and formal results.

This is an application-owned validation project. It never runs models or
resubmits a previously accepted edit under a fresh operation identity.
"""
from copy import deepcopy
from io import BytesIO
import array
import json
import os
from pathlib import Path
import platform
from threading import Thread
import time
from uuid import UUID,uuid5
from opendirector_contracts import ContractError
from opendirector_backend.modules.media.operations import TICKS,duration
from .harmony_media import MediaFoundation,verified_files


class MediaEditValidation(MediaFoundation):
    def __init__(self,runtime,bundle,*,stage='4B',directory='media-4b'):
        super().__init__(runtime,bundle,stage=stage,directory=directory)
        self.frames=runtime.video_frames
        self.resuming=False

    def _persist(self):
        super()._persist()
        history=self.root/'reports';history.mkdir(exist_ok=True)
        path=history/(self.report['requestId']+'.json');temp=path.with_suffix('.tmp')
        with temp.open('w') as handle:
            json.dump(self.report,handle,ensure_ascii=False,indent=2);handle.flush();os.fsync(handle.fileno())
        temp.replace(path)
        fd=os.open(history,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)

    def read(self):
        with self.lock:report=deepcopy(self.report)
        jobs=[]
        if report and report.get('projectId'):
            state=self.runtime.projects.read(report['projectId'])
            wanted=set(report.get('jobIds',[]))
            jobs=[dict(job={k:j.get(k) for k in ['id','revision','kind','operationId','status','phase','cancelRequested','outputs','error','checkpoint','dispatch']},
                       adoptions=[a for a in state['adoptionRecords'] if a['jobId']==j['id']]) for j in state['jobs'] if j['id'] in wanted]
        return dict(stage=self.stage,report=report,fixture=report.get('fixture') if report else None,jobs=jobs,
                    userAcceptancePending=True,liveModelRequests=0,scope='formal-media-edit-jobs-not-timeline-render')

    def start(self,request_id,work):
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',request_id)
        with self.lock:
            history=self.root/'reports'/(request_id+'.json')
            if self.report and self.report['requestId']==request_id:return self.read()
            if history.exists():
                old=json.loads(history.read_text());return dict(stage=self.stage,report=old,fixture=old.get('fixture'),jobs=[],userAcceptancePending=True,liveModelRequests=0)
            if self.thread and self.thread.is_alive():raise ContractError('MEDIA_CHECK_BUSY',self.stage+' 检查正在运行。')
            self.report=dict(stage=self.stage,requestId=request_id,status='running',passed=False,
                scope='device' if platform.system()=='HarmonyOS' else 'development-host',startedAt=time.time(),checks=[],
                projectId=None,fixture=None,operations={},jobIds=[],userAcceptancePending=True,liveModelRequests=0,formalRenderJobs=0,
                controlledFaults=self.runtime.media_faults is not None)
            self._persist();self._launch(work,False);return self.read()

    def resume(self,request_id,work):
        with self.lock:
            if not self.report or self.report['requestId']!=request_id:raise ContractError('INVALID_ARGUMENT','只能继续当前原验收请求。')
            if self.thread and self.thread.is_alive():return self.read()
            if self.report['status'] not in {'interrupted','failed'}:raise ContractError('MEDIA_CHECK_NOT_INTERRUPTED','仅中断或失败的原检查可以复核；停止后请主动新建一轮检查。')
            self.report.setdefault('reviewHistory',[]).append(dict(observedAt=time.time(),previousStatus=self.report['status'],previousError=self.report.get('error'),checks=deepcopy([c for c in self.report['checks'] if c['status']!='passed'])))
            self.report.update(status='running',passed=False);self.report.pop('error',None);self.report.pop('finishedAt',None)
            self._persist();self._launch(work,True);return self.read()

    def _launch(self,work,resuming):
        self.cancel.clear();self.resuming=resuming
        def run():
            try:work(self._run)
            except BaseException as error:
                stopping=not self.runtime.jobs.accepting
                if self.cancel.is_set() and not stopping:self._cancel_owned()
                with self.lock:
                    self.report.update(status='stopped' if self.cancel.is_set() else 'interrupted' if stopping else 'failed',passed=False,
                                       error=str(error)[:2000],finishedAt=time.time());self._persist()
            finally:
                if self.runtime.media_faults:self.runtime.media_faults.release([e['envelope']['operationId'] for e in self.report['operations'].values()])
        self.thread=Thread(target=run,name='opendirector-media-'+self.stage.lower(),daemon=True);self.thread.start()

    def stop(self,request_id,work=None):
        return super().stop(request_id)

    def _check_stop(self):
        super()._check_stop()
        if not self.runtime.jobs.accepting:raise InterruptedError('宿主正在停止，保留原检查及任务。')

    def _progress(self,name,phase='processing'):
        with self.lock:self.report['activity']=dict(check=name,phase=phase,updatedAt=time.time());self._persist()

    def _case(self,name,function):
        with self.lock:
            old=next((c for c in self.report['checks'] if c['name']==name),None)
            if old and old['status']=='passed':return old['detail']
        self._check_stop();self._progress(name);begun=time.monotonic()
        try:detail=function();item=dict(name=name,status='passed',detail=detail)
        except InterruptedError:raise
        except Exception as error:
            item=dict(name=name,status='failed',detail=dict(code=getattr(error,'code',type(error).__name__),message=str(error)[:2000]))
            if name.startswith('trim-'):
                evidence=self.report.get('alignmentEvidence',{}).get(name.removeprefix('trim-'))
                if evidence:item['detail']['alignment']=deepcopy(evidence)
        item['elapsedMs']=round(1000*(time.monotonic()-begun))
        with self.lock:
            self.report['checks']=[c for c in self.report['checks'] if c['name']!=name]+[item];self._persist()
        if item['status']!='passed':raise RuntimeError(name+': '+str(item['detail']))
        return item['detail']

    def _identity(self,label):return str(uuid5(UUID(self.report['requestId']),label))

    def _command(self,label,name,payload,versions=(),*,project_id=True):
        # Persist the exact envelope before dispatch. Receipt replay always uses
        # the same expected versions and payload, even after source selection changes.
        with self.lock:
            entry=self.report['operations'].get(label)
            if entry is None:
                envelope=dict(contractVersion=1,projectId=self.report['projectId'] if project_id else None,
                    operationId=self._identity(label),command=name,payload=deepcopy(payload),expectedVersions=deepcopy(list(versions)))
                entry=dict(envelope=envelope,receipt=None);self.report['operations'][label]=entry;self._persist()
            envelope=deepcopy(entry['envelope'])
        receipt=self.runtime.commands.submit(envelope,origin='system')
        with self.lock:
            entry['receipt']=deepcopy(receipt)
            for jid in receipt.get('jobIds',[]):
                if jid not in self.report['jobIds']:self.report['jobIds'].append(jid)
            self._persist()
        return receipt

    def _require(self,test,message):
        if not test:raise RuntimeError(message)

    def _query(self,key,payload):
        return self.runtime.queries.execute(dict(contractVersion=1,projectId=self.report['projectId'],query=key,payload=payload))

    def _node(self,nid):return next(n for n in self.runtime.projects.read(self.report['projectId'])['nodes'] if n['id']==nid)

    def _control(self,jid,action):
        observation=self._query('job.get',dict(jobId=jid));job=observation['task']['job']
        if action=='resume' and job['dispatch']['state']=='ready':return
        self._require(observation['task']['actions'][action]['available'],'原任务当前不允许 '+action)
        value=self._command('control/'+jid+'/'+action+'/'+str(job['revision']),'job.'+action,dict(jobId=jid),[dict(objectType='job',id=jid,revision=job['revision'])])
        self._require(value['outcome']=='applied','任务控制未接受：'+str(value))

    def _await(self,jid,expected='succeeded',timeout=180,*,allow_interrupted=False):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            self._check_stop();value=self._query('job.get',dict(jobId=jid));job=value['task']['job']
            if job['status']==expected:return value
            if job['status'] in {'succeeded','failed','cancelled'}:raise RuntimeError('任务结果不符合预期：'+str(job))
            if job['status']=='interrupted':
                if allow_interrupted:return value
                if self.resuming:self._control(jid,'resume')
                else:raise RuntimeError('任务中断，保留原任务：'+str(job))
            time.sleep(.1)
        raise RuntimeError('等待原任务超时，记录保留：'+jid)

    def _cancel_owned(self):
        # Stop affects only this validation request, never other projects/tasks.
        for jid in list(self.report['jobIds']):
            try:
                value=self._query('job.get',dict(jobId=jid))
                if value['task']['actions']['cancel']['available']:self._control(jid,'cancel')
            except (ContractError,RuntimeError):pass

    def _process(self,args,timeout=30):
        self._check_stop();result=self.runtime.processes.run([str(a) for a in args],timeout,check=self._check_stop)
        self._require(result.returncode==0,result.stderr.decode(errors='replace')[-1500:]);return result.stdout

    def _import(self,path,kind,label):
        old=next((i for i in self.report['fixture']['items'] if i['key']==label),None)
        if old:return old
        value=self._command('create/'+label,'node.create',dict(kind=kind,title=path.name,position=dict(x=len(self.report['fixture']['items'])*80,y=0)))
        self._require(value['outcome']=='applied',str(value));nid=value['location']['nodeId']
        saved=self.report['operations'].get('import/'+label)
        if saved:payload=saved['envelope']['payload'];versions=saved['envelope']['expectedVersions']
        else:
            upload=self.runtime.assets.start_file_upload(self.report['projectId'],path.name)
            try:
                with path.open('rb') as handle:
                    while block:=handle.read(1024*1024):self._check_stop();upload.write(block)
                staged=upload.finish(check=self._check_stop)
            except BaseException:upload.abort();raise
            preview=self._query('node.import_file_preview',dict(nodeId=nid,importToken=staged['importToken'],name=path.name))
            payload=dict(nodeId=nid,importToken=staged['importToken'],name=path.name,incomingPolicy='reject',impactFingerprint=None);versions=preview['expectedVersions']
        imported=self._command('import/'+label,'node.import_file',payload,versions)
        self._require(imported['outcome']=='applied',str(imported));item=self._asset(imported['location']['resultVersionId'],label,path.name,'original')
        with self.lock:self.report['fixture']['items'].append(item);self._persist()
        return item

    def _asset(self,rid,key,name,role):
        state=self.runtime.projects.read(self.report['projectId']);result=next(v for v in state['resultVersions'] if v['id']==rid)
        return dict(key=key,name=name,role=role,nodeId=result['nodeId'],assetId=result['asset']['assetId'],resultVersionId=rid,kind=result['asset']['kind'],status='available')

    def _result(self,label,observation):
        outputs=observation['task']['job']['outputs'];self._require(outputs,'正式任务没有输出')
        for out in outputs:
            key=label+'/'+str(out['outputIndex'])
            if not any(i['key']==key for i in self.report['fixture']['items']):
                item=self._asset(out['resultVersionId'],key,label+' · '+str(out['outputIndex']+1),'edited')
                with self.lock:self.report['fixture']['items'].append(item);self._persist()
            facts=self._query('node.result_detail',dict(nodeId=self._asset(out['resultVersionId'],key,label,'edited')['nodeId'],resultVersionId=out['resultVersionId']))
            self._require(facts['evidenceState']=='recorded','正式编辑来源依据不完整')
        return outputs

    def _edit(self,label,item,operation,fault=None):
        if fault:
            self._require(self.runtime.media_faults is not None,'未启用固定受控异常检查')
            self.runtime.media_faults.arm(self._identity(label),fault)
        context=self._query('media.edit_context',dict(nodeId=item['nodeId']))
        receipt=self._command(label,'media.edit',dict(nodeId=item['nodeId'],sourceResultVersionId=context['sourceResultVersionId'],selectionRevision=context['selectionRevision'],operation=operation),context['expectedVersions'])
        self._require(receipt['outcome']=='accepted','正式编辑未接受：'+str(receipt));return receipt['jobIds'][0]

    def _path(self,aid):return self.runtime.projects.store.directory(self.report['projectId'])/'assets'/aid

    def _prepare(self):
        root=self.root/self.report['requestId'];root.mkdir(exist_ok=True);self.inputs=root
        if not self.report['projectId']:
            result=self._command('project','project.create',dict(name='4B 正式媒体编辑 · '+self.report['requestId'][:8]),project_id=False)
            self._require(result['outcome']=='applied',str(result))
            with self.lock:
                self.report['projectId']=result['projectId'];self.report['fixture']=dict(projectId=result['projectId'],status='preparing',items=[]);self._persist()
        from PIL import Image,ImageDraw
        image=Image.new('RGBA',(128,96),(20,30,40,0));draw=ImageDraw.Draw(image)
        for rect,color in [((0,0,63,47),(255,0,0,128)),((64,0,127,47),(0,255,0,255)),((0,48,63,95),(0,0,255,255)),((64,48,127,95),(255,255,0,255))]:draw.rectangle(rect,fill=color)
        image.save(root/'pattern.png');exif=Image.Exif();exif[274]=6;image.convert('RGB').save(root/'oriented.jpg',exif=exif,quality=95)
        self._process([self.bundle/'bin/ffmpeg','-v','error','-y','-i',self.bundle/'fixtures/voice.wav','-t','3','-c:a','flac',root/'voice.flac'])
        for name,codec,rate,channels in [('pcm24.wav','pcm_s24le',44100,2),('float32.wav','pcm_f32le',48000,1)]:
            self._process([self.bundle/'bin/ffmpeg','-v','error','-y','-i',self.bundle/'fixtures/voice.wav','-t','3','-ar',rate,'-ac',channels,'-c:a',codec,root/name])
        paths=[(root/'pattern.png','image','png'),(root/'oriented.jpg','image','jpg'),(self.bundle/'codec-fixtures/alpha.webp','image','webp'),
               (self.bundle/'codec-fixtures/flash.mp4','video','mp4'),(self.bundle/'codec-fixtures/flash.webm','video','webm'),
               (self.bundle/'fixtures/voice.wav','audio','wav'),(root/'voice.flac','audio','flac'),(root/'pcm24.wav','audio','wav24'),(root/'float32.wav','audio','wavfloat'),
               (self.bundle/'codec-fixtures/tone.mp3','audio','mp3'),(self.bundle/'codec-fixtures/tone-vorbis.ogg','audio','vorbis'),(self.bundle/'codec-fixtures/tone-opus.ogg','audio','opus')]
        for path,kind,label in paths:self._import(path,kind,label)
        return dict(originalAssets=len(paths),projectId=self.report['projectId'])

    def _item(self,key):return next(i for i in self.report['fixture']['items'] if i['key']==key)

    def _previews(self):
        r=self.runtime;pid=self.report['projectId'];before=r.projects.read(pid)
        from PIL import Image
        for label in ['png','jpg','webp','mp4','webm']:
            aid=self._item(label)['assetId'];data,key=r.thumbnails.read(pid,aid);again,_=r.thumbnails.read(pid,aid)
            self._require(data==again,'缩略图缓存不一致')
            with Image.open(BytesIO(data)) as picture:self._require(max(picture.size)<=512,'缩略图超过大小限制')
        peaks={}
        for label in ['wav','flac','mp3','vorbis','opus']:
            aid=self._item(label)['assetId'];data=r.waveforms.read(pid,aid);self._require(data==r.waveforms.read(pid,aid),'波形缓存不一致')
            values=data['waveform']['peaks'];self._require(values and max(values)>0,'波形没有声音峰值');peaks[label]=len(values)
        aid=self._item('mp4')['assetId'];timing=r.video_frames.timing(pid,aid)
        selected=[timing['positions'][0],timing['positions'][len(timing['positions'])//2],timing['positions'][-1]]
        for tick in selected:
            frame,key=r.video_frames.preview(pid,aid,tick);self._require(frame==r.video_frames.preview(pid,aid,tick)[0],'帧预览缓存不一致')
        # Invalidate only disposable caches, never original project assets.
        token=self._item('mp3')['assetId'];r.waveforms.purge(pid,[next(a for a in before['assets'] if a['id']==token)])
        self._require(r.waveforms.read(pid,token)['waveform']['peaks'],'清除缓存后未重新生成')
        self._require(before==r.projects.read(pid),'预览请求改变了正式项目')
        return dict(thumbnails=5,waveformPoints=peaks,realFrameTicks=selected,cacheReused=True,cacheRebuilt=True,projectUnchanged=True)

    def _image_edit(self,label,rotation,flip):
        item=self._item(label);op=dict(key='image.transform',rotation=rotation,flipHorizontal=flip,flipVertical=label=='png',rectangle=dict(x=8,y=8,width=50,height=60))
        jid=self._edit('edit-'+label,item,op);observed=self._await(jid);outputs=self._result('edit-'+label,observed)
        from PIL import Image,ImageOps,ImageChops
        with Image.open(self._path(item['assetId'])) as original:
            expected=ImageOps.exif_transpose(original).convert('RGBA')
            if rotation:expected=expected.rotate(-rotation,expand=True)
            if flip:expected=ImageOps.mirror(expected)
            if label=='png':expected=ImageOps.flip(expected)
            expected=expected.crop((8,8,58,68))
        with Image.open(self._path(outputs[0]['asset']['assetId'])) as edited:
            actual=edited.convert('RGBA');self._require(actual.size==(50,60),'编辑图片尺寸错误')
            if label!='jpg':self._require(ImageChops.difference(expected,actual).getbbox(alpha_only=False) is None,'旋转／翻转／裁剪像素错误')
            else:
                difference=ImageChops.difference(expected.convert('RGB'),actual.convert('RGB'))
                from PIL import ImageStat
                self._require(max(ImageStat.Stat(difference).mean)<20,'JPEG 方向或裁剪区域错误')
        state=self.runtime.projects.read(self.report['projectId']);self._require(any(a['id']==item['assetId'] for a in state['assets']),'原图未保留')
        self._require(self._node(item['nodeId'])['binding']['role']=='material','编辑改变了素材节点角色')
        return dict(jobId=jid,outputs=outputs,width=50,height=60,sourcePreserved=True)

    def _trim(self,label):
        item=self._item(label);op=dict(key='media.trim',sourceIn=500000,sourceOut=2500000,ticksPerSecond=TICKS)
        jid=self._edit('trim-'+label,item,op);observed=self._await(jid);out=self._result('trim-'+label,observed)[0]
        content=self.runtime.assets.open_content(self.report['projectId'],out['asset']['assetId'])
        try:metadata=content.metadata
        finally:content.close()
        facts=self._process([self.bundle/'bin/ffprobe','-v','error','-show_streams','-of','json',self._path(out['asset']['assetId'])]);streams=json.loads(facts)['streams']
        if label in {'mp4','webm'}:
            from .media_alignment import inspect_clip_alignment
            snapshot=observed['inputSnapshot'];actual=snapshot['configuration']['operation']
            self._require(snapshot['resolvedInputs'][0]['asset']['assetId']==item['assetId'],'原任务来源与验收原件不一致')
            origin=self.frames.timing(self.report['projectId'],item['assetId'])['sourceOffsetTicks']/TICKS
            evidence=inspect_clip_alignment(self._process,self.bundle/'bin/ffmpeg',self.bundle/'bin/ffprobe',
                self._path(item['assetId']),self._path(out['asset']['assetId']),actual,source_origin=origin)
            evidence['requestedOperation']=op
            # Keep measured clocks, flashes and pulses even when the assertion fails.
            with self.lock:
                self.report.setdefault('alignmentEvidence',{})[label]=evidence;self._persist()
            if not evidence['passed']:raise ContractError('MEDIA_ALIGNMENT_MISMATCH','正式裁剪标记校验失败：'+'；'.join(evidence['problems']))
            audio=dict(decodedSeconds=evidence['decodedSeconds'],audioPeak=evidence['audioPeak'],pulseStartsSeconds=evidence['pulseStartsSeconds'],alignment=evidence)
        else:
            samples=self._pcm(self._path(out['asset']['assetId']));self._require(abs(len(samples)/48000-2)<.09 and max(map(abs,samples),default=0)>100,'正式音频裁剪时长或声音错误')
            audio=dict(decodedSeconds=len(samples)/48000,audioPeak=max(map(abs,samples),default=0))
        self._require(abs(float(duration(metadata))-2)<.1,'正式裁剪时长错误')
        expected={'mp4':{'h264','aac'},'webm':{'vp9','opus'},'wav':{'pcm_s16le'},'wav24':{'pcm_s24le'},'wavfloat':{'pcm_f32le'},'flac':{'flac'},'mp3':{'mp3'},'vorbis':{'vorbis'},'opus':{'opus'}}[label]
        self._require({s['codec_name'] for s in streams}==expected,'正式裁剪未保持原格式／编码')
        if item['kind']=='audio':
            source=self.runtime.assets.open_content(self.report['projectId'],item['assetId'])
            try:original=source.metadata
            finally:source.close()
            self._require(all(metadata[k]==original[k] for k in ['sampleRate','channels','mimeType']),'音频裁剪改变采样率、声道或容器')
            if label in {'wav','wav24','wavfloat','flac'}:
                def pcm(path):return self._process([self.bundle/'bin/ffmpeg','-v','error','-i',path,'-vn','-c:a','pcm_s32le','-f','s32le','-'])
                stride=4*original['channels'];first=round(original['sampleRate']*.5)*stride;size=round(original['sampleRate']*2)*stride
                self._require(pcm(self._path(out['asset']['assetId']))==pcm(self._path(item['assetId']))[first:first+size],'无损音频裁剪采样区间不精确')
        return dict(jobId=jid,outputs=[out],codecs=sorted(expected),**audio)

    def _pcm(self,path):
        return array.array('h',self._process([self.bundle/'bin/ffmpeg','-v','error','-i',path,'-vn','-f','s16le','-ar','48000','-ac','1','-']))

    def _frames(self):
        item=self._item('mp4');timing=self.frames.timing(self.report['projectId'],item['assetId']);positions=[timing['positions'][-1],timing['positions'][0],timing['positions'][-1]]
        # Restore source selection through the public command before extracting.
        self._select('select-source-for-frames',item,item['resultVersionId'])
        jid=self._edit('extract-frames',item,dict(key='video.extract_frames',positions=positions,ticksPerSecond=TICKS));observed=self._await(jid);out=self._result('extract-frames',observed)
        self._require(len(out)==3,'批量取帧数量错误')
        self._require(self._node(item['nodeId'])['currentResultVersionId']==item['resultVersionId'],'取帧改变了源视频版本')
        self._require(self._path(out[0]['asset']['assetId']).read_bytes()==self._path(out[2]['asset']['assetId']).read_bytes(),'重复位置取帧未保留顺序和像素')
        return dict(jobId=jid,positions=positions,outputs=out,sourceSelectionPreserved=True)

    def _video_variant(self,variant):
        ff=self.bundle/'bin/ffmpeg';root=self.root/self.report['requestId'];path=root/(variant+'.mp4')
        common=[ff,'-v','error','-y','-threads','1','-filter_threads','1']
        if variant=='vfr':
            base=root/'vfr-base.mp4'
            self._process([*common,'-f','lavfi','-i','testsrc2=s=96x64:r=10:d=2','-vf',r'select=not(mod(n\,3))','-fps_mode','vfr','-c:v','libx264','-threads','1',base])
            self._process([*common,'-display_rotation:v:0','90','-i',base,'-c','copy',path])
        elif variant=='sar':
            self._process([*common,'-f','lavfi','-i','testsrc2=s=96x64:r=10:d=2','-vf','setsar=2','-c:v','libx264','-threads','1',path])
        else:
            self._process([*common,'-f','lavfi','-i','testsrc2=s=96x64:r=10:d=3','-itsoffset','0.2','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=2.8','-c:v','libx264','-c:a','aac','-output_ts_offset','10','-threads','1',path])
        item=self._import(path,'video',variant);timing=self.frames.timing(self.report['projectId'],item['assetId'])
        if variant=='offset':
            self._require(9900000<=timing['sourceOffsetTicks']<=10000000,'非零时钟未归一为源相对时间')
            jid=self._edit('edit-'+variant,item,dict(key='media.trim',sourceIn=0,sourceOut=2000000,ticksPerSecond=TICKS));observed=self._await(jid);out=self._result('edit-'+variant,observed)[0]
            facts=json.loads(self._process([self.bundle/'bin/ffprobe','-v','error','-show_streams','-of','json',self._path(out['asset']['assetId'])]))['streams']
            video=next(s for s in facts if s['codec_type']=='video');audio=next(s for s in facts if s['codec_type']=='audio')
            self._require(float(video['start_time'])<.05 and .15<float(audio['start_time'])-float(video['start_time'])<.25,'裁剪改变了原始音画偏移')
            detail=dict(sourceOffsetTicks=timing['sourceOffsetTicks'],audioOffsetSeconds=float(audio['start_time'])-float(video['start_time']))
        else:
            from PIL import Image
            tick=1899999 if variant=='vfr' else 0
            if variant=='vfr':self._require(timing['positions']==[0,300000,600000,900000,1200000,1500000,1800000],'变帧率实际帧时间不匹配')
            jid=self._edit('edit-'+variant,item,dict(key='video.extract_frames',positions=[tick],ticksPerSecond=TICKS));observed=self._await(jid);out=self._result('edit-'+variant,observed)[0]
            expected=(64,96) if variant=='vfr' else (192,64)
            with Image.open(self._path(out['asset']['assetId'])) as image:self._require(image.size==expected,'方向／像素比例未转换为实际显示像素')
            normalized=observed['inputSnapshot']['configuration']['operation']['positions'][0]
            preview,_=self.frames.preview(self.report['projectId'],item['assetId'],normalized)
            with Image.open(BytesIO(preview)) as image:self._require(abs(image.width/image.height-expected[0]/expected[1])<.03,'帧预览比例错误')
            detail=dict(displayWidth=expected[0],displayHeight=expected[1],requestedTick=tick,normalizedTick=normalized)
        return dict(jobId=jid,outputs=[out],**detail)

    def _select(self,label,item,rid):
        node=self._node(item['nodeId'])
        return self._command(label,'node.select_result',dict(nodeId=node['id'],resultVersionId=rid),[dict(objectType='node',id=node['id'],revision=node['revision'])])

    def _rejections(self):
        item=self._item('png');context=self._query('media.edit_context',dict(nodeId=item['nodeId']));state=self.runtime.projects.read(self.report['projectId']);node=context['node'];aid=context['asset']['id'];metadata=context['asset']['metadata']
        op=dict(key='image.transform',rotation=0,flipHorizontal=False,flipVertical=False,rectangle=dict(x=0,y=0,width=metadata['width'],height=metadata['height']))
        no_change=self._command('no-change','media.edit',dict(nodeId=node['id'],sourceResultVersionId=context['sourceResultVersionId'],selectionRevision=context['selectionRevision'],operation=op),context['expectedVersions'])
        self._require(no_change['outcome']=='applied' and not no_change['jobIds'],'无变化编辑产生了任务')
        self._require(state==self.runtime.projects.read(self.report['projectId']),'无变化编辑改变正式内容')
        for label,source,operation in [('out-of-bounds',context['sourceResultVersionId'],dict(op,rectangle=dict(x=0,y=0,width=9999,height=9999))),('stale-source',item['resultVersionId'],dict(op,rotation=180))]:
            value=self._command(label,'media.edit',dict(nodeId=node['id'],sourceResultVersionId=source,selectionRevision=context['selectionRevision'],operation=operation),context['expectedVersions'])
            self._require(value['outcome']=='rejected','无效编辑未拒绝：'+label)
        try:
            upload=self.runtime.assets.start_file_upload(self.report['projectId'],'invalid.png');upload.write(b'not a picture');upload.finish()
        except ContractError:pass
        else:raise RuntimeError('损坏媒体被当作有效图片导入')
        finally:upload.abort()
        self._require(state==self.runtime.projects.read(self.report['projectId']),'拒绝操作产生正式成果')
        return dict(noChangeNoJob=True,outOfBoundsRejected=True,staleSourceRejected=True,invalidMediaRejected=True)

    def _lock(self,label,item,locked):
        node=self._node(item['nodeId']);return self._command(label,'node.set_lock',dict(nodeId=node['id'],locked=locked),[dict(objectType='node',id=node['id'],revision=node['revision'])])

    def _wait_fault(self,fault,timeout):
        deadline=time.monotonic()+timeout
        while not fault.entered.wait(.05):
            self._check_stop()
            if time.monotonic()>deadline:raise RuntimeError('受控阶段未在期限内到达')
        self._check_stop()

    def _fault(self,mode):
        original=self._item('mp4' if mode in {'cancel_child','partial_output'} else 'webp')
        # Every controlled case has its own formal source node and asset version.
        source=self._import(self.bundle/'codec-fixtures'/('flash.mp4' if original['kind']=='video' else 'alpha.webp'),original['kind'],'fault-source-'+mode)
        operation=dict(key='video.extract_frames',positions=[0,500000,1000000],ticksPerSecond=TICKS) if mode=='partial_output' else dict(key='media.trim',sourceIn=500000,sourceOut=2500000,ticksPerSecond=TICKS) if mode=='cancel_child' else dict(key='image.transform',rotation=90,flipHorizontal=False,flipVertical=False,rectangle=dict(x=0,y=0,width=60,height=80))
        label='fault-'+mode;jid=self._edit(label,source,operation,mode);fault=self.runtime.media_faults.states[self._identity(label)]
        if mode=='queued':
            self._require(self._query('job.get',dict(jobId=jid))['task']['job']['status']=='queued','排队取消检查没有保留排队状态')
            self._control(jid,'cancel');observation=self._await(jid,'cancelled')
        elif mode=='cancel_child':
            self._wait_fault(fault,15);self._control(jid,'cancel');observation=self._await(jid,'cancelled')
            deadline=time.monotonic()+5
            while self.runtime.jobs.active_count and time.monotonic()<deadline:time.sleep(.05)
            self._require(fault.children and all(c.poll() is not None for c in fault.children),'取消后编辑子进程未回收')
        elif mode=='hold_result':
            current=self._query('job.get',dict(jobId=jid))
            if current['task']['job']['status']!='succeeded':
                self._wait_fault(fault,20);self._lock('lock-before-adoption',source,True);fault.release.set()
            observation=self._await(jid);self._result(label,observation)
            self._require(observation['adoptions'] and observation['adoptions'][0]['outcome']=='retained','节点锁定后成果未保留为未采用版本')
            self._require(self._node(source['nodeId'])['currentResultVersionId']==source['resultVersionId'],'锁定节点被新成果覆盖')
            self._lock('unlock-after-adoption',source,False)
        elif mode=='partial_output':
            current=self._query('job.get',dict(jobId=jid))
            if current['task']['job']['status']!='succeeded':
                observation=self._await(jid,allow_interrupted=True)
                self._require(observation['task']['job']['status']=='interrupted' and not observation['task']['job']['outputs'],'部分取帧提前登记为正式成果')
                before=fault.encode_calls;self._control(jid,'resume');observation=self._await(jid)
                self._require(fault.encode_calls==before,'原任务恢复没有复用已完成的本地文件')
            else:observation=current
            self._require(len(observation['task']['job']['outputs'])==3,'恢复后的取帧批次不完整');self._result(label,observation)
        else:observation=self._await(jid,'failed')
        if mode in {'queued','cancel_child','failed_encode'}:
            self._require(not observation['task']['job']['outputs'],'失败／取消产生成功输出')
            self._require(self._node(source['nodeId'])['currentResultVersionId']==source['resultVersionId'],'失败／取消覆盖原版本')
        return dict(jobId=jid,status=observation['task']['job']['status'],mode=mode,controlled=True,encodeCalls=fault.encode_calls,childReaped=all(c.poll() is not None for c in fault.children))

    def _verify_records(self):
        state=self.runtime.projects.read(self.report['projectId']);counts={k:len(state[k]) for k in ['nodes','assets','jobs','resultVersions','adoptionRecords']}
        for item in self.report['fixture']['items']:
            content=self.runtime.assets.open_content(self.report['projectId'],item['assetId']);content.close()
        for entry in list(self.report['operations'].values()):
            if entry['receipt'] is not None:
                self._require(self.runtime.commands.submit(entry['envelope'],origin='system')==entry['receipt'],'原操作回执重放不一致')
        after=self.runtime.projects.read(self.report['projectId']);self._require(all(len(after[k])==n for k,n in counts.items()),'原请求重读生成了重复内容')
        self._require(all(j['kind']=='media_edit' for j in state['jobs']),'检查产生非媒体任务')
        return dict(counts=counts,formalMediaEditJobs=len(state['jobs']),originalReceiptsReused=True,allArtifactsReadable=True,modelRequests=0)

    def _run(self):
        self._case('bundle-integrity',lambda:verified_files(self.bundle,json.loads((self.bundle/'manifest.json').read_text())) or 'all files matched')
        def capabilities():
            text=self._process([self.bundle/'bin/ffmpeg','-hide_banner','-filters']).decode();required=['scale','crop','transpose','hflip','vflip','asetnsamples','astats','ametadata','trim','atrim','setpts','asetpts']
            self._require(all(n in text.split() for n in required),'缺少 4B 预览／编辑滤镜');return dict(required=required,executionCheckedBelow=True)
        self._case('preview-edit-filters',capabilities)
        self._case('formal-source-imports',self._prepare)
        self.inputs=self.root/self.report['requestId']
        self._case('thumbnails-waveforms-real-frames',self._previews)
        for label,rotation,flip in [('png',90,True),('jpg',0,True),('webp',270,False)]:self._case('image-'+label,lambda l=label,r=rotation,f=flip:self._image_edit(l,r,f))
        for label in ['wav','wav24','wavfloat','flac','mp3','vorbis','opus','mp4','webm']:self._case('trim-'+label,lambda l=label:self._trim(l))
        self._case('ordered-frame-batch',self._frames)
        for variant in ['vfr','sar','offset']:self._case('video-'+variant,lambda v=variant:self._video_variant(v))
        self._case('no-change-and-rejections',self._rejections)
        for mode in ['queued','cancel_child','failed_encode','hold_result','partial_output']:self._case(mode,lambda m=mode:self._fault(m))
        facts=self._case('formal-receipts-and-artifacts',self._verify_records)
        with self.lock:
            self.report['fixture']['status']='ready';self.report.update(status='finished',passed=True,finishedAt=time.time(),formalMediaEditJobs=facts['formalMediaEditJobs']);self._persist()
