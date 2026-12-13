"""Shared device model configuration. Public values never contain credentials."""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
import json
import time
from uuid import uuid4

from opendirector_contracts import ContractError
from .audio_voices import AudioVoices,DEFAULT_VOICE

SCHEMA='urn:opendirector:contracts:v1:models#/$defs/'
KINDS=('text','image','video','audio')
IMAGE_MODELS=('MiniMax-H3-Image','MiniMax-H3-Image-Highspeed')
VIDEO_MODELS=('MiniMax-H3','MiniMax-H3-Highspeed','MiniMax-H3-Lite','MiniMax-H3-Max')
AUDIO_MODELS=('speech-2.8-hd','speech-2.8-turbo')
BUILTIN_MODELS={('minimax','image'):IMAGE_MODELS,('minimax','video'):VIDEO_MODELS,('minimax','audio'):AUDIO_MODELS}


def fingerprint(value):return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def stamp():return datetime.now(timezone.utc).isoformat()


def discovery_key(config):
    return fingerprint({k:config[k] for k in ['providerId','url','apiKey']})


def default_model_id(state,kind):
    models=[model for model in state['models'] if model['kind']==kind]
    identity=state['defaultModelIds'][kind]
    if any(model['id']==identity for model in models):return identity
    return models[0]['id'] if models else None


def default_model_ids(state):return {kind:default_model_id(state,kind) for kind in KINDS}


