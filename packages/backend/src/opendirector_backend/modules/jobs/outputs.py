"""Recoverable executor handoff files; formal Asset/ResultVersion publication is M3-04."""
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4, uuid5

from opendirector_contracts import ContractError
from opendirector_contracts.catalog import loads
from ..assets.publication import encoded
from ..projects.service import utc_now

NAMESPACE = UUID('40e6ef49-8a5e-4406-aee3-d186c7d5da17')
SCHEMA = 'urn:opendirector:contracts:v1:jobs#/$defs/OutputManifest'


class JobOutputs:
    def __init__(self, projects, files, *, max_bytes=2*1024**3):
        self.projects,self.files,self.max_bytes = projects,files,max_bytes
        self.catalog = projects.store.registry.catalog

    def directory(self, project_id):
        root=self.projects.store.directory(project_id)
        self.files.check_directory(root)
        self.files.directory(root/'staging')
        self.files.directory(root/'staging'/'job-outputs')
        return root/'staging'/'job-outputs'

    def prepare(self, project_id, source, *, check=lambda:None):
        directory=self.directory(project_id);token=str(uuid4());path=directory/(token+'.part')
        source=BytesIO(source) if isinstance(source,bytes) else source
        count=0;digest=sha256()
        try:
            with self.files.create(path) as handle:
                while True:
                    check()
                    block=source.read(1024*1024)
                    if not block:break
                    if not isinstance(block,bytes):raise ContractError('OUTPUT_INVALID','Output must be binary')
                    count+=len(block)
                    if count>self.max_bytes:raise ContractError('OUTPUT_TOO_LARGE','Output exceeds the limit')
                    digest.update(block);handle.write(block)
                self.files.sync(handle)
            return token,count,'sha256:'+digest.hexdigest()
        except BaseException:
            self.files.remove(path)
            raise

    def _verify(self,path,manifest):
        count=0;digest=sha256()
        with self.files.read(path) as handle:
            while block:=handle.read(1024*1024):count+=len(block);digest.update(block)
        if count!=manifest['sizeBytes'] or 'sha256:'+digest.hexdigest()!=manifest['fingerprint']:
            raise ContractError('OUTPUT_CORRUPT','Executor output changed or is incomplete')

    def _read(self,path):
        with self.files.read(path) as handle:raw=handle.read(65537)
        if len(raw)>65536:raise ContractError('OUTPUT_MANIFEST_INVALID','Oversized output manifest')
        return self.catalog.validate(SCHEMA,loads(raw))

    def _identity(self,manifest,job):
        expected=str(uuid5(NAMESPACE,job['id']+'/'+str(manifest['outputIndex'])))
        checkpoint=job['checkpoint'] or {}
        prior=checkpoint.get('recovery',{}).get('publicationIds',[])
        registered=any(output['outputIndex']==manifest['outputIndex']
                       and output['asset']['fingerprint']==manifest['fingerprint']
                       and output['asset']['kind']==manifest['kind'] for output in job['outputs'])
        file=job.get('delivery',{}).get('file')
        registered=registered or bool(file and manifest['outputIndex']==0 and manifest['kind']=='video' and file['fingerprint']==manifest['fingerprint'])
        if (manifest['id']!=expected or manifest['projectId']!=job['projectId']
                or manifest['jobId']!=job['id'] or manifest['inputSnapshotId']!=job['inputSnapshotId']
                or (manifest['executionId']!=job.get('executionId') and manifest['id'] not in prior and not registered)):
            raise ContractError('OUTPUT_MANIFEST_INVALID','Output execution identity does not match')

    def _finish(self,directory,manifest):
        identity=manifest['id'];body=directory/(identity+'.content')
        part=directory/(manifest['stagingToken']+'.part')
        if not body.exists():
            self._verify(part,manifest)
            self.files.publish(part,body)
        self._verify(body,manifest)
        final=directory/(identity+'.json')
        if final.exists():
            if self._read(final)!=manifest:raise ContractError('OUTPUT_SLOT_CONFLICT','Output slot is already owned')
        else:self.files.write_once(final,encoded(manifest))
        self.files.remove(part)
        self.files.remove(directory/(identity+'.plan.json'))
        return manifest

    def publish(self,job,execution_id,index,kind,prepared):
        token,size,fingerprint=prepared;directory=self.directory(job['projectId'])
        self.catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Counter',index)
        identity=str(uuid5(NAMESPACE,job['id']+'/'+str(index)))
        manifest={'schemaVersion':1,'id':identity,'projectId':job['projectId'],'jobId':job['id'],
            'inputSnapshotId':job['inputSnapshotId'],'executionId':execution_id,'outputIndex':index,
            'kind':kind,'fingerprint':fingerprint,'sizeBytes':size,'stagingToken':token,'createdAt':utc_now()}
        self.catalog.validate(SCHEMA,manifest)
        if (directory/(identity+'.json')).exists() or (directory/(identity+'.plan.json')).exists():
            prior=self._read(directory/(identity+'.json') if (directory/(identity+'.json')).exists()
                             else directory/(identity+'.plan.json'))
            self._identity(prior,job)
            if any(prior[k]!=manifest[k] for k in ['kind','fingerprint','sizeBytes']):
                raise ContractError('OUTPUT_SLOT_CONFLICT','Output slot cannot be overwritten')
            self.files.remove(directory/(token+'.part'))
            return self._finish(directory,prior)
        self.files.write_once(directory/(identity+'.plan.json'),encoded(manifest))
        return self._finish(directory,manifest)

    def discard_unplanned(self,project_id,prepared):
        directory=self.directory(project_id);token=prepared[0]
        for path in directory.glob('*.plan.json'):
            if self._read(path)['stagingToken']==token:return
        self.files.remove(directory/(token+'.part'))

    def recover(self,job):
        directory=self.directory(job['projectId']);found={}
        for path in sorted(directory.glob('*.json')):
            if not path.exists():continue  # Finishing the final record may consume its plan.
            manifest=self._read(path)
            if manifest['jobId']!=job['id']:continue
            self._identity(manifest,job)
            identity=manifest['id']
            if path.name not in {identity+'.json',identity+'.plan.json'}:
                raise ContractError('OUTPUT_MANIFEST_INVALID','Output manifest filename does not match')
            found[identity]=self._finish(directory,manifest)
        return sorted(found.values(),key=lambda m:m['outputIndex'])
