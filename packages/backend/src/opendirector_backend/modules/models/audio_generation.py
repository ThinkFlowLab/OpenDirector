"""MiniMax synchronous speech, frozen text and durable URL-download recovery."""
import asyncio
from copy import deepcopy
import json
import math
from tempfile import TemporaryFile
from time import time
from urllib.parse import urljoin

import httpx
from opendirector_contracts import ContractError
from ...kernel.commands import Rejection
from ..jobs.executors import ExecutionFailure
from .audio_voices import DEFAULT_VOICE
from ..jobs.resources import download_stage
from .generation import GenerationAdapter
from .image_generation import download_url as checked_download_url

MIB=1024**2
PARAMETERS='urn:opendirector:contracts:v1:models#/$defs/AudioParameters'
SCHEMA_KEY='minimax.audio.parameters.v1'
DEFAULTS={'voice_id':DEFAULT_VOICE,'speed':1,'vol':1,'pitch':0,'sample_rate':32000,
          'bitrate':128000,'format':'mp3','channel':1,'stream':False,'output_format':'url','subtitle_enable':False}


def prompt(spec,inputs,texts):
    refs={row['referenceId']:texts[row['asset']['assetId']] for row in inputs}
    mentioned={p['referenceId'] for p in spec['promptParts'] if p['type']=='reference'}
    body=''.join(p['text'] if p['type']=='text' else refs[p['referenceId']] for p in spec['promptParts'])
    for row in inputs:
        if row['referenceId'] not in mentioned:
            text=refs[row['referenceId']]
            body+=('\n' if body and not body.endswith('\n') else '')+text
    return body


def validate_prompt(spec,inputs,texts):
    body=prompt(spec,inputs,texts)
    if not body.strip():raise Rejection('INPUT_NOT_READY','请填写待朗读正文或添加有内容的文字参考。')
    if len(body)>3000:raise Rejection('MODEL_INPUT_TOO_LARGE','待朗读正文与文字参考展开后超过 3000 个字符，请调整输入。')


def validate_content(config,inputs):
    for row in inputs:
        if row['asset']['kind']!='text':
            raise Rejection('MODEL_INPUT_NOT_SUPPORTED',f'当前语音接入不支持参考「{row["sourceTrace"]["title"]}」的类型，请重新调整参考内容。')
        if row['metadata']['sizeBytes']>2*MIB:
            raise Rejection('MODEL_INPUT_TOO_LARGE','文字参考超过当前读取限制，请重新调整参考内容。')


def payload(context,connection):
    spec=context.snapshot['configuration']['spec'];inputs=context.snapshot['resolvedInputs'];texts={}
    validate_content(connection,inputs)
    for row in inputs:
        context.check_stop();source=context.coordinator.publication.open_content(context.project_id,row['asset']['assetId'])
        try:
            if source.fingerprint!=row['asset']['fingerprint'] or source.metadata!=row['metadata']:
                raise ExecutionFailure('INPUT_CHANGED','固定文字参考已变化，未提交语音生成。')
            raw=source.handle.read(row['metadata']['sizeBytes']+1)
            if len(raw)!=row['metadata']['sizeBytes']:raise ExecutionFailure('INPUT_CHANGED','固定文字参考不完整。')
            texts[row['asset']['assetId']]=raw.decode('utf-8-sig')
        except UnicodeError:raise ExecutionFailure('REFERENCE_UNAVAILABLE','文字参考不是有效的 UTF-8 内容。') from None
        finally:source.close()
    validate_prompt(spec,inputs,texts);p=spec['parameters']
    return {'model':connection['modelName'],'text':prompt(spec,inputs,texts),'stream':False,'output_format':'url',
        'voice_setting':{k:p[k] for k in ['voice_id','speed','vol','pitch']},
        'audio_setting':{k:p[k] for k in ['sample_rate','bitrate','format','channel']},'subtitle_enable':False}


def download_url(value):
    try:return checked_download_url(value)
    except ExecutionFailure:raise ExecutionFailure('MODEL_RESPONSE_INVALID','服务商未返回有效的音频下载地址。') from None


