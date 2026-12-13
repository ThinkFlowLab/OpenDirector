"""Advisory creative observations, separate from strict technical publication."""
from hashlib import sha256
from io import BytesIO
import re

from PIL import Image,ImageDraw,ImageChops,ImageStat,UnidentifiedImageError
from .review_analysis import review_frames,analyze

VERSION='motion-review-v3'


def review_program(program,resource_rows=()):
    scene=program['scene'];layers={v['id']:v for v in scene['layers']};issues=[]
    properties={};subjects=set();texts=0;images=0;image_facts=[]
    colors={c['args'][0]:c['args'][1]['color'] for c in program['calls'] if c['op']=='style' and 'color' in c['args'][1]}
    for c in sorted((c for c in program['calls'] if c['op']=='tween' and c['args'][1]=='color'),key=lambda c:c['args'][5]):colors[c['args'][0]]=c['args'][3]
    resources={v['asset']['assetId']:v for v in resource_rows if v['asset']['kind']=='image'}
    background=program['calls'][0]['args'][0]
    # Vector/image/spatial backplates may change the actual background behind
    # text. Root color alone cannot prove their final contrast; defer to frames.
    uncertain_backdrop=any(c['op'] in {'rect','oval','path','image','viewport'} for c in program['calls'])
    def dark(color):
        return isinstance(color,str) and color.startswith('#') and len(color)>=7 and sum(int(color[i:i+2],16)*w for i,w in [(1,.2126),(3,.7152),(5,.0722)])<60
    def issue(code,layer,message):
        key=f'{VERSION}:{code}:{layer or "scene"}'
        if any(v['code']==code and v['layerId']==layer for v in issues):return
        issues.append(dict(id=sha256(key.encode()).hexdigest()[:16],code=code,level='suggestion',layerId=layer,message=message))
    metrics,small,padded=analyze(program,review_frames(scene['duration']//1176000))
    leaves=metrics['leafLayerCount']
    if leaves>=64 and metrics['singleDrawLeafLayers']/leaves>=.8:
        issue('LAYER_GRANULARITY',None,f'共有 {leaves} 个叶图层，其中 {metrics["singleDrawLeafLayers"]} 个只有一次绘制；检查拆层是否符合独立动画与编辑需要。此项不是数量限制，当前局部打磨不增删图层。')
    if metrics['callCount']>=436:
        issue('CALL_HEADROOM',None,f'受控调用 {metrics["callCount"]}/512，扩展余量较少；检查重复细节，保留有表达作用的内容。当前局部打磨不要求为了计数重构源码。')
    peak=max(metrics['frames'],key=lambda v:v['visibleTextCalls'])
    if peak['visibleTextCalls']>=12:
        issue('INFORMATION_DENSITY',None,f'第 {peak["frame"]} 帧有 {peak["visibleTextCalls"]} 项潜在可见文字；计数未扣除遮挡，不代表拥挤定论。结合实际画面区分主要信息、辅助说明与界面装饰，必要时精简重复信息或调整显隐和阅读停留。')
    for identity in padded[:8]:
        issue('TIME_PADDING',identity,'该层覆盖所属源时长，但在至少四分之一分析采样点由自身 opacity 完全隐藏。检查 start/sourceIn/sourceOut 是否应表达有效区间，保留入场、停留和退场；背景、共享内容或有意长间隔可以保持。不要改变 sourceDuration 或原动画绝对时间来伪造修复。')
    for row in small[:16]:
        issue('TEXT_SMALL',row['layerId'],f'第 {row["frame"]} 帧，计入父组和动画缩放后，该层文字在短边1080px审阅基准下约 {row["sizePx"]}px。结合实际画面和文字角色判断，必要时精简、重排或调整字号；装饰标签可较小，不要求统一放大。')
    for call in program['calls']:
        op,a=call['op'],call['args']
        if op=='tween':properties.setdefault(a[0],set()).add(a[1])
        if op in {'rect','text','image','path','line'} and not re.search('背景|装饰|background|decoration',layers[a[0]]['label'],re.I):subjects.add(a[0])
        if op=='image':
            images+=1;ref=program['resources'][a[1]];row=resources.get(ref['assetId'])
            if row and len(image_facts)<32:
                meta=row['metadata'];w,h=meta.get('width'),meta.get('height')
                if w and h:
                    image_facts.append(dict(layerId=a[0],resourceName=a[1],sourceTitle=row.get('sourceTrace',{}).get('title',''),width=w,height=h,drawWidth=a[4],drawHeight=a[5]))
                    if abs((a[4]/a[5])/(w/h)-1)>.05:
                        issue('IMAGE_ASPECT',a[0],'图片绘制比例偏离固定原图超过5%；检查Logo形状和截图比例，特写宜保留比例并裁切，不能靠拉伸铺满。')
        if op!='text':continue
        texts+=1;owner=layers[a[0]]
        if not uncertain_backdrop and dark(colors.get(a[0],a[5])) and (background=='transparent' or dark(background)):
            issue('TEXT_DARK_ON_OUTPUT',owner['id'],'无已知图形或图片背板的暗色文字在当前底色上可能难读；结合实际帧与最终合成背景核对，有意设计或证据不足时保持。')
    useful={identity for identity in subjects if properties.get(identity,set())-{'offsetX','offsetY','zoom','angle','opacity','scaleX','scaleY'}}
    # Global movement, reading holds and purely graphic scenes are valid design
    # choices. Keep the facts for inspection without manufacturing a defect.
    return dict(version=VERSION,sourceFingerprint=program['sourceFingerprint'],visualPassed=None,
        facts=dict(layerCount=len(layers),textCalls=texts,imageCalls=images,subjectLayers=len(subjects),informationMotionLayers=len(useful)),
        metrics=metrics,issues=issues[:32],images=image_facts,sampledFrames=[],contact=None,refinement='not_requested')


class ReviewFrames:
    """Seven bounded visual samples; never accumulate full-resolution frames."""
    def __init__(self,frame_count,*,selected=None):
        self.selected=set(review_frames(frame_count) if selected is None else selected);self.images={};self.identities={}

    def add(self,frame,raw):
        if frame not in self.selected or frame in self.images:return
        try:
            with Image.open(BytesIO(raw)) as image:
                # Production frame ports independently check PNG and exact dimensions.
                if image.width*image.height>8294400:return
                image.thumbnail((768,432),Image.Resampling.LANCZOS)
                self.images[frame]=image.convert('RGBA').copy();self.identities[frame]='sha256:'+sha256(raw).hexdigest()
        except (UnidentifiedImageError,OSError):return

    def finish(self,report):
        if not self.images:return None
        frames=sorted(self.images);previous=None
        for frame in frames:
            image=self.images[frame];change=None
            if previous is not None and previous.size==image.size:
                change=round(sum(ImageStat.Stat(ImageChops.difference(previous,image)).mean)/4,4)
            report['sampledFrames'].append(dict(frame=frame,pngFingerprint=self.identities[frame],meanChange=change));previous=image
        # Two bounded contact sizes, at most 1 MiB of retained image evidence.
        for width,height in [(768,432),(480,270)]:
            sheet=Image.new('RGB',(3*width,((len(frames)+2)//3)*(height+28)),'#202020');draw=ImageDraw.Draw(sheet)
            for i,frame in enumerate(frames):
                image=self.images[frame].copy();image.thumbnail((width,height),Image.Resampling.LANCZOS)
                background=Image.new('RGBA',image.size,'#202020');background.alpha_composite(image)
                x=i%3*width+(width-image.width)//2;y=i//3*(height+28)+(height-image.height)//2
                sheet.paste(background.convert('RGB'),(x,y));draw.text((i%3*width+12,i//3*(height+28)+height+6),f'frame {frame}',fill='#ffffff')
            output=BytesIO();sheet.save(output,format='PNG');raw=output.getvalue()
            if len(raw)<=1048576:break
        self.images.clear()
        return raw if len(raw)<=1048576 else None


def review_messages(review,patch_scope,*,contact=None):
    """One scoped quality pass; suggestions do not become technical failures."""
    import base64,json
    text=('对已经技术通过的动效进行一次有界视觉打磨。以下是建议而非必改错误；有意停留、留白和转场可以保留。'
          '只修正有真实依据的问题：信息取舍、文案阅读、素材边缘、构图与节奏；保留无关图层ID、素材和原动画源时钟。结构计数只是软提示，本轮不增删图层，不制造空图层来降低计数。'
          'TIME_PADDING 提示允许按有效内容调整对应图层的start/sourceIn/sourceOut，但必须保持原画面绝对时刻与父子局部时钟，涵盖入场和退场，不重置sourceDuration。'
          'metrics是受控二维变换的只读投影，不是OCR或像素可见性结论，不包含遮挡、精确clip和空间纹理文字。采样图只有实际sampledFrames中的帧；无图时不得宣称看过画面。'
          '不因缺少某种效果、仅整体运动、纯图形或有意停留而增加动作；保留用户指定和合理的背景、配色、布局。小字需结合主次，根背景不能代表图形或图片背板后的实际对比度。'
          '使用motion.patch.v1：根字段format为motion.patch.v1，baseFingerprint为原候选指纹；只输出需修改的layers/calls或source。layers每项含layerId与changes；calls每项含index与call，call含op与完整args。'
          'calls使用原源码索引、完整参数、原图层归属；也可返回原指纹的空patch表示无须修改。'
          '应用将重新检查并试绘，且最多进行这一轮视觉修改。\n'+json.dumps(dict(review=review,scope=patch_scope),ensure_ascii=False,separators=(',',':')))
    if contact:
        return [{'role':'user','content':[{'type':'text','text':text},{'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(contact).decode()}}]}]
    return [{'role':'user','content':text}]


def validate_visual_scope(before,after,review):
    from opendirector_contracts import ContractError
    from .program import read_source
    allowed={v['layerId'] for v in review['issues'] if v['layerId']}
    if any(v['layerId'] is None for v in review['issues']):allowed={v['id'] for v in before['scene']['layers']}
    # Time-padding edits crop existing source clocks; they must not retime the
    # original animation or silently change unrelated layer windows.
    before_layers={v['id']:v for v in before['scene']['layers']}
    time_allowed={v['layerId'] for v in review['issues'] if v['code']=='TIME_PADDING'}
    for layer in after['scene']['layers']:
        old=before_layers.get(layer['id'])
        if old is None or layer['sourceDuration']!=old['sourceDuration']:
            raise ContractError('MOTION_VISUAL_SCOPE','视觉打磨须保留原图层身份和源动画时长。')
        if layer['id'] in time_allowed:
            valid_time=(layer['sourceIn']-layer['start']==old['sourceIn']-old['start']
                and layer['sourceIn']>=old['sourceIn'] and layer['sourceOut']<=old['sourceOut'])
        else:valid_time=all(layer[k]==old[k] for k in ['start','sourceIn','sourceOut'])
        if not valid_time:raise ContractError('MOTION_VISUAL_SCOPE','时间范围修改必须针对TIME_PADDING并保留原动画源时间映射。')
    protected=lambda b:[v for v in b['scene']['layers'] if v['id'] not in allowed]
    calls=lambda b:[(op,args) for op,args in read_source(b['source']) if op=='background' or args[0] not in allowed]
    valid=(before['resources']==after['resources'] and protected(before)==protected(after)
        and {k:v for k,v in before['scene'].items() if k!='layers'}=={k:v for k,v in after['scene'].items() if k!='layers'}
        and calls(before)==calls(after))
    if not valid:raise ContractError('MOTION_VISUAL_SCOPE','视觉修改改变了无关图层、资源或固定场景，请保留合格基础。')
