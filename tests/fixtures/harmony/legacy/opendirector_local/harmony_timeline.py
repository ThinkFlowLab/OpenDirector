"""4C retained formal timeline composition; no live models or substitute render jobs."""
from copy import deepcopy
from hashlib import sha256
import array
import json
import math
import time
import wave
from opendirector_backend.modules.timeline.rules import TICKS, FRAME
from .harmony_media import verified_files
from .harmony_media_edits import MediaEditValidation


class TimelineValidation(MediaEditValidation):
    def __init__(self,runtime,bundle):
        super().__init__(runtime,bundle,stage='4C',directory='media-4c')

    def read(self):
        value=super().read();report=value['report']
        value['scope']='formal-timeline-render-jobs'
        value['timeline']=None;value['plan']=None
        if report and report.get('timelineNodeId'):
            pid=report['projectId'];nid=report['timelineNodeId']
            query=lambda name:self.runtime.queries.execute(dict(contractVersion=1,projectId=pid,query=name,payload=dict(nodeId=nid)))
            value['timeline']=query('timeline.get');value['plan']=query('timeline.plan')['plan']
        return value

    def _prepare(self):
        root=self.root/self.report['requestId'];root.mkdir(exist_ok=True);self.inputs=root
        if not self.report['projectId']:
            receipt=self._command('project','project.create',dict(name='4C 正式时间线 · '+self.report['requestId'][:8]),project_id=False)
            self._require(receipt['outcome']=='applied',str(receipt))
            with self.lock:
                self.report.update(projectId=receipt['projectId'],fixture=dict(projectId=receipt['projectId'],status='preparing',items=[]));self._persist()
        from PIL import Image
        for name,size,color in [('wide.png',(1280,720),(25,100,45,255)),('portrait.png',(450,900),(220,20,20,128)),('small.png',(320,180),(10,40,90,255))]:
            if not (root/name).exists():Image.new('RGBA',size,color).save(root/name)
        for name,seconds,frequency,amplitude in [('bgm.wav',12,220,6000),('voice.wav',6,880,12000)]:
            path=root/name
            if not path.exists():
                samples=array.array('h',(round(amplitude*math.sin(2*math.pi*frequency*n/48000)) for n in range(seconds*48000)))
                if __import__('sys').byteorder!='little':samples.byteswap()
                with wave.open(str(path),'wb') as handle:handle.setnchannels(1);handle.setsampwidth(2);handle.setframerate(48000);handle.writeframes(samples.tobytes())
        for name,text in [('title.txt','鸿蒙时间线，向星海出发。\n画面、声音与字幕同行。'),('ending.txt','片尾字幕，保留所有创作记录。')]:
            if not (root/name).exists():(root/name).write_text(text,encoding='utf-8')
        inputs=[(root/'wide.png','image','wide'),(self.bundle/'codec-fixtures/flash.mp4','video','mp4'),(self.bundle/'codec-fixtures/flash.webm','video','webm'),(root/'portrait.png','image','portrait'),(root/'bgm.wav','audio','bgm'),(root/'voice.wav','audio','voice'),(root/'title.txt','text','title'),(root/'ending.txt','text','ending'),(root/'small.png','image','small')]
        inventory=[]
        for path,kind,label in inputs:
            self._check_stop()
            if kind=='text':self._text(path,label)
            else:self._import(path,kind,label)
            inventory.append(dict(key=label,name=path.name,sha256=sha256(path.read_bytes()).hexdigest(),size=path.stat().st_size,source='application-generated fixed fixture' if path.parent==root else 'bundled accepted codec fixture'))
        with self.lock:self.report['inputInventory']=inventory;self._persist()
        return dict(originalAssets=len(inputs),inventory=inventory,modelRequests=0)

    def _text(self,path,label):
        if any(i['key']==label for i in self.report['fixture']['items']):return
        made=self._command('create/'+label,'node.create',dict(kind='text',title=path.name,position=dict(x=0,y=0)))
        self._require(made['outcome']=='applied',str(made));node=self._node(made['location']['nodeId'])
        payload=dict(nodeId=node['id'],text=path.read_text(),format='plain',importToken=None,baseResultVersionId=node['currentResultVersionId'],baseSelectionRevision=node['selectionRevision'])
        saved=self._command('save/'+label,'node.save_text',payload,[dict(objectType='node',id=node['id'],revision=node['revision'])])
        self._require(saved['outcome']=='applied',str(saved));item=self._asset(saved['location']['resultVersionId'],label,path.name,'original')
        with self.lock:self.report['fixture']['items'].append(item);self._persist()

    def _timeline(self,label):
        receipt=self._command('timeline/'+label,'timeline.create',dict(position=dict(x=0,y=500)))
        self._require(receipt['outcome']=='applied',str(receipt));return receipt['location']['nodeId']

    def _get(self,nid):return self._query('timeline.get',dict(nodeId=nid))
    def _plan(self,nid):return self._query('timeline.plan',dict(nodeId=nid))['plan']

    def _change(self,label,nid,operation,extra=()):
        before=self._get(nid)
        receipt=self._command(label,'timeline.edit',dict(nodeId=nid,operation=operation),[*before['expectedVersions'],*extra])
        self._require(receipt['outcome']=='applied',str(receipt));return self._get(nid)

    def _add(self,label,nid,key,**options):
        item=self._item(key);node=self._node(item['nodeId'])
        after=self._change(label,nid,dict(key='add',sourceNodeId=node['id'],**options),[dict(objectType='node',id=node['id'],revision=node['revision'])])
        rows=[*after['document']['data']['visualTrack']['clips'],*after['subtitle']['data']['cues'],*[c for t in after['document']['data']['audioTracks'] for c in t['clips']]]
        return next(c for c in rows if c.get('source',{}).get('nodeId')==node['id'])

    def _compose(self):
        nid=self._timeline('main')
        with self.lock:self.report['timelineNodeId']=nid;self._persist()
        self._add('main/wide',nid,'wide')
        for key in ['mp4','webm']:
            clip=self._add('main/'+key,nid,key)
            self._change('main/'+key+'/trim',nid,dict(key='trim',clipId=clip['id'],sourceIn=TICKS//2,sourceOut=7*TICKS//2))
            self._change('main/'+key+'/volume',nid,dict(key='volume',clipId=clip['id'],volume=.25,muted=key=='webm'))
        self._add('main/portrait',nid,'portrait')
        bgm=self._add('main/bgm',nid,'bgm')
        self._change('main/bgm/volume',nid,dict(key='volume',clipId=bgm['id'],volume=.3,muted=False))
        self._change('main/voice/track',nid,dict(key='track.add'))
        track=self._get(nid)['document']['data']['audioTracks'][1]['id']
        voice=self._add('main/voice',nid,'voice',trackId=track,start=2*TICKS)
        self._change('main/voice/volume',nid,dict(key='volume',clipId=voice['id'],volume=.6,muted=False))
        for key,start,end in [('title',1,4),('ending',10,12)]:
            cue=self._add('main/'+key,nid,key)
            self._change('main/'+key+'/time',nid,dict(key='subtitle.time',clipId=cue['id'],start=start*TICKS,end=end*TICKS))
        plan=self._plan(nid)
        self._require(not plan['issues'] and plan['duration']==12*TICKS,'小样编排长度或来源错误')
        self._require(plan['output']['width']==1280 and plan['output']['height']==720,'未沿用首素材画幅规则')
        self._require(len(plan['visual'])==4 and len(plan['audio'])==4 and len(plan['subtitles'])==2,'画面／声音／字幕编排缺项')
        with self.lock:self.report['frozenPlan']=deepcopy(plan);self._persist()
        return dict(nodeId=nid,fingerprint=plan['fingerprint'],durationSeconds=12,output=plan['output'],visualClips=4,audioInputs=4,subtitles=2)

    def _render(self,label,nid,fault=None):
        if fault:
            self._require(self.runtime.media_faults is not None,'未启用固定受控渲染异常')
            self.runtime.media_faults.arm(self._identity(label),fault)
        before=self._get(nid);receipt=self._command(label,'timeline.render',dict(delivery='video_node',nodeId=nid),before['expectedVersions'])
        self._require(receipt['outcome']=='accepted',str(receipt))
        with self.lock:self.report['formalRenderJobs']=len(self.report['jobIds']);self._persist()
        return receipt['jobIds'][0]

    def _primary(self):
        nid=self.report['timelineNodeId'];jid=self._render('render/main',nid);observed=self._await(jid,timeout=900)
        outputs=self._result('render/main',observed)
        self._require(observed['adoptions'][0]['outcome']=='adopted','主成片未按原编排采用')
        job=next(j for j in self.runtime.projects.read(self.report['projectId'])['jobs'] if j['id']==jid)
        state=self.runtime.projects.read(self.report['projectId']);snapshot=next(s for s in state['inputSnapshots'] if s['id']==job['inputSnapshotId'])
        self._require(snapshot['configuration']['type']=='timeline_render' and snapshot['resolvedInputs'],'缺少冻结编排和来源快照')
        with self.lock:self.report.update(primaryOutput=outputs[0],primaryJobId=jid);self._persist()
        return dict(jobId=jid,outputs=outputs,inputSnapshotId=snapshot['id'],adoption=observed['adoptions'][0]['outcome'])

    def _output_path(self):return self._path(self.report['primaryOutput']['asset']['assetId'])

    def _stream_check(self):
        path=self._output_path();raw=json.loads(self._process([self.bundle/'bin/ffprobe','-v','error','-count_frames','-show_streams','-of','json',path]))
        video=next(s for s in raw['streams'] if s['codec_type']=='video');audio=next(s for s in raw['streams'] if s['codec_type']=='audio')
        self._require(video['codec_name']=='h264' and audio['codec_name']=='aac','成片编码错误')
        self._require((video['width'],video['height'],video['r_frame_rate'],int(video['nb_read_frames']))==(1280,720,'30/1',360),'成片画幅／帧率／帧数错误')
        self._require(abs(float(video['duration'])-12)<1e-6 and audio['sample_rate']=='48000' and audio['channels']==2,'时长／音频规格不符')
        return dict(video={k:video[k] for k in ['codec_name','width','height','r_frame_rate','nb_read_frames','duration']},audio={k:audio[k] for k in ['codec_name','sample_rate','channels','duration']})

    def _frame(self,path,second,size=(320,180)):
        from PIL import Image
        raw=self._process([self.bundle/'bin/ffmpeg','-v','error','-threads','1','-ss',str(second),'-i',path,'-frames:v','1','-vf',f'scale={size[0]}:{size[1]}','-pix_fmt','rgb24','-f','rawvideo','-'])
        self._require(len(raw)==size[0]*size[1]*3,'无法读取成片实际帧');return Image.frombytes('RGB',size,raw)

    def _pictures(self):
        from PIL import ImageStat
        path=self._output_path();evidence=[]
        # Compare actual rendered video with its frozen source at stable points,
        # away from subtitle and flash-marker regions. No single fixed flash sample.
        for index,second in [(1,4.2),(2,7.2)]:
            row=self.report['frozenPlan']['visual'][index];source_time=(row['sourceIn']/TICKS)+(second-row['start']/TICKS)
            source=self._frame(self._path(row['assetId']),source_time);actual=self._frame(path,second)
            a=ImageStat.Stat(actual.crop((30,35,290,130))).mean;b=ImageStat.Stat(source.crop((30,35,290,130))).mean
            error=max(abs(x-y) for x,y in zip(a,b));self._require(error<30,'视频片段顺序或裁剪位置错误')
            evidence.append(dict(timelineSeconds=second,sourceSeconds=source_time,meanColorError=round(error,3)))
        green=self._frame(path,.5).getpixel((160,80));self._require(green[1]>green[0]*2 and green[1]>green[2]*1.5,'起始图片错误')
        portrait=self._frame(path,9.5);center=portrait.getpixel((160,80));side=portrait.getpixel((10,80))
        self._require(85<center[0]<135 and center[1]<25 and max(side)<12,'透明图片混黑或竖图留边错误')
        return dict(videoComparisons=evidence,firstPixel=green,portraitCenter=center,letterboxPixel=side)

    def _sounds(self):
        path=self._output_path();raw=self._process([self.bundle/'bin/ffmpeg','-v','error','-threads','1','-i',path,'-vn','-ac','1','-ar','48000','-f','f32le','-'])
        pcm=array.array('f',raw)
        if __import__('sys').byteorder!='little':pcm.byteswap()
        def amplitude(start,frequency,length=.1):
            chunk=pcm[round(start*48000):round((start+length)*48000)]
            self._require(len(chunk)==round(length*48000),'音频样本长度不足')
            re=sum(v*math.cos(2*math.pi*frequency*i/48000) for i,v in enumerate(chunk));im=sum(v*math.sin(2*math.pi*frequency*i/48000) for i,v in enumerate(chunk))
            return round(2*math.hypot(re,im)/len(chunk),6)
        bgm=amplitude(.5,220);voice_before=amplitude(1.5,880);voice=amplitude(2.5,880);voice_after=amplitude(8.5,880)
        native=amplitude(3.52,660,.08);muted=amplitude(6.52,660,.08)
        self._require(abs(bgm-6000/32768*.3)<.015,'BGM 增益不符')
        self._require(abs(voice-12000/32768*.6)<.035 and voice_before<.015 and voice_after<.015,'旁白轨进入／结束位置或音量不符')
        self._require(native>.02 and muted<.015,'视频原声增益或静音不符')
        active=[i for i in range(len(pcm)//960) if amplitude(i*.02,880,.02)>.08]
        self._require(bool(active),'未检测到旁白音轨')
        onset,end=active[0]*.02,(active[-1]+1)*.02
        self._require(abs(onset-2)<=.055 and abs(end-8)<=.055,'旁白实际进入／结束边界超出 55 毫秒容差')
        return dict(decodedSeconds=len(pcm)/48000,bgmAmplitude=bgm,voiceAmplitude=voice,voiceBefore=voice_before,voiceAfter=voice_after,mp4NativeAmplitude=native,webmMutedAmplitude=muted,expectedVoiceStartSeconds=2,expectedVoiceEndSeconds=8,actualVoiceStartSeconds=round(onset,6),actualVoiceEndSeconds=round(end,6),analysisWindowSeconds=.02,boundaryToleranceSeconds=.055,scope='fixed fixture frequency/amplitude and actual boundary checks, not speech generation')

    def _subtitles(self):
        path=self._output_path();samples=[]
        for second in [.5,1.5,2.9,3.1,4.1,9.5,10.5,11.9]:
            image=self._frame(path,second,(1280,720));raw=image.crop((120,580,1160,704)).tobytes()
            white=sum(min(pixel)>210 and max(pixel)-min(pixel)<20 for pixel in zip(raw[0::3],raw[1::3],raw[2::3]))
            samples.append(dict(seconds=second,whitePixels=white))
        by={s['seconds']:s['whitePixels'] for s in samples}
        with self.lock:self.report['subtitleEvidence']=samples;self._persist()
        self._require(by[.5]<10 and by[9.5]<10 and by[1.5]>70 and by[2.9]>70 and by[3.1]>70 and by[10.5]>40 and by[11.9]>40,'中文字幕烧录、跨镜头或显示区间错误')
        return dict(samples=samples,fontFingerprint=self.report['frozenPlan']['subtitles'][0]['fontFingerprint'],layout=self.report['frozenPlan']['subtitles'],manualGlyphAppearancePending=True)

    def _tiny(self,label,tail=False):
        nid=self._timeline(label);clip=self._add(label+'/small',nid,'small')
        self._change(label+'/duration',nid,dict(key='duration',clipId=clip['id'],duration=FRAME*15))
        if tail:
            cue=self._add(label+'/caption',nid,'ending')
            self._change(label+'/caption/time',nid,dict(key='subtitle.time',clipId=cue['id'],start=FRAME*15,end=TICKS))
        return nid

    def _tail(self):
        nid=self._tiny('tail',True);jid=self._render('render/tail',nid);observation=self._await(jid);outputs=self._result('render/tail',observation)
        path=self._path(outputs[0]['asset']['assetId']);image=self._frame(path,.75)
        self._require(max(image.getpixel((0,0)))<12 and max(image.getextrema()[0])>150,'字幕延长时未生成黑色尾段／字幕')
        raw=self._process([self.bundle/'bin/ffmpeg','-v','error','-i',path,'-vn','-ac','1','-f','s16le','-'])
        pcm=array.array('h',raw);peak=max(map(abs,pcm),default=0)
        self._require(peak==0,'无声编排产生非静音音频')
        return dict(jobId=jid,durationSeconds=1,visualEndSeconds=.5,blackTail=True,audioPeak=peak,silentAudio=True)

    def _reject(self):
        nid=self._timeline('empty');before=self._get(nid)
        receipt=self._command('reject/empty','timeline.render',dict(delivery='video_node',nodeId=nid),before['expectedVersions'])
        self._require(receipt['outcome']=='rejected' and receipt['error']['code']=='TIMELINE_EMPTY' and not receipt['jobIds'],'空编排未明确拒绝')
        main=self._get(self.report['timelineNodeId'])
        label='reject/stale'
        versions=deepcopy(main['expectedVersions']);versions[0]['revision']=max(1,versions[0]['revision']-1)
        receipt=self._command(label,'timeline.render',dict(delivery='video_node',nodeId=main['nodeId']),versions)
        self._require(receipt['outcome']=='rejected' and not receipt['jobIds'],'过期编排未拒绝')
        return dict(emptyRejected=True,staleVersionsRejected=True,noJobsCreated=True)

    def _fault_render(self,mode):
        nid=self._tiny(mode);label='render/'+mode;jid=self._render(label,nid,mode);fault=self.runtime.media_faults.states[self._identity(label)]
        current=self._query('job.get',dict(jobId=jid));status=current['task']['job']['status']
        if mode=='queued':
            if status!='cancelled':self._control(jid,'cancel')
            observation=self._await(jid,'cancelled')
        elif mode=='cancel_child':
            if status!='cancelled':self._wait_fault(fault,30);self._control(jid,'cancel')
            observation=self._await(jid,'cancelled')
            deadline=time.monotonic()+5
            while self.runtime.jobs.active_count and time.monotonic()<deadline:time.sleep(.05)
            self._require(fault.children and all(c.poll() is not None for c in fault.children),'取消渲染子进程未回收')
        elif mode=='failed_encode':observation=self._await(jid,'failed')
        elif mode=='hold_result':
            if status!='succeeded':
                self._wait_fault(fault,60)
                clip=self._get(nid)['document']['data']['visualTrack']['clips'][0]
                self._change('hold/change-duration',nid,dict(key='duration',clipId=clip['id'],duration=TICKS))
                fault.release.set()
            observation=self._await(jid);self._result(label,observation)
            self._require(observation['adoptions'][0]['outcome']=='retained' and 'CONFIGURATION_CHANGED' in observation['adoptions'][0]['reasons'],'后续编排被旧成片覆盖')
            self._require(self._get(nid)['duration']==TICKS and self._node(nid)['currentResultVersionId'] is None,'新编排或采用状态错误')
        else:
            if status!='succeeded':
                observation=self._await(jid,allow_interrupted=True)
                self._require(observation['task']['job']['status']=='interrupted' and not observation['task']['job']['outputs'],'未完成交接被提前登记')
                # A retained interrupted render may be opened by a new host;
                # the explicit continuation must not inject the same fault twice.
                fault.fired=True
                directory=self.runtime.projects.store.directory(self.report['projectId'])/'staging/local-media'/jid
                self._require((directory/'render.mp4').is_file() and (directory/'render.sha256').is_file(),'没有已完成的原渲染文件')
                before=fault.encode_calls;self._control(jid,'resume');observation=self._await(jid)
                self._require(fault.encode_calls==before,'恢复没有复用已完成的渲染文件')
            else:observation=current
            self._result(label,observation)
        if mode in {'queued','cancel_child','failed_encode'}:
            self._require(not observation['task']['job']['outputs'] and self._node(nid)['currentResultVersionId'] is None,'失败／取消产生正式成片')
        return dict(jobId=jid,status=observation['task']['job']['status'],controlled=True,encodeCalls=fault.encode_calls,childReaped=all(c.poll() is not None for c in fault.children))

    def _records(self):
        state=self.runtime.projects.read(self.report['projectId']);counts={k:len(state[k]) for k in ['nodes','assets','jobs','resultVersions','documentVersions','adoptionRecords']}
        for item in self.report['fixture']['items']:
            content=self.runtime.assets.open_content(self.report['projectId'],item['assetId']);content.close()
        for entry in list(self.report['operations'].values()):
            self._require(entry['receipt']==self.runtime.commands.submit(entry['envelope'],origin='system'),'原操作回执重读不一致')
        self._require(state==self.runtime.projects.read(self.report['projectId']),'原回执重读改变项目')
        self._require(all(j['kind']=='timeline_render' for j in state['jobs']),'产生非时间线任务')
        # Reopen the formal store and ensure the same documents/results survive.
        self.runtime.projects.close(self.report['projectId'])
        self._require(state==self.runtime.projects.read(self.report['projectId']),'项目重开丢失正式内容')
        return dict(counts=counts,formalRenderJobs=len(state['jobs']),allArtifactsReadable=True,originalReceiptsReused=True,projectReopened=True,liveModelRequests=0)

    def _run(self):
        self._case('bundle-integrity',lambda:verified_files(self.bundle,json.loads((self.bundle/'manifest.json').read_text())) or 'all files matched')
        self._case('formal-source-imports',self._prepare)
        self._case('formal-timeline-plan',self._compose)
        self._case('formal-render',self._primary)
        self._case('output-streams-frames',self._stream_check)
        self._case('visual-order-fit-alpha',self._pictures)
        self._case('audio-mix-gain-mute',self._sounds)
        self._case('chinese-subtitle-boundaries',self._subtitles)
        self._case('black-tail',self._tail)
        self._case('render-rejections',self._reject)
        for mode in ['queued','cancel_child','failed_encode','hold_result','render_handoff']:self._case(mode,lambda m=mode:self._fault_render(m))
        facts=self._case('formal-records-reopen',self._records)
        with self.lock:
            self.report['fixture']['status']='ready';self.report.update(status='finished',passed=True,finishedAt=time.time(),formalRenderJobs=facts['formalRenderJobs']);self._persist()
