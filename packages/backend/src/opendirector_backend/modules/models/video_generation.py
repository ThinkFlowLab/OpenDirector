"""MiniMax V2 videos: file references, durable original task identity and recovery."""
from copy import deepcopy
from fractions import Fraction
import json
import re
from tempfile import TemporaryFile
import time
from urllib.parse import quote,urljoin

import httpx
from opendirector_contracts import ContractError
from ...kernel.commands import Rejection
from ..jobs.executors import ExecutionFailure
from ..jobs.resources import download_stage
from .generation import GenerationAdapter
from .output_sizing import rules as size_rules
from .image_generation import download_url as media_download_url

MIB=1024**2
PARAMETERS='urn:opendirector:contracts:v1:models#/$defs/VideoParameters'
SCHEMA_KEY='minimax.video.parameters.v1'
RATIOS=['21:9','16:9','4:3','1:1','3:4','9:16']
MODELS={'MiniMax-H3':(['768P','2K'],4),'MiniMax-H3-Highspeed':(['480P','768P'],4),
        'MiniMax-H3-Lite':(['480P','768P'],4),'MiniMax-H3-Max':(['480P','768P'],5)}
DEFAULTS={'mode':'reference','ratio':'16:9','resolution':'768P','duration':5,
          'aigc_watermark':False,'response_format':'task','prompt_expansion_mode':'balanced'}


def parameter_description(config,parameters,kinds,schema):
    resolutions,minimum=MODELS.get(config['modelName'],(['480P','768P','2K'],4))
    requested=parameters.get('mode')
    mode=requested if isinstance(requested,str) and requested in {'frames','reference'} else 'reference'
    ratios=['adaptive'] if mode=='frames' else (['adaptive',*RATIOS] if
        any(k!='text' for k in kinds) and config['modelName']!='MiniMax-H3-Lite' else RATIOS)
    schema['properties']['resolution']['enum']=resolutions
    schema['properties']['duration'].update(minimum=minimum)
    schema['properties']['ratio']['enum']=ratios
    defaults={**DEFAULTS,'mode':mode if mode in {'frames','reference'} else 'reference','ratio':ratios[0] if 'adaptive' in ratios else '16:9'}
    return schema,defaults


def validate_parameters(config,spec):
    p=spec['parameters'];resolutions,minimum=MODELS.get(config['modelName'],(['480P','768P','2K'],4))
    if p['resolution'] not in resolutions or p['duration']<minimum or p['mode']=='frames' and p['ratio']!='adaptive':
        raise Rejection('INVALID_PARAMETERS','所选视频型号、模式与比例／分辨率／时长不匹配，请调整参数。')


def mapping(spec,inputs):
    media=[r for r in inputs if r['asset']['kind']!='text']
    roles={r['referenceId']:(('first_frame' if i==0 else 'last_frame') if spec['parameters']['mode']=='frames' else 'reference_'+r['asset']['kind']) for i,r in enumerate(media)}
    route='frames' if spec['parameters']['mode']=='frames' else 'reference' if media else 'text'
    return route,roles


def request_mapping(spec,inputs):
    route,roles=mapping(spec,inputs)
    return {'ruleVersion':'minimax.video.routing.v1','route':route,'referenceRoles':[{'referenceId':key,'role':value} for key,value in roles.items()]}


def prompt(spec,inputs,texts):
    counts={};labels={}
    for r in inputs:
        kind=r['asset']['kind'];counts[kind]=counts.get(kind,0)+1
        labels[r['referenceId']]=('图片' if kind=='image' else '视频' if kind=='video' else '音频')+str(counts[kind]) if kind!='text' else '【文字参考：'+r['sourceTrace']['title']+'】'
    body=''.join(p['text'] if p['type']=='text' else labels[p['referenceId']] for p in spec['promptParts'])
    for r in inputs:
        if r['asset']['kind']=='text':body+='\n\n'+labels[r['referenceId']]+'\n'+texts[r['asset']['assetId']]
    return body.strip()


def validate_prompt(spec,inputs,texts):
    body=prompt(spec,inputs,texts)
    if not body:raise Rejection('INPUT_NOT_READY','请填写视频生成提示词或添加有内容的文字参考。')
    if len(body)>7000:raise Rejection('MODEL_INPUT_TOO_LARGE','视频提示词与文字参考合计超过 7000 字符，请调整输入。')


