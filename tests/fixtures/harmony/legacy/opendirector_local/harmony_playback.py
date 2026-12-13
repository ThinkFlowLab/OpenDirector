"""Bounded, durable 4D observations pinned to an existing successful 4C project."""
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from threading import RLock
import time
from opendirector_contracts import ContractError
from .harmony_playback_work import PlaybackWorkProbe


class PlaybackValidation:
    def __init__(self,runtime,bundle):
        self.runtime=runtime;self.root=runtime.paths.application_paths().data/'media-4d';self.root.mkdir(parents=True,exist_ok=True)
        self.path=self.root/'report.json';self.lock=RLock();self.host=None
        self.report=json.loads(self.path.read_text()) if self.path.exists() else None
        self.history_path=self.root/'hosts.json';self.hosts=json.loads(self.history_path.read_text()) if self.history_path.exists() else []
        self.probe=PlaybackWorkProbe(runtime,bundle)

    def _save(self,path,value):
        temp=path.with_suffix('.tmp')
        with temp.open('w') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.flush();os.fsync(f.fileno())
        temp.replace(path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)

    def _persist(self):
        self._save(self.path,self.report)

    def lifecycle(self,event,controller):
        self.host=controller
        with self.lock:
            if any(h['instanceId']==controller.instance_id and h['event']==event for h in self.hosts):return
            children=self.runtime.processes.observation()
            value=dict(instanceId=controller.instance_id,event=event,observedAt=time.time(),state=controller.state,
                       ownedProcesses=children,activeJobs=self.runtime.jobs.active_count)
            if self.probe.report:
                value['workProbe']=dict(requestId=self.probe.report['requestId'],jobId=self.probe.report.get('jobId'),ownedChildPids=self.probe.report.get('ownedChildPids',[]),status=self.probe.report['status'],mode=self.probe.report.get('mode'))
            self.hosts.append(value);self.hosts=self.hosts[-24:];self._save(self.history_path,self.hosts)

    def _native_exit(self):
        path=Path(self.runtime.paths.files)/'opendirector-host-exit.json'
        if not path.exists():return None
        try:
            if path.stat().st_size>65536:raise ValueError('oversized exit record')
            value=json.loads(path.read_text());identity=json.loads(value.get('statusJson') or '{}')
            return {k:value.get(k) for k in ['observedAtMs','state','code','running','exitCode','signal','nativeError']}|dict(instanceId=identity.get('instanceId'))
        except (OSError,ValueError,TypeError):return dict(error='INVALID_NATIVE_EXIT_RECORD')

    def attach(self,request_id):
        self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',request_id)
        with self.lock:
            if self.report:
                if self.report['requestId']==request_id:return self.read()
                raise ContractError('REQUEST_ID_REUSED','当前已有 4D 记录，请继续当前记录。')
            source=self.runtime.timeline_validation.read();report=source['report']
            if not report or not report['passed'] or report['status']!='finished':raise ContractError('CAPABILITY_UNAVAILABLE','请先完成 4C，4D 不自动重新合成小样。')
            pid=report['projectId'];state=self.runtime.projects.read(pid);output=report['primaryOutput'];asset=next(a for a in state['assets'] if a['id']==output['asset']['assetId'])
            content=self.runtime.assets.open_content(pid,asset['id'])
            try:actual='sha256:'+sha256(content.handle.read()).hexdigest()
            finally:content.close()
            if actual!=asset['fingerprint']:raise ContractError('ASSET_FILE_CORRUPT','原成片摘要不一致。')
            wanted={i['assetId'] for i in report['fixture']['items'] if i['role']=='original' and i['kind'] in {'image','audio','video'}}
            self.report=dict(stage='4D',requestId=request_id,instanceId=self.host.instance_id if self.host else None,createdAt=time.time(),projectId=pid,sourceRequestId=report['requestId'],timelineNodeId=report['timelineNodeId'],sourceCursor=state['changeCursor'],primaryOutput=output,plan=source['plan'],assets=[a for a in state['assets'] if a['id'] in wanted or a['id']==asset['id']],items=deepcopy(report['fixture']['items']),events=[],eventDigests={},totalEvents=0,manual={},userAcceptancePending=True,liveModelRequests=0,playbackRenderJobs=0)
            self._persist();return self.read()

    def append(self,request_id,events):
        if not isinstance(events,list) or not 1<=len(events)<=32:raise ContractError('INVALID_ARGUMENT','最多提交32项播放观察。')
        with self.lock:
            if not self.report or self.report['requestId']!=request_id:raise ContractError('REQUEST_NOT_FOUND','原4D记录不匹配。')
            prepared=[];batch={}
            for event in events:
                if not isinstance(event,dict) or set(event)!={'id','at','kind','mode','detail'}:raise ContractError('INVALID_ARGUMENT','播放观察字段不正确。')
                self.runtime.nodes.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',event['id'])
                if not isinstance(event['kind'],str) or not isinstance(event['mode'],str) or event['kind'] not in {'transport','sample','media','cleanup','lifecycle','repeat','manual','control','notification'} or event['mode'] not in {'single','export','timeline'}:raise ContractError('INVALID_ARGUMENT','播放观察类型不正确。')
                if not isinstance(event['at'],(int,float)) or not math.isfinite(event['at']) or not isinstance(event['detail'],dict):raise ContractError('INVALID_ARGUMENT','播放观察值不正确。')
                detail=event['detail']
                if not isinstance(detail.get('event'),str) or len(detail['event'])>128:raise ContractError('INVALID_ARGUMENT','播放观察事件名不正确。')
                if event['kind']=='manual' and not isinstance(detail.get('passed'),bool):raise ContractError('INVALID_ARGUMENT','观看试听结论不正确。')
                if event['kind']=='cleanup' and (not isinstance(detail.get('errors',[]),list) or any(not isinstance(e,str) for e in detail.get('errors',[]))):raise ContractError('INVALID_ARGUMENT','资源回收错误记录不正确。')
                try:encoded=json.dumps(event,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()
                except (ValueError,TypeError):raise ContractError('INVALID_ARGUMENT','播放观察包含无效值。')
                if len(encoded)>16384:raise ContractError('INVALID_ARGUMENT','播放观察超过大小限制。')
                if event['kind']=='sample' or 'media' in event['detail']:
                    detail=event['detail'];media=detail.get('media')
                    if not isinstance(media,list) or len(media)>12 or not isinstance(detail.get('clockPlaying'),bool):raise ContractError('INVALID_ARGUMENT','Invalid media sample')
                    for row in media:
                        if not isinstance(row,dict):raise ContractError('INVALID_ARGUMENT','Invalid media sample entry')
                        if not isinstance(row.get('key'),str) or len(row['key'])>256:raise ContractError('INVALID_ARGUMENT','Invalid media key')
                        if row.get('graphError') is not None and not isinstance(row['graphError'],str):raise ContractError('INVALID_ARGUMENT','Invalid media error')
                        for key in ['assetId','kind','sourceUrl','stage','elementId','audioPath']:
                            if row.get(key) is not None and (not isinstance(row[key],str) or len(row[key])>2048):raise ContractError('INVALID_ARGUMENT','Invalid media identity/stage')
                        if row.get('networkState') is not None and (type(row['networkState']) is not int or not 0<=row['networkState']<=3):raise ContractError('INVALID_ARGUMENT','Invalid media network state')
                        issue=row.get('mediaError')
                        if issue is not None and (not isinstance(issue,dict) or not isinstance(issue.get('message'),str) or (issue.get('code') is not None and (type(issue['code']) is not int or not 0<=issue['code']<=4))):raise ContractError('INVALID_ARGUMENT','Invalid native media error')
                        for key in ['time','target','gain','rate','joinSeeks','joinElapsedMs','joinSeekCostSeconds']:
                            number=row.get(key)
                            if number is not None and (not isinstance(number,(float,int)) or not math.isfinite(number)):raise ContractError('INVALID_ARGUMENT','Invalid media time/gain')
                        if not isinstance(row.get('readyState'),int) or not 0<=row['readyState']<=4:raise ContractError('INVALID_ARGUMENT','Invalid media readiness')
                        for key in ['paused','seeking','warming','graphConnected']:
                            if not isinstance(row.get(key,False),bool):raise ContractError('INVALID_ARGUMENT','Invalid media state')
                digest=sha256(encoded).hexdigest();old=self.report['eventDigests'].get(event['id']) or batch.get(event['id'])
                if old and old!=digest:raise ContractError('REQUEST_ID_REUSED','同编号播放观察内容不同。')
                if not old:prepared.append((event,digest));batch[event['id']]=digest
            if self.report['totalEvents']+len(prepared)>4000:raise ContractError('INVALID_ARGUMENT','本轮观察已达4000项上限，请复制保留摘要。')
            for event,digest in prepared:
                self.report['events'].append(event);self.report['eventDigests'][event['id']]=digest;self.report['totalEvents']+=1
                if event['kind']=='manual':self.report['manual'][event['mode']]=deepcopy(event['detail'])
            self._persist();return dict(accepted=len(prepared),totalEvents=self.report['totalEvents'])

    def _evidence(self):
        events=self.report['events'];modes={m:{k:0 for k in ['play','pause','seek','ended','samples','errors']} for m in ['single','export','timeline']}
        graph=set();errors=[];cleanup=[];stable=[];transitions=[];quiet_until=0;repeats=[];gains=[];output_device=[];failures=[];media_issues=[];retries=[];last_samples=[];native_diagnostics=[]
        for e in events:
            d=e['detail'];mode=e['mode'];name=d.get('event');row=modes[mode]
            if name=='seeked':row['seek']+=1
            if name in row:row[name]+=1
            if e['kind']=='transport':quiet_until=e['at']+1000;transitions.append(e)
            if e['kind']=='sample':
                last_samples.append(e)
                row['samples']+=1
                for media in d.get('media',[]):
                    if not isinstance(media,dict):continue
                    if media.get('graphConnected'):graph.add(media.get('key',''))
                    if media.get('graphError'):errors.append(media['graphError'])
                    target,actual=media.get('target'),media.get('time')
                    if (d.get('clockPlaying') and e['at']>=quiet_until and not media.get('paused',True) and not media.get('seeking',True) and not media.get('warming',False) and media.get('readyState',0)>=3 and isinstance(target,(float,int)) and isinstance(actual,(float,int))):stable.append(abs(target-actual))
                    if media.get('gain') is not None:gains.append(dict(at=e['at'],key=media.get('key'),gain=media['gain']))
            if e['kind']=='cleanup':
                cleanup.append(e)
                if d.get('errors'):errors.extend(map(str,d['errors']))
            if e['kind']=='repeat':repeats.append(d)
            if e['kind']=='control' and name=='output-device-observation':output_device.append(e)
            if name.startswith('native-audio-'):native_diagnostics.append(e)
            if name in {'failure','audio-track-error'}:failures.append(e)
            if name in {'source-clock-error','media-load-error'}:media_issues.append(e)
            if name in {'retry-requested','retry-playing','audio-retry-requested'}:retries.append(e)
            if name in {'error','preview-failed'} or d.get('error'):errors.append(str(d.get('error') or name));row['errors']+=1
        stable.sort()
        return dict(nativeAudioDiagnostics=native_diagnostics[-24:],modes=modes,graphConnectedKeys=sorted(graph),errors=errors,failureSnapshots=failures[-6:],mediaIssues=media_issues[-8:],retryEvents=retries[-12:],lastSamples=last_samples[-3:],cleanup=cleanup,repeat=repeats[-12:],gains=gains[-20:],transport=transitions[-24:],outputDevice=output_device[-6:],drift=dict(scope='settled playing samples, excluding first second after transport; not acoustic output measurement',samples=len(stable),p95Seconds=stable[min(len(stable)-1,int(len(stable)*.95))] if stable else None,maxSeconds=max(stable) if stable else None,hardCorrectionBoundarySeconds=.07))

    def read(self):
        with self.lock:
            native=self._native_exit();source=None;report=None;evidence=None
            if self.report:
                pid=self.report['projectId'];state=self.runtime.projects.read(pid)
                report={k:deepcopy(v) for k,v in self.report.items() if k not in {'assets','items','plan','events','eventDigests'}}
                source=dict(projectId=pid,timelineNodeId=self.report['timelineNodeId'],plan=deepcopy(self.report['plan']),assets=deepcopy(self.report['assets']),items=deepcopy(self.report['items']),primaryOutput=deepcopy(self.report['primaryOutput']))
                report['sourceUnchanged']=state['changeCursor']==self.report['sourceCursor'];evidence=self._evidence()
            stopped=[h for h in self.hosts if h['event']=='stopped'];last=stopped[-1] if stopped else None
            known_native=bool(native and any(h['instanceId']==native.get('instanceId') for h in self.hosts))
            failures=[]
            if known_native and (native.get('code') or native.get('nativeError') or native.get('signal') or native.get('exitCode')!=0):failures.append('NATIVE_EXIT_NOT_CLEAN')
            if last and native and native.get('instanceId')==last['instanceId']:
                if any(c['running'] for c in last['ownedProcesses']['children']):failures.append('OWNED_CHILD_STILL_RUNNING')
                if last['activeJobs']:failures.append('JOBS_STILL_ACTIVE_AFTER_STOP')
            exit_passed=bool(last and native and native.get('instanceId')==last['instanceId'] and native.get('state')=='stopped' and native.get('running') is False and not failures)
            stopping=next((h for h in reversed(self.hosts) if last and h['instanceId']==last['instanceId'] and h['event']=='stopping'),None)
            during_render=bool(exit_passed and stopping and stopping.get('workProbe',{}).get('mode')=='exit' and any(c['running'] and c['pid'] in stopping['workProbe']['ownedChildPids'] for c in stopping['ownedProcesses']['children']))
            return dict(stage='4D',scope='playback-observation-not-user-acceptance',report=report,source=source,evidence=evidence,workProbe=self.probe.read(),hostHistory=deepcopy(self.hosts),nativeExit=native,exitEvidence=dict(status='passed' if exit_passed else 'failed' if failures else 'pending',failureReasons=failures,duringOwnedRender='passed' if during_render else 'pending',matchedInstanceId=last['instanceId'] if exit_passed else None),userAcceptancePending=True,liveModelRequests=0)
