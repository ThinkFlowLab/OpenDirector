"""Shared OpenAI Chat Completions wire adapter with explicit provider profiles."""
from dataclasses import dataclass
import json
import re

import httpx
from opendirector_contracts import ContractError
from .context_window import CHAT_OUTPUT_TOKENS,reviewed_output_limit


@dataclass(frozen=True)
class Provider:
    id:str
    name:str
    default_url:str
    length_field:str='max_tokens'
    kinds:tuple[str,...]=('text',)
    kind_urls:tuple[tuple[str,str],...]=()

    def url_for(self,kind):
        return dict(self.kind_urls).get(kind,self.default_url)


class ProviderRegistry:
    def __init__(self,providers=()):
        self.providers={}
        for provider in providers:
            if provider.id in self.providers:raise ValueError('Duplicate model provider')
            self.providers[provider.id]=provider

    def get(self,identity):
        if identity not in self.providers:raise ContractError('MODEL_PROVIDER_UNAVAILABLE','该模型服务商尚未接入。')
        return self.providers[identity]

    def describe(self):
        return [{'id':p.id,'name':p.name,'defaultUrl':p.default_url,'kinds':list(p.kinds)} for p in self.providers.values()]


def builtin_providers():
    return ProviderRegistry([Provider('deepseek','DeepSeek','https://api.deepseek.com'),
        Provider('minimax','MiniMax','https://api.minimax.cn/v1','max_completion_tokens',('text','image','video','audio'),
                 (('video','https://api.minimax.cn/v2'),))])