def validate_content(config,inputs):
    spec=config['generationSpec'];p=spec['parameters'];counts={k:0 for k in ['image','video','audio']};durations={'video':0,'audio':0}
    for r in inputs:
        kind=r['asset']['kind'];m=r['metadata'];name=r['sourceTrace']['title']
        if kind=='text':
            if m['sizeBytes']>2*MIB:raise Rejection('MODEL_INPUT_TOO_LARGE','文字参考过大，请调整参考内容。')
            continue
        counts[kind]+=1
        formats={'image':{'image/jpeg','image/png','image/webp'},'video':{'video/mp4'},'audio':{'audio/wav','audio/mpeg'}}
        if m['mimeType'] not in formats[kind]:raise Rejection('MODEL_INPUT_FORMAT_UNSUPPORTED',f'当前视频接入不支持参考「{name}」的格式，请调整参考内容。')
        if m['sizeBytes']>{'image':30,'video':50,'audio':15}[kind]*MIB:raise Rejection('MODEL_INPUT_TOO_LARGE',f'参考「{name}」超过视频接入的单文件大小限制。')
        if kind in {'image','video'} and (not 256<=m['width']<=5760 or not 256<=m['height']<=5760 or not .4<=m['width']/m['height']<=2.5):
            raise Rejection('MODEL_INPUT_NOT_SUPPORTED',f'参考「{name}」需要 256～5760 像素且宽高比在 0.4～2.5 之间。')
        if kind in durations:
            d=m['duration'];seconds=Fraction(d['ticks'],d['ticksPerSecond'])
            if not 2<=seconds<=15:raise Rejection('MODEL_INPUT_NOT_SUPPORTED',f'参考「{name}」的时长需要在 2～15 秒之间。')
            durations[kind]+=seconds
        if kind=='video':
            rate=m['frameRate']
            if not 23.976<=Fraction(rate['numerator'],rate['denominator'])<=60:
                raise Rejection('MODEL_INPUT_NOT_SUPPORTED','视频参考的帧率需要在 23.976～60 FPS 之间。')
    if p['mode']=='frames':
        if not 1<=counts['image']<=2 or counts['video'] or counts['audio']:
            raise Rejection('MODEL_INPUT_NOT_SUPPORTED','首尾帧需要 1～2 张图片参考，不能包含视频或音频，请调整参考或选择“全能参考”。')
    elif counts['image']>9 or counts['video']>3 or counts['audio']>3 or sum(counts.values())>12 or any(d>15 for d in durations.values()):
        raise Rejection('MODEL_INPUT_TOO_LARGE','全能参考的数量或视频／音频总时长超过限制，请调整参考内容。')
    if counts['audio'] and not (counts['image'] or counts['video']):
        raise Rejection('MODEL_INPUT_NOT_SUPPORTED','音频参考需要搭配图片或视频，请调整参考内容。')
    if p['mode']=='reference' and p['ratio']=='adaptive' and (not sum(counts.values()) or config['modelName']=='MiniMax-H3-Lite'):
        raise Rejection('INVALID_PARAMETERS','当前视频输入或型号需要明确的画面比例，请调整比例。')


def download_url(value):
    try:return media_download_url(value)
    except ExecutionFailure as error:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED',error.message.replace('图片','视频')) from None


def identity(value,secret=''):
    if isinstance(value,int) and not isinstance(value,bool):value=str(value)
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,200}',value) or secret and secret in value:
        raise ExecutionFailure('MODEL_RESPONSE_INVALID','服务商返回的任务或文件身份无效，未重新提交生成。')
    return value


