"""Durable generation admission only; no model invocation or product test executor."""
from contextlib import ExitStack
from copy import deepcopy
from hashlib import sha256
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import uuid4

import rfc8785
from opendirector_contracts import ContractError

from ...kernel.commands import COMMANDS, CommandDefinition, CommandResult, Rejection
from ..assets.lifecycle import require_available
from ..canvas.generation import validate_tokens
from ..canvas.references import incoming, owned_spec, require_target, target_versions, connection_issue
from ..projects.service import utc_now
from .inputs import snapshot_fingerprint

SNAPSHOT = 'urn:opendirector:contracts:v1:project#/$defs/InputSnapshot'


def validate_parameters(catalog,profile,spec):
    if spec['parameterSchemaKey'] != profile.parameter_schema_key:
        raise Rejection('PARAMETER_SCHEMA_CHANGED','模型参数规则已变化，请重新读取配置。')
    if profile.parameter_schema_ref is None:
        if spec['parameters']:raise Rejection('INVALID_PARAMETERS','当前能力不接受额外参数。')
    else:
        try:catalog.validate(profile.parameter_schema_ref,spec['parameters'])
        except ContractError as error:
            # Keep the public validation authoritative; expose only the schema
            # field/type, never echo arbitrary parameter values into a tool log.
            field=error.path.strip('/').split('/')[0]
            rule=catalog.schema(profile.parameter_schema_ref).get('properties',{}).get(field,{})
            hint=(' 字段 '+field+' 必须使用 JSON '+rule['type']+' 类型，不能将数值或布尔值写成字符串。') if isinstance(rule.get('type'),str) else ''
            raise Rejection('INVALID_PARAMETERS','参数不符合该模型的规则。'+hint+' 请按 generation_catalog 的 parameterSchema 检查类型、取值和范围，修正后再保存。') from error


@dataclass(frozen=True)
class GenerationAdmission:
    """Trusted exact binding and public execution description, supplied at composition."""
    kind: str
    model_config_id: str
    model: dict
    executor_key: str
    parameter_schema_key: str | None
    parameter_schema_ref: str | None


class GenerationAdmissions:
    def __init__(self, catalog, profiles=()):
        self.catalog = catalog
        self._profiles = {}
        profiles = list(profiles)
        if not profiles:return
        model_schema = catalog.schema(SNAPSHOT)['properties']['configuration']['oneOf'][0]['properties']['model']
        # Give the inline public descriptor its own offline validation context.
        self.model_catalog = catalog.extend([{
            '$schema':'https://json-schema.org/draft/2020-12/schema', '$id':'urn:opendirector:admission:model',
            '$defs':{'Model':model_schema}}])
        for original in profiles:
            profile = deepcopy(original)
            catalog.validate('urn:opendirector:contracts:v1:core#/$defs/Id',profile.model_config_id)
            self.model_catalog.validate('urn:opendirector:admission:model#/$defs/Model',profile.model)
            if not profile.model.get('adapterVersion'):
                raise ContractError('INVALID_ADMISSION_PROFILE','Adapter version must be fixed')
            if profile.kind not in {'text','image','video','audio'} or not profile.executor_key.strip():
                raise ContractError('INVALID_ADMISSION_PROFILE','Invalid generation kind or executor')
            if (profile.parameter_schema_key is None) != (profile.parameter_schema_ref is None):
                raise ContractError('INVALID_ADMISSION_PROFILE','Parameter key and schema must be paired')
            if profile.parameter_schema_ref is not None:catalog.schema(profile.parameter_schema_ref)
            endpoint = profile.model.get('publicEndpoint')
            if endpoint is not None:
                url = urlsplit(endpoint)
                if url.scheme not in {'http','https'} or not url.hostname or url.username or url.password or url.query or url.fragment:
                    raise ContractError('INVALID_ADMISSION_PROFILE','Endpoint must not contain credentials or query data')
            key = (profile.kind,profile.model_config_id,profile.model['modelId'],profile.model['capabilityKey'])
            if key in self._profiles:raise ContractError('INVALID_ADMISSION_PROFILE','Duplicate binding')
            self._profiles[key] = profile

    @property
    def available(self):
        return bool(self._profiles)

    def resolve(self, kind, spec):
        binding = spec['modelBinding']
        if binding is None:raise Rejection('MODEL_NOT_CONFIGURED','请先保存模型选择。')
        profile = self._profiles.get((kind,binding['modelConfigId'],binding['modelId'],binding['capabilityKey']))
        if profile is None:raise Rejection('MODEL_UNAVAILABLE','该模型尚无可用的生成执行能力。')
        validate_parameters(self.catalog,profile,spec)
        return deepcopy(profile)