class ModelService:
    def __init__(self,store,registry,adapter,catalog):
        self.store=store;self.registry=registry;self.adapter=adapter;self.catalog=catalog;self.voices=AudioVoices(adapter)

    def checked(self,name,value):
        try:return self.catalog.validate(SCHEMA+name,value)
        except ContractError as error:
            # Union validation messages can contain the entire input, including a key.
            if name=='Action':raise ContractError(error.code,'模型操作载荷不符合契约，请检查字段。',error.path) from None
            raise

    def public(self,state,tx):
        from .media_inputs import media_capabilities
        connections={c['id']:c for c in state['connections']}
        value={'contractVersion':1,'revision':state['revision'],'providers':self.registry.describe(),
               'defaultModelIds':default_model_ids(state),'models':[]}
        for model in state['models']:
            c=connections[model['connectionId']]
            usages=tx.execute("SELECT count(*) FROM chats WHERE EXISTS(SELECT 1 FROM json_tree(chats.value) WHERE key='modelId' AND value=?)",(model['id'],)).fetchone()[0]
            verified='verified' if model['kind']=='text' and model['verification']=='passed' else 'unknown'
            media=media_capabilities(dict(c,kind=model['kind'],modelName=model['modelName'],discoveredInputKinds=self.discovered(tx,c).get(model['modelName'])))
            value['models'].append({**{k:model[k] for k in ['id','kind','connectionId','modelName','revision','verification','testedAt']},
                **{k:c[k] for k in ['providerId','url']},'hasKey':bool(c['apiKey']),'usageCount':usages,
                'capabilities':{'chat':verified,'streaming':verified,'toolCalls':'unknown','mediaInputs':media}})
        return self.checked('Catalog',value)

    def listing(self):
        with self.store.transaction() as tx:return self.public(self.store.state(tx),tx)

    def revision(self):
        with self.store.transaction() as tx:
            return self.checked('RevisionResponse',{'contractVersion':1,'revision':self.store.state(tx)['revision']})

    def generation_state(self):
        """Public generation binding facts; no credentials or chat-usage scan."""
        with self.store.transaction() as tx:
            state=self.store.state(tx);connections={c['id']:c for c in state['connections']}
            discovered={c['id']:self.discovered(tx,c) for c in connections.values()}
            return {'revision':state['revision'],'defaultModelIds':default_model_ids(state),'models':[
                {**{k:m[k] for k in ['id','kind','connectionId','modelName','revision']},
                 **{k:connections[m['connectionId']][k] for k in ['providerId','url']},
                 'hasKey':bool(connections[m['connectionId']]['apiKey']),
                 'discoveredInputKinds':discovered[m['connectionId']].get(m['modelName'])} for m in state['models']]}

    def discovered(self,tx,config):
        row=tx.execute('SELECT value FROM model_discovery WHERE connection=?',(discovery_key(config),)).fetchone()
        return json.loads(row[0]) if row else {}

    def resolve(self,state,config):
        provider=self.registry.get(config['providerId'])
        if config['kind'] not in provider.kinds:
            raise ContractError('MODEL_KIND_UNAVAILABLE','该服务商尚未接入所选模型类别。')
        url=provider.url_for(config['kind']);key=''
        previous=next((m for m in state['models'] if m['id']==config['id']),None)
        if config['id'] and not previous:raise ContractError('MODEL_CONFIG_NOT_FOUND','模型配置已删除，请重新选择。')
        if previous and previous['kind']!=config['kind']:
            raise ContractError('MODEL_KIND_MISMATCH','已有模型配置不能更改类别，请在目标类别新增配置。')
        if config['keyAction']=='keep' and previous:
            c=next(c for c in state['connections'] if c['id']==previous['connectionId'])
            if c['providerId']!=provider.id or c['url']!=url:
                raise ContractError('MODEL_KEY_REQUIRED','服务商连接已变化，请重新填写 API Key。')
            key=c['apiKey']
        elif config['keyAction']=='replace':key=config.get('apiKey','').strip()
        if config['keyAction']!='replace' and config.get('apiKey'):
            raise ContractError('INVALID_ARGUMENT','替换密钥时请使用明确的替换动作。')
        name=config['modelName'].strip()
        if any(ord(c)<32 for c in name+key) or any(ord(c)>126 for c in key):raise ContractError('INVALID_ARGUMENT','模型名称或密钥包含无效字符。')
        return {'kind':config['kind'],'providerId':config['providerId'],'url':url,'apiKey':key,'modelName':name}

    def config(self,identity):
        with self.store.transaction() as tx:
            state=self.store.state(tx)
            model=next((m for m in state['models'] if m['id']==identity),None)
            if not model:raise ContractError('MODEL_CONFIG_NOT_FOUND','模型配置已删除，请重新选择。')
            c=next(c for c in state['connections'] if c['id']==model['connectionId'])
            if c['url']!=self.registry.get(c['providerId']).url_for(model['kind']):
                raise ContractError('MODEL_CONFIGURATION_CHANGED','模型连接不符合当前服务商设置，请重新填写密钥并保存。')
            return {**c,'kind':model['kind'],'modelName':model['modelName'],'modelRevision':model['revision'],
                    'discoveredInputKinds':self.discovered(tx,c).get(model['modelName'])}

    def operation(self,identity):
        with self.store.transaction() as tx:
            self.store.state(tx)
            row=tx.execute('SELECT receipt FROM operations WHERE id=?',(identity,)).fetchone()
            return json.loads(row[0]) if row else None

    async def action(self,value):
        self.checked('Action',value);action=value['action']
        if action=='operation':
            return self.checked('OperationResponse',{'contractVersion':1,'action':action,'operationId':value['operationId'],
                                                    'receipt':self.operation(value['operationId'])})
        if action in {'save','delete','default'}:return self.mutate(value)
        if action=='voices':
            config=self.config(value['id']);rows=await self.voices.query(config)
            if self.config(value['id'])!=config:
                raise ContractError('MODEL_CONFIGURATION_CHANGED','音频模型配置已变化，请重新查询音色。')
            return self.checked('VoicesResponse',{'contractVersion':1,'action':'voices','modelConfigId':value['id'],
                'modelRevision':config['modelRevision'],'voices':rows,
                'defaultVoiceId':DEFAULT_VOICE if any(row['id']==DEFAULT_VOICE for row in rows) else None})
        if action=='test' and value['config']['kind']!='text':
            raise ContractError('MODEL_TEST_UNAVAILABLE','该类别不提供连接测试，请通过正式生成验证。')
        with self.store.transaction() as tx:config=self.resolve(self.store.state(tx),value['config'])
        if action=='discover':
            builtin=BUILTIN_MODELS.get((config['providerId'],config['kind']))
            if builtin is not None:rows=[{'id':name,'name':name} for name in builtin]
            else:
                rows=await self.adapter.discover(config)
                with self.store.transaction() as tx:
                    tx.execute('INSERT OR REPLACE INTO model_discovery VALUES(?,?)',(discovery_key(config),
                        json.dumps({row['id']:row['inputKinds'] for row in rows if 'inputKinds' in row})))
            return self.checked('DiscoveryResponse',{'contractVersion':1,'action':action,
                'kind':config['kind'],'source':'builtin' if builtin is not None else 'remote',
                'models':[{k:row[k] for k in ['id','name']} for row in rows]})
        if not config['modelName']:raise ContractError('INVALID_ARGUMENT','请选择或填写实际模型名称。')
        state='passed';message='连接成功，已验证该模型的对话调用。';text='';reason=''
        try:
            async for frame in self.adapter.stream(config,[{'role':'user','content':'Reply with OK only.'}],testing=True):
                text+=frame['delta'].get('content') or '';reason=frame['finishReason'] or reason
            if not text.strip() or reason!='stop':raise ContractError('MODEL_TEST_INCOMPLETE','模型未完整返回正文，连接尚未验证通过。')
        except ContractError as error:state='failed';message=error.message
        token=str(uuid4());now=time.time()
        with self.store.transaction() as tx:
            tx.execute('DELETE FROM tests WHERE at<?',(now-900,))
            tx.execute('INSERT INTO tests VALUES(?,?,?,?)',(token,fingerprint(config),state,now))
        return self.checked('TestResponse',{'contractVersion':1,'action':action,'kind':'text','token':token,'state':state,'testedAt':stamp(),'message':message})

    def mutate(self,value):
        operation=value['operationId'];digest=fingerprint(value);action=value['action']
        with self.store.transaction() as tx:
            state=self.store.state(tx)
            old=tx.execute('SELECT fingerprint,receipt FROM operations WHERE id=?',(operation,)).fetchone()
            if old:
                if old[0]!=digest:raise ContractError('OPERATION_ID_REUSED','该操作身份已用于不同的模型配置，请核对原操作。')
                return json.loads(old[1])
            if value['expectedRevision']!=state['revision']:raise ContractError('VERSION_CONFLICT','模型设置已变化，请重新读取；当前填写内容仍可保留。')
            if action=='save':
                config=self.resolve(state,value['config'])
                if config['kind']!='text' and value['testToken']:
                    raise ContractError('MODEL_TEST_UNAVAILABLE','媒体模型配置不接受连接测试凭据。')
                if not config['modelName']:raise ContractError('INVALID_ARGUMENT','请选择或填写实际模型名称。')
                old_model=next((m for m in state['models'] if m['id']==value['config']['id']),None)
                old_config=None
                if old_model:
                    old_config={**next(c for c in state['connections'] if c['id']==old_model['connectionId']),
                                'kind':old_model['kind'],'modelName':old_model['modelName']};old_config.pop('id')
                connection=next((c for c in state['connections'] if all(c[k]==config[k] for k in ['providerId','url','apiKey'])),None)
                if connection is None:
                    connection={'id':str(uuid4()),**{k:config[k] for k in ['providerId','url','apiKey']}}
                    state['connections'].append(connection)
                model={'id':old_model['id'] if old_model else str(uuid4()),'kind':config['kind'],'connectionId':connection['id'],'modelName':config['modelName'],
                       'revision':old_model['revision']+1 if old_model else 1,'verification':'untested','testedAt':None}
                if old_model and old_config==config:model.update(verification=old_model['verification'],testedAt=old_model['testedAt'])
                if value['testToken']:
                    test=tx.execute('SELECT fingerprint,state,at FROM tests WHERE id=?',(value['testToken'],)).fetchone()
                    if test and test[0]==fingerprint(config) and time.time()-test[2]<900:
                        model.update(verification=test[1],testedAt=datetime.fromtimestamp(test[2],timezone.utc).isoformat())
                if old_model:state['models']=[model if m['id']==model['id'] else m for m in state['models']]
                else:state['models'].append(model)
            else:
                model=next((m for m in state['models'] if m['id']==value['id']),None)
                if not model:raise ContractError('MODEL_CONFIG_NOT_FOUND','模型配置已删除。')
                if action=='default':state['defaultModelIds'][model['kind']]=value['id']
                else:
                    state['models']=[m for m in state['models'] if m['id']!=value['id']]
                    if state['defaultModelIds'][model['kind']]==value['id']:state['defaultModelIds'][model['kind']]=None
            state['defaultModelIds']=default_model_ids(state)
            used={m['connectionId'] for m in state['models']}
            state['connections']=[c for c in state['connections'] if c['id'] in used]
            state['revision']+=1;self.store.save(tx,state)
            result=self.checked('MutationResponse',{'contractVersion':1,'action':action,'operationId':operation,'catalog':self.public(state,tx)})
            tx.execute('INSERT INTO operations VALUES(?,?,?)',(operation,digest,json.dumps(result,ensure_ascii=False)))
            return deepcopy(result)