class AudioExecution:
    def __init__(self,models,coordinator):self.models,self.coordinator=models,coordinator

    def receipt_path(self,project_id,job_id):
        return self.coordinator.outputs.directory(project_id).parent/'audio-responses'/(job_id+'.json')

    def read_receipt(self,path,job_id,fingerprint):
        with self.coordinator.outputs.files.read(path) as handle:raw=handle.read(2*MIB+1)
        try:
            value=json.loads(raw)
            if len(raw)>2*MIB or value['jobId']!=job_id or value['inputFingerprint']!=fingerprint:raise ValueError()
            expiry=value['expiresAt']
            if isinstance(expiry,bool) or not isinstance(expiry,(float,int)) or not math.isfinite(expiry) or expiry<=0:raise ValueError()
            download_url(value['url'])
        except (ValueError,KeyError,TypeError):raise ExecutionFailure('OUTPUT_RECOVERY_FAILED','音频下载依据不符合原任务，未重新生成。') from None
        return value

    def recover_download(self,job,snapshot):
        path=self.receipt_path(job['projectId'],job['id'])
        if not path.exists():return False
        self.read_receipt(path,job['id'],snapshot['inputFingerprint']);return True

    @download_stage
    def download(self,context):
        path=self.receipt_path(context.project_id,context.job_id)
        receipt=self.read_receipt(path,context.job_id,context.snapshot['inputFingerprint'])
        context.download_ready();context.check_stop()
        if time()>=receipt['expiresAt']:
            raise ExecutionFailure('MODEL_DOWNLOAD_EXPIRED','音频下载地址已超过官方 24 小时有效期，无法继续下载；不会自动重新生成。')
        url=receipt['url']
        try:
            with httpx.Client(transport=self.models.adapter.transport,timeout=httpx.Timeout(180,connect=20),trust_env=False,follow_redirects=False) as client:
                for hop in range(4):
                    with client.stream('GET',url) as response:
                        if response.is_redirect:
                            if hop==3:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','音频下载重定向过多，可继续下载；不会重新生成。')
                            url=download_url(urljoin(url,response.headers.get('location','')));continue
                        if response.status_code!=200:
                            raw=response.read()
                            try:value=json.loads(raw)
                            except (ValueError,UnicodeError):value={'message':response.text} if 'text/plain' in response.headers.get('content-type','') else {}
                            reason=self.models.adapter.remote_error(value,{},response.status_code).message
                            raise ExecutionFailure('MODEL_DOWNLOAD_FAILED',reason+'\n音频已生成，可在任务面板继续下载；不会重新生成。')
                        with TemporaryFile() as content:
                            size=0
                            for chunk in response.iter_bytes():
                                context.check_stop();size+=len(chunk)
                                if size>128*MIB:raise ExecutionFailure('MODEL_OUTPUT_TOO_LARGE','音频下载超过当前文件大小限制。')
                                content.write(chunk)
                            if not size:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','音频下载内容为空，可继续下载；不会重新生成。')
                            content.seek(0);context.check_stop();context.output(0,'audio',content)
                        context.coordinator.outputs.files.remove(path);return
        except (httpx.HTTPError,OSError):raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','音频下载中断，可继续下载；不会重新生成。') from None

    def execute(self,context,connection):
        if context.mode=='download_outputs':return self.download(context)
        body=payload(context,connection)
        async def generate():
            voices=await self.models.voices.query(connection)
            if not any(row['id']==body['voice_setting']['voice_id'] for row in voices):
                raise ExecutionFailure('MODEL_VOICE_UNAVAILABLE','所选音色不在当前服务可用的系统音色中，请重新选择音色。')
            context.check_stop();context.report('generating');context.submission('submitting')
            async with httpx.AsyncClient(transport=self.models.adapter.transport,timeout=httpx.Timeout(660,connect=20),trust_env=False,follow_redirects=False) as client:
                async with client.stream('POST',connection['url']+'/t2a_v2',headers=self.models.adapter.headers(connection),json=body) as response:
                    raw=bytearray()
                    async for chunk in response.aiter_bytes():
                        context.check_stop();raw.extend(chunk)
                        if len(raw)>2*MIB:raise ExecutionFailure('MODEL_RESPONSE_INVALID','语音服务响应超过当前读取限制，未截取部分内容冒充完整结果。')
                    try:value=json.loads(raw)
                    except (ValueError,UnicodeError):
                        if response.status_code==200:raise ExecutionFailure('MODEL_RESPONSE_INVALID','语音服务响应格式无效，原请求结果尚未确认。') from None
                        value={'message':raw.decode('utf-8',errors='replace')} if 'text/plain' in response.headers.get('content-type','') else {}
                    if response.status_code!=200:
                        reason=self.models.adapter.remote_error(value,connection,response.status_code).message
                        code='REMOTE_SUBMISSION_REJECTED' if response.status_code in {400,401,403,404,413,415,422,429} else 'MODEL_REMOTE_ERROR'
                        raise ExecutionFailure(code,reason)
                    if not isinstance(value,dict):raise ExecutionFailure('MODEL_RESPONSE_INVALID','语音服务响应格式无效。')
                    base=value.get('base_resp')
                    if 'error' in value or isinstance(base,dict) and base.get('status_code',0)!=0:
                        raise ExecutionFailure('REMOTE_SUBMISSION_REJECTED',self.models.adapter.remote_error(value,connection).message)
                    context.submission('accepted');data=value.get('data')
                    if not isinstance(base,dict) or base.get('status_code')!=0 or not isinstance(data,dict) or data.get('status')!=2:
                        raise ExecutionFailure('MODEL_RESPONSE_INVALID','语音服务未返回完整音频，原结果已保留。')
                    url=download_url(data.get('audio'))
                    trace=value.get('trace_id');receipt={'jobId':context.job_id,'inputFingerprint':context.snapshot['inputFingerprint'],
                        'url':url,'expiresAt':time()+24*60*60,'traceId':trace if isinstance(trace,str) and len(trace)<=200 else None}
                    path=self.receipt_path(context.project_id,context.job_id);context.coordinator.outputs.files.directory(path.parent)
                    context.check_stop();context.coordinator.outputs.files.write_once(path,json.dumps(receipt).encode());context.download_ready()
        try:
            from ..jobs.resources import model_scope
            with model_scope(context,connection):asyncio.run(generate())
        except httpx.TimeoutException:raise ExecutionFailure('MODEL_TIMEOUT','语音服务响应超时，原请求结果尚未确认；不会自动重新生成。') from None
        except httpx.HTTPError:raise ExecutionFailure('MODEL_CONNECTION_FAILED','语音服务连接中断，原请求结果尚未确认；不会自动重新生成。') from None
        except ContractError as error:raise ExecutionFailure(error.code,error.message) from None
        self.download(context)


def audio_adapters(models,coordinator):
    execution=AudioExecution(models,coordinator)
    return (GenerationAdapter('minimax.audio','audio','minimax','minimax-speech','1.0','minimax.audio',lambda config:True,
        input_kinds=('text',),parameter_schema_key=SCHEMA_KEY,parameter_schema_ref=PARAMETERS,defaults=deepcopy(DEFAULTS),
        validate_content=validate_content,validate_prompt=validate_prompt,execute=execution.execute,resume=execution.execute,
        recover_download=execution.recover_download,controls={'cancel':False,'reconcile':False,'resumeModes':['download_outputs']}),)
