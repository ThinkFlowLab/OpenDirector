"""MiniMax synchronous images; durable download receipts never resubmit generation."""
import asyncio
import base64
from copy import deepcopy
import ipaddress
import json
from tempfile import TemporaryFile
from urllib.parse import urlsplit,urljoin

import httpx
from opendirector_contracts import ContractError
from ...kernel.commands import Rejection
from ..jobs.executors import ExecutionFailure
from ..jobs.resources import download_stage
from .generation import GenerationAdapter
from .output_sizing import rules as size_rules

MIB=1024**2
PARAMETERS='urn:opendirector:contracts:v1:models#/$defs/ImageParameters'
SCHEMA_KEY='minimax.image.parameters.v1'
DEFAULTS={'mode':'text_to_image','aspect_ratio':'auto','area':'1K','size':'auto','n':1,
    'output_format':'jpeg','output_compression':95,'aigc_watermark':False,
    'response_format':'url','stream':False,'prompt_enhanced':True}
KNOWN={'MiniMax-H3-Image','MiniMax-H3-Image-Highspeed'}


def prompt(spec,inputs,texts):
    labels={};index=0
    for row in inputs:
        if row['asset']['kind']=='image':
            index+=1;labels[row['referenceId']]=f'图{index}'
        else:labels[row['referenceId']]=f'【文字参考：{row["sourceTrace"]["title"]}】'
    body=''.join(part['text'] if part['type']=='text' else labels[part['referenceId']] for part in spec['promptParts'])
    for row in inputs:
        if row['asset']['kind']=='text':body+='\n\n'+labels[row['referenceId']]+'\n'+texts[row['asset']['assetId']]
    return body.strip()


def validate_prompt(spec,inputs,texts):
    body=prompt(spec,inputs,texts)
    if not body:raise Rejection('INPUT_NOT_READY','请填写图片生成提示词或添加有内容的文字参考。')
    if len(body)>32000:raise Rejection('MODEL_INPUT_TOO_LARGE','图片提示词与文字参考合计超过 32000 个字符，请调整输入。')