class VideoExecution:
    poll_interval=3
    def __init__(self,models,coordinator):self.models,self.coordinator=models,coordinator

    def path(self,pid,jid,name):
        folder=self.coordinator.outputs.directory(pid).parent/'video-responses'
        self.coordinator.outputs.files.directory(folder)
        return folder/(jid+'.'+name+'.json')

    def read(self,pid,jid,snapshot,name):
        path=self.path(pid,jid,name)
        if not path.exists():return None
        with self.coordinator.outputs.files.read(path) as f:raw=f.read(2*MIB+1)
        try:
            value=json.loads(raw)
            if len(raw)>2*MIB or value['jobId']!=jid or value['inputFingerprint']!=snapshot['inputFingerprint']:raise ValueError()
            return value
        except (ValueError,KeyError,TypeError):raise ContractError('OUTPUT_RECOVERY_FAILED','视频任务交接依据需要核对，未重新生成。') from None

    def write(self,context,name,*,handoff=False,**values):
        # A late response may arrive after the worker is fenced. Keep its immutable
        # original identity privately; public job mutations still require authority.
        if not handoff:context.check_stop()
        value={'jobId':context.job_id,'inputFingerprint':context.snapshot['inputFingerprint'],**values}
        self.coordinator.outputs.files.write_once(self.path(context.project_id,context.job_id,name),json.dumps(value).encode())

    def recover_download(self,job,snapshot):
        value=self.read(job['projectId'],job['id'],snapshot,'download')
        try:
            if value:download_url(value.get('url'))
        except ExecutionFailure:raise ContractError('OUTPUT_RECOVERY_FAILED','视频下载依据需要核对，未重新生成。') from None
        return bool(value)

    def call(self,client,method,url,connection,stage,**kwargs):
        from ..jobs.resources import CURRENT_CHECK
        with self.coordinator.resources.model(connection,check=CURRENT_CHECK.get()):
            return self._call(client,method,url,connection,stage,**kwargs)

    def _call(self,client,method,url,connection,stage,**kwargs):
        headers={'Authorization':'Bearer '+connection['apiKey']}
        with client.stream(method,url,headers=headers,**kwargs) as response:
            raw=bytearray()
            for chunk in response.iter_bytes():
                raw.extend(chunk)
                if len(raw)>2*MIB:raise ExecutionFailure('MODEL_RESPONSE_INVALID','视频服务错误或响应超过读取限制，未以截断内容冒充完整原因。')
            try:value=json.loads(raw)
            except (ValueError,UnicodeError):value={'message':raw.decode('utf-8',errors='replace')} if 'text/plain' in response.headers.get('content-type','') else {}
            business=isinstance(value,dict) and ('error' in value or isinstance(value.get('base_resp'),dict) and value['base_resp'].get('status_code',0)!=0)
            if response.status_code!=200 or business:
                reason=self.models.adapter.remote_error(value,connection,response.status_code).message
                code='MODEL_UPLOAD_FAILED' if stage=='upload' else 'MODEL_QUERY_FAILED' if stage=='poll' else (
                    'REMOTE_SUBMISSION_REJECTED' if business or response.status_code in {400,401,402,403,404,413,415,422,429} else 'MODEL_CONNECTION_FAILED')
                raise ExecutionFailure(code,reason)
            if not isinstance(value,dict):raise ExecutionFailure('MODEL_RESPONSE_INVALID','视频服务响应格式无效，原任务依据已保留。')
            return value

    def inputs(self,context,connection,client):
        snapshot=context.snapshot;spec=snapshot['configuration']['spec'];inputs=snapshot['resolvedInputs'];texts={};media=[]
        validate_content({**connection,'generationSpec':spec},inputs)
        fixed=snapshot['configuration'].get('requestMapping');expected=request_mapping(spec,inputs)
        if fixed is not None and fixed!=expected:raise ExecutionFailure('INPUT_CHANGED','视频固定路由与参考角色不一致，未重新生成。')
        route,roles=mapping(spec,inputs)
        for r in inputs:
            context.check_stop();aid=r['asset']['assetId'];meta=r['metadata']
            source=self.coordinator.publication.open_content(context.project_id,aid)
            try:
                if source.fingerprint!=r['asset']['fingerprint'] or source.metadata!=meta:
                    raise ExecutionFailure('INPUT_CHANGED','固定参考内容已变化，未提交视频生成。')
                if r['asset']['kind']=='text':texts[aid]=source.handle.read().decode('utf-8-sig');continue
                name='upload-'+aid;cached=self.read(context.project_id,context.job_id,snapshot,name)
                binding=snapshot['configuration']['model']['settingsBinding']
                if cached and (cached['connectionId']!=binding['connectionId'] or cached['fingerprint']!=r['asset']['fingerprint']):
                    raise ExecutionFailure('INPUT_CHANGED','视频上传缓存与本次连接或素材不匹配。')
                if cached and cached['expiresAt']<=time.time():
                    self.coordinator.outputs.files.remove(self.path(context.project_id,context.job_id,name));cached=None
                if not cached:
                    context.report('uploading')
                    kind=r['asset']['kind'];extension={'image/png':'png','image/jpeg':'jpg','image/webp':'webp','video/mp4':'mp4','audio/wav':'wav','audio/mpeg':'mp3'}[meta['mimeType']]
                    from ..jobs.resources import model_scope
                    with model_scope(context,connection,mode='restart_local'):
                        value=self.call(client,'POST','https://api.minimax.cn/v1/files/upload',connection,'upload',
                            data={'purpose':'video_generation_input'},files={'file':('reference.'+extension,source.handle,meta['mimeType'])})
                    file_id=identity(value.get('file',{}).get('file_id'),connection['apiKey'])
                    created=value.get('file',{}).get('created_at',time.time())
                    if not isinstance(created,(int,float)) or isinstance(created,bool):created=time.time()
                    expires=min(created,time.time())+7*86400
                    if expires<=time.time():raise ExecutionFailure('MODEL_UPLOAD_FAILED','服务商返回的文件引用已经过期，请继续上传。')
                    self.write(context,name,connectionId=binding['connectionId'],fingerprint=r['asset']['fingerprint'],fileId=file_id,expiresAt=expires)
                    cached=self.read(context.project_id,context.job_id,snapshot,name)
                typ=r['asset']['kind']+'_url'
                media.append({'type':typ,typ:{'url':'mm_file://'+identity(cached['fileId'])},'role':roles[r['referenceId']]})
            finally:source.close()
        validate_prompt(spec,inputs,texts);p=spec['parameters']
        body={k:deepcopy(p[k]) for k in ['ratio','resolution','duration','aigc_watermark','response_format']}
        body.update(model=connection['modelName'],content=[{'type':'text','text':prompt(spec,inputs,texts)},*media])
        if connection['modelName']=='MiniMax-H3-Max':body['extra']={'prompt_expansion_mode':p['prompt_expansion_mode']}
        if len(json.dumps(body,ensure_ascii=False).encode())>64*MIB:raise ExecutionFailure('MODEL_INPUT_TOO_LARGE','视频请求超过当前接入限制。')
        if not self.read(context.project_id,context.job_id,snapshot,'mapping'):
            self.write(context,'mapping',route=route,roles=roles,parameters=p)
        return body

    def task_id(self,pid,jid,snapshot,job):
        receipt=self.read(pid,jid,snapshot,'task')
        saved=identity(receipt['taskId']) if receipt else None
        current=job['submission']['remoteTaskId']
        if saved and current and saved!=current:raise ContractError('OUTPUT_RECOVERY_FAILED','视频远端身份不一致，未重新提交。')
        return saved or current

    def poll(self,client,connection,task_id):
        value=self.call(client,'GET',connection['url']+'/query/video_generation/'+quote(task_id,safe=''),connection,'poll')
        remote=value.get('task')
        if not isinstance(remote,dict) or remote.get('id')!=task_id or remote.get('status') not in {'queued','running','succeeded','failed','cancelled'}:
            raise ExecutionFailure('MODEL_QUERY_FAILED','视频查询响应与原任务不匹配，请在任务面板核对原任务。')
        return remote

    def reconcile(self,snapshot,job,connection):
        task_id=self.task_id(job['projectId'],job['id'],snapshot,job)
        if not task_id:raise ContractError('JOB_REMOTE_ID_MISSING','未取得可核对的原视频任务身份；不会自动重新生成。')
        try:self.poll_client(connection,task_id)
        except ExecutionFailure as error:raise ContractError(error.code,error.message) from None
        except httpx.HTTPError:raise ContractError('MODEL_QUERY_FAILED','原视频状态查询中断，未重新提交生成。') from None
        return {'submission':{'state':'accepted','remoteTaskId':task_id}}

    def poll_client(self,connection,task_id):
        with self.client() as client:return self.poll(client,connection,task_id)

    def client(self):
        return httpx.Client(transport=self.models.adapter.transport,timeout=httpx.Timeout(180,connect=20),trust_env=False,follow_redirects=False)

    @download_stage
    def download(self,context):
        value=self.read(context.project_id,context.job_id,context.snapshot,'download')
        if not value:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','缺少原视频下载依据，未重新生成。')
        url=download_url(value['url']);context.download_ready();context.report('downloading')
        try:
            with self.client() as client:
                for hop in range(4):
                    with client.stream('GET',url) as response:
                        if response.is_redirect:
                            if hop==3:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','视频下载重定向过多，可继续下载原结果。')
                            url=download_url(urljoin(url,response.headers.get('location','')));continue
                        if response.status_code!=200:
                            raw=bytearray()
                            for chunk in response.iter_bytes():
                                raw.extend(chunk)
                                if len(raw)>2*MIB:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','视频下载错误响应超过读取限制，未以截断内容冒充完整原因。')
                            try:body=json.loads(raw)
                            except ValueError:body={'message':raw.decode('utf-8',errors='replace')} if 'text/plain' in response.headers.get('content-type','') else {}
                            raise ExecutionFailure('MODEL_DOWNLOAD_FAILED',self.models.adapter.remote_error(body,{},response.status_code).message)
                        with TemporaryFile() as output:
                            size=0
                            for chunk in response.iter_bytes():
                                context.check_stop();size+=len(chunk)
                                if size>512*MIB:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','视频输出超过当前下载大小限制。')
                                output.write(chunk)
                            if not size:raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','视频下载内容为空，可继续下载原结果。')
                            output.seek(0);context.output(0,'video',output)
                        return
        except (httpx.HTTPError,OSError):raise ExecutionFailure('MODEL_DOWNLOAD_FAILED','视频下载中断，可继续下载原结果；不会重新生成。') from None

    def execute(self,context,connection):
        if context.mode=='download_outputs':return self.download(context)
        stage='upload'
        try:
            with self.client() as client:
                task_id=self.task_id(context.project_id,context.job_id,context.snapshot,context.job())
                if not task_id:
                    if context.job()['submission']['state']!='not_submitted':
                        raise ExecutionFailure('MODEL_QUERY_FAILED','原视频提交结果未知，未再次提交生成。')
                    body=self.inputs(context,connection,client);context.check_stop();stage='submit'
                    from ..jobs.resources import model_scope
                    with model_scope(context,connection):
                        context.report('submitting');context.submission('submitting')
                        value=self.call(client,'POST',connection['url']+'/video_generation',connection,stage,json=body)
                        task_id=identity(value.get('task_id'),connection['apiKey'])
                        self.write(context,'task',handoff=True,taskId=task_id)
                context.submission('accepted',task_id);stage='poll'
                while True:
                    context.check_stop()
                    from ..jobs.resources import model_scope
                    with model_scope(context,connection,mode='poll_remote'):remote=self.poll(client,connection,task_id)
                    if remote['status']=='succeeded':
                        url=download_url(remote.get('content',{}).get('url'))
                        if remote.get('model') not in {None,connection['modelName']}:
                            raise ExecutionFailure('MODEL_QUERY_FAILED','视频查询返回了不同模型，原任务需核对。')
                        if not self.read(context.project_id,context.job_id,context.snapshot,'download'):
                            self.write(context,'download',handoff=True,url=url,taskId=task_id)
                        context.download_ready();break
                    if remote['status'] in {'failed','cancelled'}:
                        message=self.models.adapter.remote_error(remote,connection).message
                        if message=='模型服务返回错误，未生成有效结果。':message='视频服务任务'+('已取消。' if remote['status']=='cancelled' else '生成失败。')
                        raise ExecutionFailure('MODEL_REMOTE_ERROR',message)
                    context.report('remote_queued' if remote['status']=='queued' else 'remote_running')
                    from ..jobs.executors import ExecutionDeferred
                    raise ExecutionDeferred(self.poll_interval,'poll_remote')
        except httpx.TimeoutException:
            raise ExecutionFailure('MODEL_UPLOAD_FAILED' if stage=='upload' else 'MODEL_QUERY_FAILED' if stage=='poll' else 'MODEL_TIMEOUT','视频'+('参考上传' if stage=='upload' else '状态查询' if stage=='poll' else '提交')+'超时，原任务依据已保留；不会自动重新生成。') from None
        except httpx.HTTPError:
            raise ExecutionFailure('MODEL_UPLOAD_FAILED' if stage=='upload' else 'MODEL_QUERY_FAILED' if stage=='poll' else 'MODEL_CONNECTION_FAILED','视频服务连接中断，原任务依据已保留；不会自动重新生成。') from None
        except ContractError as error:raise ExecutionFailure(error.code,error.message,
            recoverable=error.code.startswith('RESOURCE_')) from None
        self.download(context)


def video_adapters(models,coordinator):
    execution=VideoExecution(models,coordinator)
    return (GenerationAdapter('minimax.video','video','minimax','minimax-video-v2','1.0','minimax.video',lambda config:True,
        input_kinds=('text','image','video','audio'),parameter_schema_key=SCHEMA_KEY,parameter_schema_ref=PARAMETERS,defaults=DEFAULTS,
        parameter_description=parameter_description,validate_parameters=validate_parameters,request_mapping=request_mapping,validate_content=validate_content,validate_prompt=validate_prompt,
        execute=execution.execute,resume=execution.execute,reconcile=execution.reconcile,recover_download=execution.recover_download,
        output_sizing=lambda:size_rules('video'),controls={'cancel':False,'reconcile':True,'resumeModes':['restart_local','poll_remote','download_outputs']}),)
