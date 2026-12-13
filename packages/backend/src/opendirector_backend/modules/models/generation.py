"""Generation capability metadata and device-model binding, without built-in model calls."""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass,field,replace
from typing import Callable

from opendirector_contracts import ContractError
from ...kernel.commands import Rejection
from ..jobs.acceptance import GenerationAdmission,validate_parameters,SNAPSHOT
from ..jobs.executors import Executor,Executors,ExecutionFailure,ExecutionInterrupted

CANVAS='urn:opendirector:contracts:v1:canvas#/$defs/'


@dataclass(frozen=True)
class GenerationAdapter:
    """Trusted registration. Provider/model compatibility must be explicitly supplied."""
    key: str
    kind: str
    provider_id: str
    adapter_key: str
    version: str
    executor_key: str
    matches: Callable
    schemas: tuple[dict,...] = ()
    input_kinds: tuple[str,...] = ()
    parameter_schema_key: str | None = None
    parameter_schema_ref: str | None = None
    defaults: dict = field(default_factory=dict)
    controls: dict = field(default_factory=lambda:{'cancel':False,'reconcile':False,'resumeModes':[]})
    execute: Callable | None = None
    resume: Callable | None = None
    reconcile: Callable | None = None
    cancel: Callable | None = None
    model_inputs: Callable | None = None
    validate_content: Callable | None = None
    validate_prompt: Callable | None = None
    recover_download: Callable | None = None
    parameter_description: Callable | None = None
    validate_parameters: Callable | None = None
    request_mapping: Callable | None = None
    output_sizing: Callable | None = None
    model_kind: str | None = None
    recover_checkpoint: Callable | None = None
    execution_available: Callable | None = None