@dataclass
class PreparedGeneration:
    basis: dict
    profile: GenerationAdmission
    resources: ExitStack

    def close(self):
        self.resources.close()


class GenerationAcceptance:
    def __init__(self, projects, publication, types, admissions,*,accepting=lambda:True,
                 notify=lambda:None,validate_profile=lambda _profile:None):
        self.projects,self.publication,self.types,self.admissions = projects,publication,types,admissions
        self.catalog = projects.store.registry.catalog
        self.accepting,self.notify,self.validate_profile=accepting,notify,validate_profile
        self.freeze_basis=None

    def basis(self, state, payload):
        if not self.accepting():raise Rejection('HOST_STOPPING','宿主正在退出，不再接受新任务。')
        if payload['source'] != 'generation':
            raise Rejection('CAPABILITY_UNAVAILABLE','当前只接受生成任务，编辑文档保存不创建任务。')
        nodes = {row['id']:row for row in state['nodes']}
        node = nodes.get(payload['nodeId'])
        if node is None:raise Rejection('NOT_FOUND','目标节点已不存在。')
        require_target(node)
        spec = owned_spec(state,node)
        if spec is None or spec['id'] != payload['specId']:
            raise Rejection('GENERATION_SPEC_CHANGED','生成配置已变化，请重新读取后提交。')
        if spec['ownerNodeId'] != node['id'] or spec['kind'] != node['kind']:
            raise Rejection('GENERATION_SPEC_CHANGED','生成配置不属于该目标。')
        validate_tokens(state,spec,spec['promptParts'])
        profile = self.admissions.resolve(node['kind'],spec)
        if hasattr(self.admissions,'validate_execution'):self.admissions.validate_execution(profile)
        self.validate_profile(profile)
        refs = incoming(state,spec)
        pinned=payload.get('inputResults',{})
        if not set(pinned)<={r['id'] for r in refs}:
            raise Rejection('INPUT_NOT_READY','固定结果必须属于当前实际参考关系。')
        if (node['kind']=='text' or node['kind']=='motion' and node['currentResultVersionId'] is None) and not refs and not any(p.get('text','').strip() or p['type']=='motion_library' for p in spec['promptParts']):
            raise Rejection('INPUT_NOT_READY','请填写提示词或添加有内容的参考。')
        results = {row['id']:row for row in state['resultVersions']}
        assets = {row['id']:row for row in state['assets']}
        resolved = []
        for reference in refs:
            source = nodes.get(reference['sourceNodeId'])
            if source is None:raise Rejection('INPUT_NOT_READY','参考节点已不存在。')
            if connection_issue(self.types,source['kind'],node['kind']) is not None:
                raise Rejection('REFERENCE_TYPE_NOT_ALLOWED','参考类型不符合该目标规则。')
            result = results.get(pinned.get(reference['id'],source['currentResultVersionId']))
            if result is None:raise Rejection('INPUT_NOT_READY','参考节点还没有正式内容。')
            if result['nodeId']!=source['id'] or result['asset']['kind']!=source['kind']:
                raise Rejection('INPUT_NOT_READY','固定参考结果不属于来源节点。')
            asset = assets[result['asset']['assetId']]
            require_available(state,asset['id'])
            resolved.append({'referenceId':reference['id'],'role':reference['role'],'order':reference['order'],
                'subjectSlot':None,'asset':deepcopy(result['asset']),'metadata':deepcopy(asset['metadata']),
                'sourceTrace':{'nodeId':source['id'],'kind':source['kind'],'title':source['title'],
                               'revision':source['revision'],'resultVersionId':result['id']}})
        configuration_versions = [{'objectType':'generation_spec','id':spec['id'],'revision':spec['revision']},
            *[{'objectType':'reference','id':r['id'],'revision':r['revision']} for r in refs]]
        if node['kind']=='motion':
            doc=next(d for d in state['editorDocuments'] if d['id']==node['binding']['documentId'])
            configuration_versions.append({'objectType':'editor_document','id':doc['id'],'revision':doc['revision']})
        basis={'node':deepcopy(node),'spec':deepcopy(spec),'inputs':resolved,
               'configurationVersions':configuration_versions}
        if pinned:basis['inputResults']=deepcopy(pinned)
        if self.freeze_basis:self.freeze_basis(state,basis)
        if hasattr(self.admissions,'validate_inputs'):self.admissions.validate_inputs(profile,basis['inputs'],spec)
        return basis, profile

    @staticmethod
    def input_basis_fingerprint(basis,profile):
        value=dict(spec=basis['spec'],configurationVersions=basis['configurationVersions'],model=profile.model,
            inputs=[{k:row[k] for k in ['referenceId','role','order','asset','metadata']}
                | dict(nodeId=row['sourceTrace']['nodeId'],resultVersionId=row['sourceTrace']['resultVersionId']) for row in basis['inputs']])
        if 'motionGeneration' in basis:value['motionGeneration']=basis['motionGeneration']
        return 'sha256:'+sha256(rfc8785.dumps(value)).hexdigest()

    def check_input_basis(self,command,basis,profile):
        expected=command['payload'].get('expectedInputFingerprint')
        if expected is not None and expected!=self.input_basis_fingerprint(basis,profile):
            raise Rejection('INPUT_CHANGED','预检后参考或模型配置已变化，请重新预检，不会按旧依据提交。')

    def prepare(self, command, _fingerprint):
        basis,profile = self.basis(self.projects.read(command['projectId']),command['payload'])
        self.check_input_basis(command,basis,profile)
        resources = ExitStack()
        try:
            checked = set();texts={}
            for row in basis['inputs']:
                aid = row['asset']['assetId']
                if aid in checked:continue
                content = self.publication.open_content(command['projectId'],aid)
                resources.callback(content.close)
                if content.fingerprint != row['asset']['fingerprint'] or content.metadata != row['metadata']:
                    raise Rejection('INPUT_CHANGED','参考文件依据已变化，请重新提交。')
                if row['asset']['kind'] in {'text','motion'}:
                    try:
                        raw=content.handle.read()
                        if row['asset']['kind']=='motion':
                            from ..motion.generation_inputs import text_projection
                            text=text_projection(raw)
                        else:text=raw.decode('utf-8-sig')
                    except UnicodeError as error:
                        raise Rejection('REFERENCE_UNAVAILABLE','文本参考不是有效的 UTF-8 内容。') from error
                    if not text.strip():raise Rejection('INPUT_NOT_READY','文本参考内容为空。')
                    texts[aid]=text
                checked.add(aid)
            if hasattr(self.admissions,'validate_prompt'):self.admissions.validate_prompt(profile,basis,texts)
            return PreparedGeneration(basis,profile,resources)
        except BaseException:
            resources.close()
            raise

    def required_versions(self, command, tx):
        payload = command['payload']
        if payload['source'] != 'generation':return {('node',payload['nodeId'])}
        node = tx.get('nodes',payload['nodeId'])
        return target_versions(tx.snapshot(),node)

    def accept(self, tx, command, prepared):
        basis,profile = self.basis(tx.snapshot(),command['payload'])
        self.check_input_basis(command,basis,profile)
        # Compare current formal inputs with the bytes checked outside the write
        # transaction; source moves/renames are trace changes, not input changes.
        def checked_projection(value):
            return {'spec':value['spec'],'configurationVersions':value['configurationVersions'],'motionGeneration':value.get('motionGeneration'),'inputResults':value.get('inputResults',{}),
                    'inputs':[{k:row[k] for k in ['referenceId','role','order','subjectSlot','asset','metadata']}
                        | {'sourceNodeId':row['sourceTrace']['nodeId'],
                           'resultVersionId':row['sourceTrace']['resultVersionId']} for row in value['inputs']]}
        if (rfc8785.dumps(checked_projection(basis)) != rfc8785.dumps(checked_projection(prepared.basis))
                or profile != prepared.profile):
            raise Rejection('INPUT_CHANGED','准备期间配置或参考内容已变化，请重新读取后提交。')
        node = basis['node']
        if node['runEpoch'] >= 9007199254740991:
            raise Rejection('RUN_EPOCH_EXHAUSTED','节点运行序号已达上限。')
        now = utc_now(); epoch = node['runEpoch'] + 1
        snapshot_id,job_id = str(uuid4()),getattr(prepared,'job_id',None) or str(uuid4())
        snapshot = {'id':snapshot_id,'projectId':command['projectId'],'schemaVersion':1,'createdAt':now,
            'operationId':command['operationId'],'jobKind':'generation',
            'targetNode':{'nodeId':node['id'],'kind':node['kind'],'title':node['title']},
            'configuration':{'type':'generation','spec':basis['spec'],'model':deepcopy(profile.model)},
            'resolvedInputs':basis['inputs'],'inputFingerprint':'','fingerprintVersion':'input-v1',
            'adoptionGuard':{'selectionRevision':node['selectionRevision'],'runEpoch':epoch,
                             'configurationVersions':basis['configurationVersions']}}
        if basis.get('inputResults'):snapshot['configuration']['inputResults']=deepcopy(basis['inputResults'])
        if hasattr(self.admissions,'request_mapping'):
            mapping=self.admissions.request_mapping(profile,basis)
            if mapping is not None:snapshot['configuration']['requestMapping']=deepcopy(mapping)
        if 'motionGeneration' in basis:snapshot['configuration']['motionGeneration']=deepcopy(basis['motionGeneration'])
        if getattr(prepared,'motion_recovery',None):
            snapshot['configuration']['motionGeneration']['recovery']=deepcopy(prepared.motion_recovery)
        snapshot['inputFingerprint'] = snapshot_fingerprint(snapshot)
        self.catalog.validate(SNAPSHOT,snapshot)
        job = {'id':job_id,'projectId':command['projectId'],'schemaVersion':1,'revision':1,
            'createdAt':now,'updatedAt':now,'operationId':command['operationId'],'targetNodeId':node['id'],
            'kind':'generation','executorKey':profile.executor_key,'inputSnapshotId':snapshot_id,
            'status':'queued','phase':'queued','progress':None,'acceptedAt':now,'startedAt':None,'finishedAt':None,
            'submission':{'state':'not_submitted','remoteTaskId':None},'checkpoint':None,'error':None,
            'cancelRequested':False,'remoteCancellation':'not_requested','outputs':[]}
        tx.insert('inputSnapshots',snapshot)
        tx.insert('jobs',job)
        tx.update('nodes',{**node,'revision':node['revision']+1,'updatedAt':now,'runEpoch':epoch},node['revision'])
        return CommandResult(outcome='accepted',job_ids=(job_id,),
            location={'nodeId':node['id'],'resultVersionId':None,'jobId':job_id})

    def definitions(self):
        if not self.admissions.available:return []
        def accepted(_command,receipt):
            if receipt['outcome']=='accepted':self.notify()
        return [CommandDefinition('creation.submit',COMMANDS+'Command',self.accept,self.required_versions,
                                  transaction_guard=(lambda _command:self.admissions.guard()) if hasattr(self.admissions,'guard') else None,
                                  prepare=self.prepare,release_prepared=lambda prepared:prepared.close(),after_commit=accepted)]
