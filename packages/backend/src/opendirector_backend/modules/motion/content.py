"""Typed editor fields projected from the one checked literal source parser."""
from copy import deepcopy
from .program import read_source,RANGES,EASES,color


def content_projection(bundle):
    parsed=read_source(bundle['source']);calls=[dict(op=op,args=deepcopy(args)) for op,args in parsed]
    layers={v['id']:v for v in bundle['scene']['layers']};items=[];ordinals={}
    animations={(a[0],a[1],a[2]) for op,a in parsed if op=='spatial'}
    from .sequences import expanded_calls
    expanded,_=expanded_calls(parsed,layers)
    tweened={(a[0],a[1]) for op,a in expanded if op=='tween'}
    names={'plane':'卡片','mesh':'三维形体','group':'内部编组','light':'灯光','points':'粒子','shader':'粒子特效'}
    props={'offsetX':'水平位移','offsetY':'垂直位移','zoom':'缩放','angle':'旋转','opacity':'透明度','progress':'描边进度',
        'width':'宽度','height':'高度','radius':'圆角','counter':'计数','textProgress':'文字显示','color':'颜色','scaleX':'水平缩放','scaleY':'垂直缩放',
        'reveal':'擦除','blur':'模糊','dashOffset':'虚线流动','pathProgress':'路径运动','sampleProgress':'素材重组','noiseProgress':'颗粒显隐'}
    choices={'linear':'匀速','power2.out':'平稳减速','power3.out':'强减速','power2.inOut':'平滑进出','sine.inOut':'柔和进出','sine.out':'柔和减速','expo.out':'快速收束',
        'left':'左对齐','center':'居中','right':'右对齐','codepoint':'逐字','word':'逐词','horizontal':'水平','vertical':'垂直','radial':'中心展开','random':'随机',
        'square':'方形','circle':'圆形',400:'常规',700:'粗体'}
    def add(index,op,args,fields,label=None,identity=None,new=False):
        if not fields:return
        owner=args[0];ordinal=ordinals.get((owner,op),0);ordinals[owner,op]=ordinal+1
        item=dict(id=identity or f'{owner}:{op}:{ordinal}',layerId=owner,label=label or op,callIndex=None if new else index,fields=fields)
        if new:item['call']=dict(op=op,args=deepcopy(args))
        items.append(item)
    def field(args,path,label,kind='number',lo=None,hi=None,options=None,step=None):
        value=args
        for key in path:value=value[key]
        result=dict(path=path,label=label,kind=kind,value=value)
        if kind=='text':result['maxLength']=64 if path[-1] in {'prefix','suffix'} else 1024
        if lo is not None:result['minimum']=lo
        if hi is not None:result['maximum']=hi
        if options is not None:result['options']=[dict(value=v,label=choices.get(v,str(v))) if not isinstance(v,dict) else v for v in options]
        if step is not None:result['step']=step
        return result
    def numbers(args,path,label,lo,hi):return [field(args,[*path,i],label+' '+axis,lo=lo,hi=hi) for i,axis in enumerate('XYZ')]
    for index,(op,a) in enumerate(parsed):
        if op=='background':continue
        fields=[];label=None;identity=None
        if op=='text':
            label='文字内容'
            if (a[0],'counter') not in tweened:fields.append(field(a,[4],'文案','text'))
            fields.append(field(a,[3],'字号（像素）',lo=1,hi=512))
            if color(a[5]):fields.append(field(a,[5],'基础颜色','color'))
        elif op=='rect':
            label='形状内容';fields=[field(a,[3],'宽度（像素）',lo=max(.01,2*a[5]),hi=layers[a[0]]['width']-a[1]),field(a,[4],'高度（像素）',lo=max(.01,2*a[5]),hi=layers[a[0]]['height']-a[2]),field(a,[5],'圆角（像素）',lo=0,hi=min(a[3],a[4])/2)]
            if color(a[6]):fields.append(field(a,[6],'基础颜色','color'))
        elif op=='style':
            label='文字与描边样式';identity=a[0]+':style'
            for key,name,lo,hi in [('letterSpacing','字距（像素）',-16,64),('lineHeight','行高（倍）',.5,3),('wrapWidth','换行宽度（像素）',1,layers[a[0]]['width']),('decimals','小数位数',0,4)]:
                if key in a[1]:fields.append(field(a,[1,key],name,lo=lo,hi=hi,step=1 if key=='decimals' else None))
            for key,name,options in [('fontWeight','字重',[400,700]),('textAlign','文字对齐',['left','center','right']),('textUnit','文字显示单位',['codepoint','word']),('clipDirection','擦除方向',['horizontal','vertical'])]:
                if key in a[1]:fields.append(field(a,[1,key],name,'choice',options=options))
            for key,name in [('prefix','计数前缀'),('suffix','计数后缀')]:
                if key in a[1]:fields.append(field(a,[1,key],name,'text'))
            if 'color' in a[1]:fields.append(field(a,[1,'color'],'覆盖颜色','color'))
        elif op=='tween':
            label=props.get(a[1],a[1])+'动画';lo,hi=RANGES.get(a[1],(None,None));kind='color' if a[1]=='color' else 'number'
            fields=[field(a,[2],'起始值',kind,lo,hi),field(a,[3],'结束值',kind,lo,hi),field(a,[6],'缓动','choice',options=sorted(EASES))]
        elif op=='sequence':
            spec=a[1];label=props.get(spec['property'],spec['property'])+'序列';kind='color' if spec['property']=='color' else 'number';lo,hi=RANGES.get(spec['property'],(None,None))
            fields=[field(a,[1,'from'],'起始值',kind,lo,hi),field(a,[1,'to'],'结束值',kind,lo,hi)]
            for key,name,maximum in [('repeat','播放次数',16),('delay','循环间隔（帧）',900),('stagger','错峰间隔（帧）',900)]:
                if key in spec:fields.append(field(a,[1,key],name,lo=1 if key=='repeat' else 0,hi=maximum,step=1))
            if 'yoyo' in spec:fields.append(field(a,[1,'yoyo'],'交替往返','boolean'))
        elif op=='viewport':
            spec=a[1];label='相机参数';identity=a[0]+':camera'
            for key,name in [('position','相机位置'),('target','视线目标')]:
                if (a[0],'camera',key) not in animations:fields+=numbers(a,[1,key],name,-10000,10000)
            key='fov' if spec['projection']=='perspective' else 'height'
            if (a[0],'camera',key) not in animations:
                fields.append(field(a,[1,key],'视场角（度）' if key=='fov' else '视野高度',lo=5 if key=='fov' else .01,hi=120 if key=='fov' else 10000))
        elif op=='object':
            spec=a[2];kind=spec['kind'];label=names[kind]+' · '+a[1];identity=a[0]+':object:'+a[1]
            for key,name,lo,hi in [('position','位置',-10000,10000),('rotation','旋转（度）',-36000,36000)]:
                if (a[0],a[1],key) not in animations and not(kind=='light' and key=='rotation'):fields+=numbers(a,[2,'pose',key],name,lo,hi)
            if (a[0],a[1],'scale') not in animations and kind!='light':fields.append(field(a,[2,'pose','scale'],'等比缩放',lo=.01,hi=100))
            if 'geometry' in spec:
                for j,name in enumerate(['宽度','高度'] if spec['geometry']['type']=='plane' else ['宽度','高度','深度']):
                    fields.append(field(a,[2,'geometry','size',j],name+'（世界单位）',lo=.01,hi=1000))
            if 'material' in spec:
                fields += [field(a,[2,'material','color'],'材质颜色','color'),field(a,[2,'material','opacity'],'材质透明度',lo=0,hi=1)]
                if spec['material']['type']=='standard':
                    fields += [field(a,[2,'material','emissive'],'发光颜色','color'),field(a,[2,'material','roughness'],'粗糙度',lo=0,hi=1),field(a,[2,'material','metalness'],'金属度',lo=0,hi=1)]
                texture=spec['material']['texture']
                if isinstance(texture,dict):
                    for j,call in enumerate(texture['calls']):
                        if call['op']=='text':
                            text_fields=[field(a,[2,'material','texture','calls',j,'args',3],'文案','text'),field(a,[2,'material','texture','calls',j,'args',2],'字号（像素）',lo=1,hi=512)]
                            add(index,op,a,text_fields,f'卡片文案 {j+1}',a[0]+':object:'+a[1]+f':text:{j}')
            if kind=='light':fields += [field(a,[2,'color'],'灯光颜色','color'),field(a,[2,'intensity'],'强度',lo=0,hi=10)]
            if kind in {'points','shader'}:
                fields += [field(a,[2,'count'],'粒子数量',lo=1,hi=8192,step=1),field(a,[2,'seed'],'随机种子',lo=0,hi=4294967295,step=1),field(a,[2,'color'],'粒子颜色','color')]
        elif op=='spatial':
            label=('相机' if a[1]=='camera' else a[1])+' · '+{'position':'位置','rotation':'旋转','target':'视线目标','opacity':'透明度','scale':'缩放','fov':'视场角','height':'视野高度','progress':'聚合进度','size':'点尺寸','brightness':'亮度'}.get(a[2],a[2])+'动画'
            from .spatial import PROPERTIES
            lo,hi=PROPERTIES[a[2]]
            for at,name in [(3,'起始'),(4,'结束')]:
                fields += numbers(a,[at],name,lo,hi) if isinstance(a[at],list) else [field(a,[at],name+'值',lo=lo,hi=hi)]
        elif op in {'sample','noise'}:
            label='素材采样' if op=='sample' else '噪声显隐';spec=a[1]
            for key,name,lo,hi in [('columns','横向网格',2,min(128,8192//spec['rows'])),('rows','纵向网格',2,min(128,8192//spec['columns'])),('seed','随机种子',0,4294967295),('spread','聚散范围（像素）',0,512),('size','粒子尺寸（倍）',.25,4),('softness','边缘柔和度',.01,1),('strength','随机度',0,1)]:
                if key in spec:fields.append(field(a,[1,key],name,lo=lo,hi=hi,step=1 if key in {'rows','columns','seed'} else None))
            for key,name,options in [('shape','粒子形状',['square','circle']),('direction','显现方向',['horizontal','vertical','radial','random'])]:
                if key in spec:fields.append(field(a,[1,key],name,'choice',options=options))
            if 'settle' in spec:fields.append(field(a,[1,'settle'],'落定时恢复清晰原图','boolean'))
        add(index,op,a,fields,label,identity)
    # A new style declaration is an encoder operation, never a second JS parser.
    for owner in layers:
        if len(calls)>=512:break
        if not any(op=='text' and a[0]==owner for op,a in parsed) or any(op=='style' and a[0]==owner for op,a in parsed):continue
        a=[owner,dict(fontWeight=700,letterSpacing=0,lineHeight=1.2,textAlign='left')]
        fields=[field(a,[1,'fontWeight'],'字重','choice',options=[400,700]),field(a,[1,'letterSpacing'],'字距（像素）',lo=-16,hi=64),field(a,[1,'lineHeight'],'行高（倍）',lo=.5,hi=3),field(a,[1,'textAlign'],'文字对齐','choice',options=['left','center','right'])]
        if (owner,'counter') in tweened:
            a[1].update(prefix='',suffix='',decimals=0)
            fields += [field(a,[1,'prefix'],'计数前缀','text'),field(a,[1,'suffix'],'计数后缀','text'),field(a,[1,'decimals'],'小数位数',lo=0,hi=4,step=1)]
        add(None,'style',a,fields,'文字样式',owner+':style',new=True)
    return dict(calls=calls,items=items)
