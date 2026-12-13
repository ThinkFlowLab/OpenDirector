"""Fixed 2D acceptance scenes; production bundles authored through public commands."""
from copy import deepcopy
import json
from tests.support.motion_acceptance import scene
from opendirector_backend.modules.motion.program import FRAME,read_source

NAMES={'brand':'步骤六 · 品牌图文','chart':'步骤六 · 数据图表',
       'images':'步骤六 · 图片合成','transition':'步骤六 · 遮罩转场'}


def sample(kind,images=()):
    bundle=scene(image=images[0] if images else None,transparent=True)
    layers=bundle['scene']['layers'];calls=read_source(bundle['source'])
    gradient={'type':'linear','from':[0,0],'to':[560,340],
              'stops':[{'at':0,'color':'#c7000bff'},{'at':1,'color':'#5b35c0cc'}]}
    calls=[(op,[*args[:-1],deepcopy(gradient)] if op=='rect' and args[0]=='card' else args) for op,args in calls]
    calls.extend([('shadow',['card',8,12,16,'#00000080']),
                  ('tween',['card','opacity',1,0,180,240,'linear'])])
    if kind=='chart':
        calls=[c for c in calls if not(c[0]=='line' and c[1][0]=='trace')]
        path=[['M',0,55],['L',180,55],['Q',320,55,450,15],['C',650,0,850,60,1180,5]]
        calls.append(('path',['trace',path,'none','#e7d6fa',4]))
        for n in range(3):
            bar=deepcopy(layers[1]);bar.update(id=f'bar-{n}',label=f'指标 {n+1}',width=80,height=200,
                start=n*30*FRAME,sourceOut=(240-n*30)*FRAME,pose={'x':500+n*100,'y':330,'scale':1,'rotation':0})
            fill='#00a494' if n<2 else {'type':'radial','from':[40,100,0],'to':[40,100,100],
                'stops':[{'at':0,'color':'#ffffff'},{'at':1,'color':'#00a494a0'}]}
            layers.append(bar);calls.extend([('rect',[bar['id'],0,0,80,100+n*40,6,fill]),
                ('tween',[bar['id'],'zoom',.1,1,0,30,'power2.out'])])
    if kind=='images':
        if len(images)!=2:raise ValueError('图片合成样片需要两个固定图片引用')
        bundle['resources']['picture']=deepcopy(images[1])
        calls.append(('image',['card','picture',350,40,160,160]))
        calls.append(('clip',['group',[['M',40,20],['L',1240,20],['Q',1280,360,1240,700],['L',40,700],['Z']]]))
        calls.append(('tween',['group','angle',-4,4,0,240,'sine.inOut']))
    if kind=='transition':
        # Parent-local mask + child transform; blur is a whole leaf-layer effect.
        layers[0]['pose']['x']=100
        layers[3]['pose'].update(x=900,y=550)
        calls.append(('clip',['group',[['M',0,0],['L',1050,0],['C',1150,200,950,550,1050,720],['L',0,720],['Z']]]))
        calls.extend([('blur',['badge',12]),('tween',['group','offsetX',-500,0,0,60,'power2.out']),
                      ('tween',['group','offsetX',0,400,180,240,'power2.inOut'])])
    bundle['source']='export default function motion(api) { '+''.join(
        'api.'+op+'('+','.join(json.dumps(v,ensure_ascii=False) for v in args)+'); ' for op,args in calls)+'}'
    return bundle
