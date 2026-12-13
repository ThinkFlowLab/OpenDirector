"""Text generation from immutable node inputs using shared device connections."""
import asyncio
import json

from opendirector_contracts import ContractError
from ..jobs.executors import ExecutionFailure
from .generation import GenerationAdapter
from . import media_inputs


def messages(context,*,include_media=True,include_motion_base=True):
    from ..motion.generation_inputs import model_rows,text_projection
    snapshot=context.snapshot;inputs=model_rows(snapshot['resolvedInputs'])
    def label_key(row):
        library=row['sourceTrace'].get('library')
        return ('library',library['libraryId'],library['version']) if library else row['referenceId']
    labels={label_key(row):f'【参考{index+1}：{row["sourceTrace"]["title"]}】' for index,row in enumerate(inputs)}
    base=snapshot['configuration'].get('motionGeneration',{}).get('base')
    motion='motionGeneration' in snapshot['configuration']
    def reference_label(row):
        label=labels[label_key(row)]
        if motion and row['asset']['kind']=='image':
            # Resource constraints are canonically sorted, independently of the
            # reference/image sequence. Bind identity and source dimensions beside
            # each actual image, including text-only technical repair requests.
            label+='\n该参考对应的固定图片资源：'+json.dumps(dict(asset=row['asset'],
                dimensions={k:row['metadata'][k] for k in ['width','height'] if k in row['metadata']}),ensure_ascii=False,sort_keys=True,separators=(',',':'))
        return label
    if base:
        for row in inputs:
            if row['asset']==base['asset'] and row['sourceTrace']['resultVersionId']==base['resultVersionId']:
                key=label_key(row);labels[key]=labels[key][:-1]+' · 当前正式分镜】'
    prompt=''.join(part['text'] if part['type']=='text' else labels[('library',part['libraryId'],part['version'])] if part['type']=='motion_library' else labels[part['referenceId']]
        for part in snapshot['configuration']['spec']['promptParts'])
    content=[{'type':'text','text':prompt}]
    bodies={}
    for row in inputs:
        context.check_stop()
        if not include_media and row['asset']['kind']=='image':
            content.append({'type':'text','text':reference_label(row)+'（本轮技术修复不重复发送固定图片字节，素材身份与生成配置保持不变。）'})
            continue
        key=row['asset']['assetId']
        if key not in bodies:
            source=context.coordinator.publication.open_content(context.project_id,key)
            try:
                if source.fingerprint!=row['asset']['fingerprint'] or source.metadata!=row['metadata']:
                    raise ExecutionFailure('INPUT_CHANGED','固定参考文件已变化，未提交生成。')
                raw=source.handle.read(row['metadata']['sizeBytes']+1)
                if len(raw)!=row['metadata']['sizeBytes']:raise ExecutionFailure('INPUT_CHANGED','固定参考文件不完整。')
                bodies[key]=raw
            finally:source.close()
        raw=bodies[key]
        label=reference_label(row);kind=row['asset']['kind']
        if kind=='text':content.append({'type':'text','text':label+'\n'+raw.decode('utf-8-sig')})
        elif kind=='motion':
            projection=text_projection(raw,author=motion)
            if not include_motion_base and row['role']=='motion.base':
                projection='已校验并冻结的当前正式基础：'+json.dumps(row['asset'],ensure_ascii=False,separators=(',',':'))+'；本轮候选和需修改范围由应用另外提供，无关内容保持不变。'
            content.append({'type':'text','text':label+'\n'+projection})
        else:
            content.append({'type':'text','text':label})
            content.append(media_inputs.media_block(dict(contentAccess=kind,metadata=row['metadata']),raw))
    if not any(part.get('text','').strip() or part['type']!='text' for part in content):
        raise ExecutionFailure('INPUT_NOT_READY','请填写提示词或添加有内容的参考。')
    return [{'role':'user','content':content}]


def text_adapters(models):
    from ..motion.generation_inputs import validate_text_content
    def execute(context,connection):
        payload=messages(context)
        maximum=(64 if connection['providerId']=='minimax' else 48)*media_inputs.MIB
        if len(json.dumps(payload,ensure_ascii=False).encode())>maximum-4096:
            raise ExecutionFailure('MODEL_INPUT_TOO_LARGE','本次生成请求超过当前接入限制。')
        def accepted():context.submission('accepted')
        async def generate():
            context.check_stop();context.report('generating');context.submission('submitting')
            parts=[];finish=''
            async for frame in models.adapter.stream(connection,payload,on_response=accepted):
                context.check_stop()
                delta=frame['delta']
                if delta.get('tool_calls') or delta.get('function_call'):
                    raise ExecutionFailure('MODEL_TOOL_CALL_UNSUPPORTED','节点生成返回工具调用，未登记为正文结果。')
                if delta.get('content'):parts.append(delta['content'])
                finish=frame['finishReason'] or finish
            if finish!='stop':
                raise ExecutionFailure('MODEL_OUTPUT_INCOMPLETE','模型未完整完成正文输出，原结果已保留。')
            text=''.join(parts)
            if not text.strip():raise ExecutionFailure('MODEL_OUTPUT_EMPTY','模型未返回正文，原结果已保留。')
            context.check_stop();context.output(0,'text',text.encode('utf-8'))
        try:
            from ..jobs.resources import model_scope
            with model_scope(context,connection):asyncio.run(generate())
        except ContractError as error:raise ExecutionFailure(error.code,error.message) from None
    return tuple(GenerationAdapter('openai.text.'+provider,'text',provider,'openai-chat-text','1.0',
        'openai.text.'+provider,lambda config:True,input_kinds=('text','image','video','motion') if provider=='minimax' else ('text','image','motion'),
        model_inputs=media_inputs.model_inputs,validate_content=validate_text_content,execute=execute,
        controls={'cancel':False,'reconcile':False,'resumeModes':[]}) for provider in ['deepseek','minimax'])