class OpenAIChatAdapter:
    def __init__(self,registry,transport=None):
        self.registry=registry;self.transport=transport

    def client(self):
        # Provider profiles own the service address; clients cannot supply a gateway.
        # Ambient proxy variables must not redirect local services or credentials.
        return httpx.AsyncClient(transport=self.transport,timeout=httpx.Timeout(90,connect=15),follow_redirects=False,trust_env=False)

    def headers(self,config):
        if not config['apiKey']:raise ContractError('MODEL_KEY_REQUIRED','请配置该连接的 API Key。')
        return {'Authorization':'Bearer '+config['apiKey'],'Content-Type':'application/json'}

    def error(self,status):
        code,message={401:('MODEL_AUTH_FAILED','模型鉴权失败，请检查服务商和 API Key。'),
            403:('MODEL_FORBIDDEN','当前账号无权使用该模型或接口。'),
            404:('MODEL_NOT_FOUND','接口或模型不存在；仍可手动填写模型名称。'),
            429:('MODEL_RATE_LIMITED','模型服务限流或额度不足，请稍后检查。')}.get(status,
                ('MODEL_REMOTE_ERROR',f'模型服务拒绝请求（HTTP {status}），请检查模型和账号状态。'))
        return ContractError(code,message)

    async def discover(self,config):
        self.registry.get(config['providerId'])
        try:
            async with self.client() as client:
                async with client.stream('GET',config['url']+'/models',headers=self.headers(config)) as response:
                    if response.status_code!=200:raise self.error(response.status_code)
                    body=bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body)>2*1024*1024:raise ContractError('MODEL_RESPONSE_INVALID','模型列表过大。')
            rows=json.loads(body)['data']
            if not isinstance(rows,list) or len(rows)>2000:raise ValueError()
            found={}
            for row in rows:
                identity=row['id']
                if not isinstance(identity,str) or not identity.strip() or len(identity)>200:raise ValueError()
                found[identity]={'id':identity,'name':row.get('name') if isinstance(row.get('name'),str) else identity}
                kinds=row.get('input_modalities')
                if isinstance(kinds,list) and kinds and all(isinstance(k,str) and k in {'text','image','video','audio'} for k in kinds):
                    found[identity]['inputKinds']=list(dict.fromkeys(kinds))
            return list(found.values())
        except ContractError:raise
        except httpx.TimeoutException:raise ContractError('MODEL_TIMEOUT','模型服务响应超时。') from None
        except httpx.HTTPError:raise ContractError('MODEL_CONNECTION_FAILED','无法连接模型服务，请检查网络或稍后重试。') from None
        except (ValueError,KeyError,TypeError,AttributeError):raise ContractError('MODEL_RESPONSE_INVALID','模型列表格式不符合 OpenAI 兼容约定。') from None

    def remote_error(self,value,config,status=200):
        """Preserve complete provider reasons as plain text, redacting credentials only."""
        fallback=self.error(status) if status!=200 else ContractError('MODEL_REMOTE_ERROR','模型服务返回错误，未生成有效结果。')
        def messages(item):
            if isinstance(item,str):return [item] if item.strip() else []
            if isinstance(item,list):return [text for child in item for text in messages(child)]
            if isinstance(item,dict):
                reasons=[text for key in ['message','detail','msg','reason','status_msg','errors','error','base_resp'] if key in item for text in messages(item[key])]
                if isinstance(item.get('data'),list):
                    reasons.extend(text for row in item['data'] if isinstance(row,dict) and 'error' in row for text in messages(row['error']))
                return reasons
            return []
        parts=messages(value)
        if not parts:return fallback
        message='\n'.join(dict.fromkeys(parts))
        secret=config.get('apiKey','')
        if secret:message=message.replace(secret,'[已隐藏]')
        message=re.sub(r'data:[^\s"\']+','[媒体内容已隐藏]',message,flags=re.I)
        message=re.sub(r'(?i)bearer\s+[^\s"\']+|\bsk-[A-Za-z0-9_-]+','[已隐藏]',message)
        message=re.sub(r'(?i)([?&](?:signature|sig|token|key|api_key|x-amz-signature|x-amz-credential)=)[^&\s"\']+',r'\1[已隐藏]',message)
        message=re.sub(r'(?i)(["\']?(?:api[_-]?key|authorization|access[_-]?token)["\']?\s*[:=]\s*["\']?)[^\s,"\'}]+',r'\1[已隐藏]',message)
        return ContractError(fallback.code,'模型服务：'+message)

    async def stream(self,config,messages,**options):
        resources=getattr(self,'resources',None)
        if resources is None:
            async for frame in self._stream(config,messages,**options):yield frame
        else:
            from ..jobs.resources import CURRENT_CHECK
            # Agent consumes successive stream frames in distinct cancellable
            # tasks. A generator must not reset a ContextVar token in a later
            # consumer task; the caller's request owner is inherited as-is.
            async with resources.async_model(config,check=CURRENT_CHECK.get(),bind_owner=False):
                async for frame in self._stream(config,messages,**options):yield frame

    async def _stream(self,config,messages,*,testing=False,on_response=None,tools=None,output_tokens=None,request_policy=None):
        profile=self.registry.get(config['providerId'])
        # Leave optional sampling/thinking controls unset. They differ by model,
        # including newer models that require thinking; preserve returned fields.
        payload={'model':config['modelName'],'messages':messages,'stream':True,
                 profile.length_field:4096 if testing else CHAT_OUTPUT_TOKENS}
        if output_tokens is not None:
            ceiling=reviewed_output_limit(config) if request_policy is not None else CHAT_OUTPUT_TOKENS
            if isinstance(output_tokens,bool) or not isinstance(output_tokens,int) or not 1<=output_tokens<=ceiling:
                raise ContractError('MODEL_OUTPUT_BUDGET_INVALID','生成输出预算不合法。')
            payload[profile.length_field]=output_tokens
            payload['stream_options']={'include_usage':True}
        if tools:
            payload.update(tools=tools,parallel_tool_calls=False,stream_options={'include_usage':True})
        if request_policy is not None:
            # Only the motion harness supplies a frozen application-owned policy.
            # Other text/assistant calls retain their existing provider defaults.
            if (request_policy.get('thinking') not in {None,'disabled','enabled','adaptive'} or
                    request_policy.get('reasoningEffort') not in {None,'low','medium','high','max'}):
                raise ContractError('MODEL_REQUEST_POLICY_INVALID','模型请求控制参数不合法。')
            if request_policy['thinking'] is not None:payload['thinking']={'type':request_policy['thinking']}
            if request_policy['reasoningEffort'] is not None:payload['reasoning_effort']=request_policy['reasoningEffort']
        try:
            async with self.client() as client:
                # Motion's outer frozen deadline controls the whole request;
                # longer thinking gaps must not hit the ordinary chat timeout.
                stream_options={'timeout':httpx.Timeout(1800,connect=15)} if request_policy is not None else {}
                async with client.stream('POST',config['url']+'/chat/completions',headers=self.headers(config),json=payload,**stream_options) as response:
                    if response.status_code!=200:
                        body=bytearray()
                        async for block in response.aiter_bytes():
                            body.extend(block)
                            if len(body)>2*1024*1024:
                                raise ContractError('MODEL_RESPONSE_INVALID','模型错误响应超过当前读取限制，未截取部分原因冒充完整原因。')
                        try:value=json.loads(body)
                        except (ValueError,UnicodeError):value={'message':body.decode('utf-8',errors='replace')} if 'text/plain' in response.headers.get('content-type','') else {}
                        error=self.remote_error(value,config,response.status_code)
                        # Transient server/timeout responses do not prove non-acceptance.
                        if on_response and response.status_code in {400,401,403,404,413,415,422,429}:
                            raise ContractError('REMOTE_SUBMISSION_REJECTED',error.message)
                        raise error
                    if 'application/json' in response.headers.get('content-type',''):
                        body=bytearray()
                        async for block in response.aiter_bytes():
                            body.extend(block)
                            if len(body)>65536:raise ContractError('MODEL_RESPONSE_INVALID','模型响应格式无效。')
                        try:value=json.loads(body)
                        except (ValueError,UnicodeError):value={}
                        if isinstance(value,dict) and ('error' in value or isinstance(value.get('base_resp'),dict) and value['base_resp'].get('status_code',0)!=0):
                            error=self.remote_error(value,config)
                            raise ContractError('REMOTE_SUBMISSION_REJECTED',error.message) if on_response else error
                        raise ContractError('MODEL_RESPONSE_INVALID','模型未返回约定的流式响应，原结果已保留。')
                    if on_response:on_response()
                    frame=[];size=0;finished=False;total=0
                    async for line in response.aiter_lines():
                        size+=len(line);total+=len(line)
                        if size>2*1024*1024 or total>(64 if request_policy is not None else 8)*1024*1024:raise ContractError('MODEL_RESPONSE_INVALID','模型响应超过当前对话限制。')
                        if line.startswith('data:'):frame.append(line[5:].lstrip())
                        elif not line:
                            data='\n'.join(frame);frame=[];size=0
                            if data=='[DONE]':
                                if not finished:raise ContractError('MODEL_STREAM_INTERRUPTED','模型未返回完成原因，已保留收到的内容。')
                                return
                            if not data:continue
                            value=json.loads(data)
                            if not isinstance(value,dict) or value.get('usage') is not None and not isinstance(value['usage'],dict):raise ValueError()
                            if 'error' in value or isinstance(value.get('base_resp'),dict) and value['base_resp'].get('status_code',0)!=0:
                                raise self.remote_error(value,config)
                            if not isinstance(value.get('choices',[]),list):raise ValueError()
                            for choice in value.get('choices',[]):
                                if choice.get('index',0)!=0:continue
                                delta=choice.get('delta') or {}
                                if not isinstance(delta,dict):raise ValueError()
                                for key in ['content','reasoning_content']:
                                    if delta.get(key) is not None and not isinstance(delta[key],str):raise ValueError()
                                yield {'delta':delta,'finishReason':choice.get('finish_reason') or '', 'usage':value.get('usage') or {}}
                                if choice.get('finish_reason'):finished=True
                            if not value.get('choices') and isinstance(value.get('usage'),dict):
                                yield {'delta':{},'finishReason':'','usage':value['usage']}
                    if not finished:raise ContractError('MODEL_STREAM_INTERRUPTED','连接在回复完成前中断，已保留收到的内容。')
        except ContractError:raise
        except httpx.TimeoutException:raise ContractError('MODEL_TIMEOUT','模型回复超时，已保留收到的内容。') from None
        except httpx.HTTPError:raise ContractError('MODEL_CONNECTION_FAILED','模型连接中断，已保留收到的内容。') from None
        except (ValueError,TypeError,KeyError,AttributeError):raise ContractError('MODEL_RESPONSE_INVALID','模型返回的流式数据格式无效。') from None