class ModelGeneration:
    def __init__(self,models,catalog,coordinator,adapters=()):
        adapters=tuple(adapters)
        self.models,self.catalog,self.coordinator=models,catalog.extend([s for a in adapters for s in a.schemas]),coordinator
        self.adapters={};self.acceptance=None
        for source in adapters:
            adapter=replace(source,schemas=tuple(deepcopy(source.schemas)),input_kinds=tuple(source.input_kinds),defaults=deepcopy(source.defaults),controls=deepcopy(source.controls))
            if (adapter.kind,adapter.key) in self.adapters or not callable(adapter.matches):
                raise ContractError('INVALID_GENERATION_ADAPTER','Duplicate or invalid generation capability')
            models.registry.get(adapter.provider_id)
            if not adapter.executor_key.strip():raise ContractError('INVALID_GENERATION_ADAPTER','Executor identity is required')
            self.catalog.validate(CANVAS+'GenerationCapability',self.describe(adapter))
            if (adapter.parameter_schema_key is None)!=(adapter.parameter_schema_ref is None):
                raise ContractError('INVALID_GENERATION_ADAPTER','Parameter identity and schema must be paired')
            if adapter.parameter_schema_ref:
                self.catalog.validate(adapter.parameter_schema_ref,adapter.defaults)
            elif adapter.defaults:raise ContractError('INVALID_GENERATION_ADAPTER','Defaults require a parameter schema')
            # Validate executor controls even for a metadata-only capability.
            self.catalog.validate('urn:opendirector:contracts:v1:jobs#/$defs/ExecutorCapabilities',adapter.controls)
            if adapter.execute is None and (adapter.resume or adapter.reconcile or adapter.cancel):
                raise ContractError('INVALID_GENERATION_ADAPTER','Controls require an execution handler')
            self.adapters[(adapter.kind,adapter.key)]=adapter

    @property
    def available(self):return any(a.execute is not None for a in self.adapters.values())

    @contextmanager
    def guard(self):
        # Shared order with host updates: coordinator, model settings, project transaction.
        with self.coordinator._lock,self.models.store.lock:yield

    def describe(self,adapter,config=None,parameters=None,input_kinds=()):
        schema=self.catalog.schema(adapter.parameter_schema_ref) if adapter.parameter_schema_ref else None
        defaults=deepcopy(adapter.defaults)
        if config and adapter.parameter_description:
            schema,defaults=adapter.parameter_description(config,parameters or {},input_kinds,deepcopy(schema))
        reason='EXECUTOR_UNAVAILABLE' if adapter.execute is None else 'MODEL_KEY_REQUIRED' if config and not config['hasKey'] else None
        if reason is None and adapter.execution_available and not adapter.execution_available():reason='MOTION_RENDERER_UNAVAILABLE'
        value={'key':adapter.key,'kind':adapter.kind,'adapterKey':adapter.adapter_key,'adapterVersion':adapter.version,
            'inputKinds':list(adapter.input_kinds),'parameterSchemaKey':adapter.parameter_schema_key,
            'parameterSchema':schema,'defaults':defaults,
            'execution':{'available':reason is None,'reason':reason},'controls':deepcopy(adapter.controls)}
        if adapter.model_inputs:value['modelInputKinds']=adapter.model_inputs(config) if config else None
        if adapter.output_sizing:value['outputSizing']=adapter.output_sizing()
        return value

    def configuration(self,identity):
        state=self.models.generation_state()
        config=next((m for m in state['models'] if m['id']==identity),None)
        if config is None:raise Rejection('MODEL_CONFIG_NOT_FOUND','模型配置已删除，请重新选择。')
        return config

    @staticmethod
    def binding(config):
        return {'modelConfigId':config['id'],'modelRevision':config['revision'],
                'connectionId':config['connectionId'],'providerId':config['providerId']}

    def compatible(self,adapter,config):
        return adapter.provider_id==config['providerId'] and bool(adapter.matches(deepcopy(config)))

    def resolve(self,kind,spec):
        binding=spec['modelBinding']
        if binding is None:raise Rejection('MODEL_NOT_CONFIGURED','请先保存模型选择。')
        adapter=self.adapters.get((kind,binding['capabilityKey']))
        if adapter is None:raise Rejection('MODEL_UNAVAILABLE','该模型尚无已注册的生成能力。')
        config=self.configuration(binding['modelConfigId'])
        if config['kind']!=(adapter.model_kind or kind):raise Rejection('MODEL_KIND_MISMATCH','模型配置类别与节点类型不匹配，请重新选择。')
        if binding['modelId']!=config['modelName']:raise Rejection('MODEL_CONFIGURATION_CHANGED','模型名称已变化，请重新选择。')
        if not self.compatible(adapter,config):
            raise Rejection('MODEL_UNAVAILABLE','该模型尚无已注册的生成能力。')
        model={'adapterKey':adapter.adapter_key,'adapterVersion':adapter.version,'capabilityKey':adapter.key,
               'modelId':config['modelName'],'publicEndpoint':config['url'],'settingsBinding':self.binding(config)}
        if adapter.model_inputs:model['inputKinds']=adapter.model_inputs(config)
        profile=GenerationAdmission(kind,config['id'],model,adapter.executor_key,adapter.parameter_schema_key,adapter.parameter_schema_ref)
        self.catalog.validate(SNAPSHOT+'/properties/configuration/oneOf/0/properties/model',model)
        validate_parameters(self.catalog,profile,spec)
        if adapter.validate_parameters:adapter.validate_parameters(config,spec)
        return profile

    def validate_execution(self,profile):
        config=self.configuration(profile.model_config_id)
        if not config['hasKey']:raise Rejection('MODEL_KEY_REQUIRED','请先配置该模型连接的密钥。')
        adapter=self.adapters[(profile.kind,profile.model['capabilityKey'])]
        if adapter.execute is None:raise Rejection('EXECUTOR_UNAVAILABLE','该生成能力的执行器尚未接入。')
        if adapter.execution_available and not adapter.execution_available():
            raise Rejection('MOTION_RENDERER_UNAVAILABLE','动效供帧宿主尚未就绪，请检查应用后重试。')

    def validate_inputs(self,profile,inputs,spec=None):
        inputs=[row for row in inputs if row.get('role')!='motion.resource']
        adapter=self.adapters[(profile.kind,profile.model['capabilityKey'])]
        for row in inputs:
            from ..motion.generation_inputs import transport_kind
            kind=row['asset']['kind']
            if kind=='motion' and profile.kind not in {'text','motion'}:
                raise Rejection('MODEL_INPUT_NOT_SUPPORTED','不支持将动效节点直接作为图片、视频、音频节点的参考，请先导出为视频。')
            if row['asset']['kind'] not in adapter.input_kinds:
                raise Rejection('MODEL_INPUT_NOT_SUPPORTED',f'当前接入暂不支持参考「{row["sourceTrace"]["title"]}」的类型，请重新调整参考内容。',violations=[{
                    'path':'/payload/nodeId','code':'MODEL_INPUT_NOT_SUPPORTED','objectId':row['referenceId']}])
            known=profile.model.get('inputKinds')
            if known is not None and transport_kind(kind) not in known:
                raise Rejection('MODEL_INPUT_NOT_SUPPORTED',f'当前模型不支持参考「{row["sourceTrace"]["title"]}」的类型，请更换模型或移除参考。')
        if adapter.validate_content:adapter.validate_content({**self.configuration(profile.model_config_id),'generationSpec':spec},inputs)

    def request_mapping(self,profile,basis):
        adapter=self.adapters[(profile.kind,profile.model['capabilityKey'])]
        return adapter.request_mapping(basis['spec'],basis['inputs']) if adapter.request_mapping else None

    def validate_prompt(self,profile,basis,texts):
        adapter=self.adapters[(profile.kind,profile.model['capabilityKey'])]
        if adapter.validate_prompt:adapter.validate_prompt(basis['spec'],basis['inputs'],texts)

    def credentials(self,snapshot):
        model=snapshot['configuration']['model'];fixed=model.get('settingsBinding')
        if fixed is None:raise ContractError('MODEL_CONFIGURATION_CHANGED','缺少已冻结的模型连接依据。')
        with self.models.store.lock:
            public=self.configuration(fixed['modelConfigId'])
            if (self.binding(public)!=fixed or public['modelName']!=model['modelId'] or public['url']!=model['publicEndpoint']):
                raise ContractError('MODEL_CONFIGURATION_CHANGED','模型或连接已变化，未切换到新连接执行。')
            config=self.models.config(fixed['modelConfigId'])
            if not config['apiKey']:raise ContractError('MODEL_KEY_REQUIRED','该模型连接的密钥不可用。')
            return config

    def execution_current(self,snapshot):
        try:
            fixed=snapshot['configuration']['model']['settingsBinding'];config=self.configuration(fixed['modelConfigId'])
            model=snapshot['configuration']['model']
            return (self.binding(config)==fixed and config['modelName']==model['modelId'] and config['url']==model['publicEndpoint'] and config['hasKey'])
        except (ContractError,KeyError):return False

    def executors(self,extra_profiles=()):
        service=self
        class BoundExecutors(Executors):
            def resolve(self,job,snapshot):
                profile=super().resolve(job,snapshot)
                downloading=(job.get('checkpoint') or {}).get('recovery',{}).get('mode')=='download_outputs'
                if not profile:return None
                if job['kind']!='generation':return profile
                if service.execution_current(snapshot):return profile
                local_state=(job.get('checkpoint') or {}).get('motionGeneration')
                if (snapshot['configuration'].get('spec',{}).get('kind')=='motion' and local_state and
                        any(r['state']!='not_submitted' for r in local_state['rounds']) and
                        'continue_motion' in profile.capabilities['resumeModes']):
                    return profile  # Local proof/frames do not require model credentials.
                if downloading and 'download_outputs' in profile.capabilities['resumeModes']:
                    # Existing files remain recoverable without a model credential;
                    # authenticated remote controls do not become available with it.
                    return replace(profile,capabilities={**profile.capabilities,'cancel':False,'reconcile':False})
                return None
        profiles=[]
        for adapter in self.adapters.values():
            if adapter.execute is None:continue
            def invoke(context,callback):
                if context.mode in {'download_outputs','continue_motion'}:return callback(context,None)
                try:config=self.credentials(context.snapshot)
                except ContractError as error:
                    if context.job()['submission']['state']!='not_submitted':raise ExecutionInterrupted() from None
                    raise ExecutionFailure(error.code,error.message) from None
                return callback(context,config)
            def remote(snapshot,job,callback):
                local=snapshot['configuration']['spec']['kind']=='motion' and (job.get('checkpoint') or {}).get('motionGeneration')
                return callback(snapshot,job,None if local else self.credentials(snapshot))
            profiles.append(Executor(adapter.executor_key,adapter.version,('generation',),adapter.controls,
                lambda context,fn=adapter.execute:invoke(context,fn),
                (lambda context,fn=adapter.resume:invoke(context,fn)) if adapter.resume else None,
                (lambda snapshot,job,fn=adapter.reconcile:remote(snapshot,job,fn)) if adapter.reconcile else None,
                (lambda snapshot,job,fn=adapter.cancel:remote(snapshot,job,fn)) if adapter.cancel else None,
                adapter.recover_download,recover_checkpoint=adapter.recover_checkpoint))
        return BoundExecutors(self.catalog,[*profiles,*extra_profiles])

    def availability(self,kind,spec):
        if spec is None or spec['modelBinding'] is None:return {'available':False,'reason':'not_configured'}
        try:self.resolve(kind,spec)
        except ContractError as error:return {'available':False,'reason':'model_unavailable' if error.code=='MODEL_UNAVAILABLE' else error.code}
        return {'available':True,'reason':None}

    def catalog_for(self,state,node,parameters=None):
        return self.catalog_for_kind(state,node['kind'],node,parameters)

    def catalog_for_kind(self,state,kind,node=None,parameters=None):
        directory=self.models.generation_state();items=[]
        spec=next((s for s in state['generationSpecs'] if node and s['ownerNodeId']==node['id']),None)
        nodes={n['id']:n for n in state['nodes']}
        kinds=[nodes[r['sourceNodeId']]['kind'] for r in state['references'] if spec and r['targetSpecId']==spec['id'] and r['sourceNodeId'] in nodes]
        parameters=parameters if parameters is not None else spec['parameters'] if spec else {}
        model_kinds={a.model_kind or kind for a in self.adapters.values() if a.kind==kind}
        for config in directory['models']:
            # Keep unavailable configurations visible, as before. An explicit
            # adapter mapping lets motion reuse text models without relaxing
            # the model-kind check for the existing four generation types.
            if config['kind'] not in (model_kinds or {kind}):continue
            adapters=[a for a in self.adapters.values() if a.kind==kind
                      and config['kind']==(a.model_kind or kind) and self.compatible(a,config)]
            items.append({'modelConfigId':config['id'],'modelId':config['modelName'],'modelRevision':config['revision'],
                'providerId':config['providerId'],'hasKey':config['hasKey'],'capabilities':[self.describe(a,config,parameters,kinds) for a in adapters]})
        default_kind=next(iter(model_kinds)) if len(model_kinds)==1 else kind
        default_id=directory['defaultModelIds'].get(default_kind)
        return {'nodeId':node['id'] if node else None,'kind':kind,'modelSettingsRevision':directory['revision'],
                'defaultModelConfigId':default_id if any(i['modelConfigId']==default_id for i in items) else None,
                'items':items}