def validate_content(config,inputs):
    spec=config['generationSpec'];mode=spec['parameters']['mode'];pictures=[i for i in inputs if i['asset']['kind']=='image']
    if mode=='text_to_image' and pictures:
        raise Rejection('MODEL_INPUT_NOT_SUPPORTED','文生图不接受图片参考，请选择“图片编辑”或调整参考内容。')
    if mode=='image_edit' and not pictures:
        raise Rejection('INPUT_NOT_READY','图片编辑需要图片参考，请添加图片参考或选择“文生图”。')
    known=config['modelName'] in KNOWN
    if known and len(pictures)>16:raise Rejection('MODEL_INPUT_TOO_LARGE','图片编辑最多接受 16 张参考图片，请调整参考内容。')
    size=0
    for row in inputs:
        meta=row['metadata'];name=row['sourceTrace']['title'];kind=row['asset']['kind']
        if kind=='text':
            if meta['sizeBytes']>2*MIB:raise Rejection('MODEL_INPUT_TOO_LARGE',f'文字参考「{name}」过大，请调整参考内容。')
            size+=meta['sizeBytes'];continue
        if meta['mimeType'] not in {'image/jpeg','image/png','image/webp'}:
            raise Rejection('MODEL_INPUT_FORMAT_UNSUPPORTED',f'当前接入不能提交参考「{name}」的图片格式，请调整参考内容。')
        if known and (not 128<=meta['width']<=8192 or not 128<=meta['height']<=8192 or
                      max(meta['width'],meta['height'])>4*min(meta['width'],meta['height'])):
            raise Rejection('MODEL_INPUT_NOT_SUPPORTED',f'参考「{name}」不符合图片编辑的尺寸限制（128～8192 像素，长短边比不超过 4:1），请调整参考内容。')
        size+=((meta['sizeBytes']+2)//3)*4+256
    # This adapter submits JSON data URIs; no implicit compression or file-upload fallback.
    if size>64*MIB-256*1024:raise Rejection('MODEL_INPUT_TOO_LARGE','参考内容超过当前图片接入的请求大小限制，请调整参考内容。')


def payload(context,connection):
    snapshot=context.snapshot;spec=snapshot['configuration']['spec'];inputs=snapshot['resolvedInputs'];texts={};images=[]
    for row in inputs:
        context.check_stop();source=context.coordinator.publication.open_content(context.project_id,row['asset']['assetId'])
        try:
            if source.fingerprint!=row['asset']['fingerprint'] or source.metadata!=row['metadata']:
                raise ExecutionFailure('INPUT_CHANGED','固定参考内容已变化，未提交图片生成。')
            raw=source.handle.read(row['metadata']['sizeBytes']+1)
            if len(raw)!=row['metadata']['sizeBytes']:raise ExecutionFailure('INPUT_CHANGED','固定参考文件不完整。')
        finally:source.close()
        if row['asset']['kind']=='text':texts[row['asset']['assetId']]=raw.decode('utf-8-sig')
        else:images.append({'image_url':'data:'+row['metadata']['mimeType']+';base64,'+base64.b64encode(raw).decode('ascii')})
    validate_prompt(spec,inputs,texts)
    params=spec['parameters'];result={k:deepcopy(params[k]) for k in ['aspect_ratio','area','size','n','output_format',
        'output_compression','aigc_watermark','response_format','stream']}
    result.update(model=connection['modelName'],prompt=prompt(spec,inputs,texts))
    if params['mode']=='image_edit':result['images']=images
    else:result['disable_prompt_enhanced']=not params['prompt_enhanced']
    if len(json.dumps(result,ensure_ascii=False).encode())>64*MIB:
        raise ExecutionFailure('MODEL_INPUT_TOO_LARGE','图片生成请求超过当前接入限制。')
    return result


def download_url(value):
    if not isinstance(value,str):raise ExecutionFailure('MODEL_RESPONSE_INVALID','服务商没有返回有效的图片下载地址。')
    try:
        parsed=urlsplit(value)
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in {None,443}:
            raise ValueError()
        if parsed.hostname=='localhost' or parsed.hostname.endswith(('.localhost','.local')):raise ValueError()
        try:address=ipaddress.ip_address(parsed.hostname)
        except ValueError:address=None
        if address and not address.is_global:raise ValueError()
    except ValueError:raise ExecutionFailure('MODEL_RESPONSE_INVALID','服务商返回的图片下载地址无效。') from None
    return value


class ImageExecution:
    def __init__(self,models,coordinator):self.models,self.coordinator=models,coordinator

    def recover_download(self,job,snapshot):
        path=self.coordinator.outputs.directory(job['projectId']).parent/'image-responses'/(job['id']+'.json')
        if not path.exists():return False
        with self.coordinator.outputs.files.read(path) as handle:raw=handle.read(2*MIB+1)
        try:
            value=json.loads(raw)
            if len(raw)>2*MIB or value['jobId']!=job['id'] or value['inputFingerprint']!=snapshot['inputFingerprint']:raise ValueError()
            download_url(value['url'])
        except (ValueError,KeyError,TypeError,ExecutionFailure):raise ContractError('OUTPUT_RECOVERY_FAILED','图片下载依据需要核对。') from None
        return True

    def path(self,context):
        directory=context.coordinator.outputs.directory(context.project_id).parent/'image-responses'
        context.coordinator.outputs.files.directory(directory)
        return directory/(context.job_id+'.json')

    def read(self,context):
        with context.coordinator.outputs.files.read(self.path(context)) as handle:raw=handle.read(2*MIB+1)
        try:
            value=json.loads(raw)
            if len(raw)>2*MIB or value['jobId']!=context.job_id or value['inputFingerprint']!=context.snapshot['inputFingerprint']:
                raise ValueError()
            download_url(value['url'])
        except (ValueError,KeyError,TypeError):raise ExecutionFailure('MODEL_RESPONSE_INVALID','图片下载依据不符合原任务，未重新生成。') from None
        return value

    @download_stage
    def download(self,context):
        receipt=self.read(context);url=receipt['url'];context.download_ready();context.check_stop()
        try:
            with httpx.Client(transport=self.models.adapter.transport,timeout=httpx.Timeout(660,connect=20),
                              trust_env=False,follow_redirects=False) as client:
                for hop in range(4):
                    with client.stream('GET',url) as response:
                        if response.is_redirect:
                            if hop==3:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','图片下载重定向过多，可在任务面板继续下载；不会重新生成。')
                            url=download_url(urljoin(url,response.headers.get('location','')));continue
                        if response.status_code!=200:
                            response.read()
                            try:value=response.json()
                            except ValueError:value={'message':response.text} if 'text/plain' in response.headers.get('content-type','') else {}
                            reason=self.models.adapter.remote_error(value,{},response.status_code).message
                            raise ExecutionFailure('MODEL_DOWNLOAD_FAILED',reason+'\n图片已生成，可在任务面板继续下载；不会重新生成。')
                        with TemporaryFile() as content:
                            size=0
                            for chunk in response.iter_bytes():
                                context.check_stop();size+=len(chunk)
                                if size>128*MIB:raise ExecutionFailure('MODEL_OUTPUT_TOO_LARGE','图片下载超过当前接入的文件大小限制。')
                                content.write(chunk)
                            if not size:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','图片下载内容为空，可继续下载；不会重新生成。')
                            content.seek(0);context.check_stop();context.output(0,'image',content)
                        context.coordinator.outputs.files.remove(self.path(context));return
        except (httpx.HTTPError,OSError):
            raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','图片下载中断，可在任务面板继续下载；不会重新生成。') from None

    def execute(self,context,connection):
        if context.mode=='download_outputs':return self.download(context)
        body=payload(context,connection);mode=context.snapshot['configuration']['spec']['parameters']['mode']
        endpoint=connection['url']+'/images/'+('edits' if mode=='image_edit' else 'generations')
        async def generate():
            context.check_stop();context.report('generating');context.submission('submitting')
            async with httpx.AsyncClient(transport=self.models.adapter.transport,timeout=httpx.Timeout(660,connect=20),
                                         trust_env=False,follow_redirects=False) as client:
                async with client.stream('POST',endpoint,headers=self.models.adapter.headers(connection),json=body) as response:
                    raw=bytearray()
                    async for chunk in response.aiter_bytes():
                        context.check_stop();raw.extend(chunk)
                        if len(raw)>2*MIB:raise ExecutionFailure('MODEL_RESPONSE_INVALID','图片服务返回的数据超过当前接入限制。')
                    try:value=json.loads(raw)
                    except (ValueError,UnicodeError):value={'message':raw.decode('utf-8',errors='replace')} if 'text/plain' in response.headers.get('content-type','') else {}
                    if response.status_code!=200:
                        error=self.models.adapter.remote_error(value,connection,response.status_code)
                        code='REMOTE_SUBMISSION_REJECTED' if response.status_code in {400,401,402,403,404,413,415,422,429} else error.code
                        raise ExecutionFailure(code,error.message)
                    # HTTP 200 may still contain a business error or a failed output item.
                    if isinstance(value,dict) and ('error' in value or isinstance(value.get('base_resp'),dict) and value['base_resp'].get('status_code',0)!=0):
                        raise ExecutionFailure('REMOTE_SUBMISSION_REJECTED',self.models.adapter.remote_error(value,connection).message)
                    context.submission('accepted')
                    rows=value.get('data') if isinstance(value,dict) else None
                    if not isinstance(rows,list) or len(rows)!=1 or not isinstance(rows[0],dict):
                        raise ExecutionFailure('MODEL_RESPONSE_INVALID','图片服务未返回约定的一张图片，原结果已保留。')
                    row=rows[0]
                    if 'error' in row:raise ExecutionFailure('MODEL_REMOTE_ERROR',self.models.adapter.remote_error(row,connection).message)
                    url=download_url(row.get('url'))
                    receipt={'jobId':context.job_id,'inputFingerprint':context.snapshot['inputFingerprint'],'url':url}
                    context.check_stop();context.coordinator.outputs.files.write_once(self.path(context),json.dumps(receipt).encode())
                    context.download_ready()
        try:
            from ..jobs.resources import model_scope
            with model_scope(context,connection):asyncio.run(generate())
        except httpx.TimeoutException:raise ExecutionFailure('MODEL_TIMEOUT','图片服务响应超时，原请求结果尚未确认；不会自动重新生成。') from None
        except httpx.HTTPError:raise ExecutionFailure('MODEL_CONNECTION_FAILED','图片服务连接中断，原请求结果尚未确认；不会自动重新生成。') from None
        except ContractError as error:raise ExecutionFailure(error.code,error.message) from None
        self.download(context)


def image_adapters(models,coordinator):
    execution=ImageExecution(models,coordinator)
    return (GenerationAdapter('minimax.image','image','minimax','minimax-images','1.0','minimax.image',lambda config:True,
        input_kinds=('text','image'),parameter_schema_key=SCHEMA_KEY,parameter_schema_ref=PARAMETERS,defaults=DEFAULTS,
        validate_content=validate_content,validate_prompt=validate_prompt,execute=execution.execute,resume=execution.execute,recover_download=execution.recover_download,
        output_sizing=lambda:size_rules('image'),controls={'cancel':False,'reconcile':False,'resumeModes':['download_outputs']}),)
