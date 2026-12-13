"""Private, bounded task artifacts. These files are never registered as Assets."""
from hashlib import sha256
from datetime import datetime,timezone
import json
import shutil
import time
from uuid import uuid4

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from .generation_contract import SCHEMA,LIMITS,require


def digest(raw):return 'sha256:'+sha256(raw).hexdigest()


class MotionCandidates:
    def __init__(self,projects,files):
        self.projects,self.files=projects,files
        self.catalog=projects.store.registry.catalog

    def directory(self,pid,jid):
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',jid)
        root=self.projects.store.directory(pid);self.files.check_directory(root)
        for part in ('staging','motion-generation',jid):
            root=root/part;self.files.directory(root)
        return root

    def budget(self,path,extra):
        require(not any(p.is_symlink() for p in path.iterdir()),'INVALID_ASSET_PATH','候选目录含无效链接。')
        require(sum(p.lstat().st_size for p in path.iterdir())+extra<=LIMITS['maxRetainedBytes'],
                'MOTION_GENERATION_BUDGET','任务候选留存超过预算。')

    def put(self,pid,jid,raw,*,token=None):
        token=token or str(uuid4())
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',token)
        require(len(raw)<=LIMITS['maxCandidateBytes'],'MOTION_GENERATION_BUDGET','候选文件超过预算。')
        value={'token':token,'fingerprint':digest(raw),'sizeBytes':len(raw)}
        path=self.directory(pid,jid);destination=path/(token+'.content')
        if destination.exists():
            require(self.read(pid,jid,value)==raw,'MOTION_CANDIDATE_CHANGED','候选暂存身份冲突。')
        else:
            self.budget(path,len(raw));self.files.write_once(destination,raw)
        return value

    def read(self,pid,jid,artifact):
        self.catalog.validate(SCHEMA+'GenerationArtifact',artifact)
        with self.files.read(self.directory(pid,jid)/(artifact['token']+'.content')) as handle:
            raw=handle.read(LIMITS['maxCandidateBytes']+1)
        require(len(raw)==artifact['sizeBytes'] and digest(raw)==artifact['fingerprint'],
                'MOTION_CANDIDATE_CHANGED','候选字节与固定检查点不符。')
        return raw

    def receipt(self,context,row,elapsed):
        value={'jobId':context.job_id,'inputFingerprint':context.snapshot['inputFingerprint'],'round':row,
               'elapsedMilliseconds':elapsed}
        raw=json.dumps(value,ensure_ascii=False,separators=(',',':')).encode('utf-8')
        path=self.directory(context.project_id,context.job_id)
        self.budget(path,len(raw));self.files.write_once(path/(row['requestId']+'.receipt.json'),raw)

    def completed(self,context,row):
        """A durable full-response receipt can settle a crash before ledger commit."""
        path=self.directory(context.project_id,context.job_id)/(row['requestId']+'.receipt.json')
        if not path.exists():return None
        with self.files.read(path) as handle:raw=handle.read(16385)
        require(len(raw)<=16384,'MOTION_CANDIDATE_CHANGED','候选回执超过预算。')
        value=loads(raw)
        require(set(value)=={'jobId','inputFingerprint','round','elapsedMilliseconds'} and value['jobId']==context.job_id
                and value['inputFingerprint']==context.snapshot['inputFingerprint'],
                'MOTION_CANDIDATE_CHANGED','候选回执不属于当前固定任务。')
        require(isinstance(value['elapsedMilliseconds'],int) and not isinstance(value['elapsedMilliseconds'],bool)
                and 0<=value['elapsedMilliseconds']<=9007199254740991,'MOTION_CANDIDATE_CHANGED','候选回执耗时无效。')
        complete=value['round'];self.catalog.validate(SCHEMA+'GenerationRound',complete)
        require(complete['state']=='completed' and complete['response'] is not None
                and all(complete[k]==row[k] for k in ['requestId','round','executionId','estimatedInputTokens'])
                and all(complete.get(k)==row.get(k) for k in ['baseCandidate','baseAuthor','purpose','budget','requestFingerprint']),
                'MOTION_CANDIDATE_CHANGED','候选回执与原模型请求不符。')
        self.read(context.project_id,context.job_id,complete['response'])
        return complete,value['elapsedMilliseconds']

    def cleanup(self,pid,*,now=None):
        """Terminal/orphan files expire; interrupted or uncertain tasks retain proof."""
        now=time.time() if now is None else now
        root=self.projects.store.directory(pid)
        for part in ('staging','motion-generation'):
            root=root/part
            if not root.exists():return
            self.files.check_directory(root)
        jobs={j['id']:j for j in self.projects.read(pid)['jobs']}
        for path in root.iterdir():
            try:self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',path.name)
            except ContractError:continue
            if path.is_symlink() or not path.is_dir():continue
            job=jobs.get(path.name)
            if job:
                if job['status'] not in {'succeeded','failed','cancelled'}:continue
                finished=datetime.fromisoformat(job['finishedAt'].replace('Z','+00:00')).timestamp()
            else:finished=path.lstat().st_mtime
            if now-finished>=LIMITS['retentionHours']*3600:shutil.rmtree(path)
