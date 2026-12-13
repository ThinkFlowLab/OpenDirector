"""Reusable motion scenes and public-command fixtures for controlled automated tests."""
import argparse
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
from uuid import uuid4
import wave

from opendirector_cli.client import LocalClient

ROOT=Path(__file__).resolve().parents[2]
TICKS=35280000
NAME='动效功能验收 · 统一预览与历史'


def query(client,pid,name,**payload):
    return client.query(dict(contractVersion=1,projectId=pid,query=name,payload=payload))


def command(client,pid,key,payload,versions=()):
    value=client.submit(dict(contractVersion=1,projectId=pid,operationId=str(uuid4()),command=key,
                             payload=payload,expectedVersions=list(versions)))
    if value['outcome']!='applied':raise RuntimeError(json.dumps(value,ensure_ascii=False))
    return value


def node(client,pid,nid):return query(client,pid,'node.get',nodeId=nid)['node']
def version(row):return dict(objectType='node',id=row['id'],revision=row['revision'])


def scene(width=1280,height=720,seconds=8,*,image=None,transparent=False,accent='#c7000b',revision=1):
    """Fixed, readable samples within the production two-dimensional drawing contract."""
    total=seconds*TICKS
    def layer(identity,label,w,h,x,y,*,parent=None,start=0,end=None):
        return dict(id=identity,label=label,parentId=parent,width=w,height=h,start=start*TICKS,
                    sourceIn=0,sourceOut=(seconds-start if end is None else end)*TICKS,sourceDuration=total,
                    pose=dict(x=x,y=y,scale=1,rotation=0),anchors={})
    card_w=min(560,width-80);card_h=min(340,height-100)
    layers=[layer('group','整体编组',width,height,0,0),
            layer('card','品牌卡片',card_w,card_h,(width-card_w)/2,(height-card_h)/2,parent='group'),
            layer('title','中文标题',width-80,90,40,48,parent='group'),
            layer('badge','旋转色块',90,90,width-140,height-150,parent='group'),
            layer('trace','绘制进度',width-100,60,50,height-70,parent='group')]
    calls=[('background',['transparent' if transparent else '#111720']),
           ('rect',['card',0,0,card_w,card_h,24,accent]),
           ('text',['card',28,card_h-35,26,'画布 · 助手 · 时间线','#ffffff']),
           ('text',['title',0,50,min(42,(width-80)/18),f'OpenDirector 动效 · V{revision}','#ffffff']),
           ('rect',['badge',5,5,80,80,16,'#e7d6fa']),
           ('line',['trace',[0,30,width-100,30],5,'#e7d6fa']),
           ('tween',['card','offsetX',-30,30,0,seconds*30,'sine.inOut']),
           ('tween',['card','opacity',0,1,0,30,'linear']),
           ('tween',['badge','angle',0,180,0,seconds*30,'linear']),
           ('tween',['badge','zoom',.6,1.2,0,seconds*30,'power2.out']),
           ('tween',['trace','progress',0,1,0,seconds*30,'linear'])]
    resources={}
    if image:
        resources['logo']=deepcopy(image)
        side=min(150,card_h-100)
        calls.insert(2,('image',['card','logo',(card_w-side)/2,24,side,side]))
    source='export default function motion(api) { '+''.join('api.'+op+'('+','.join(json.dumps(v,ensure_ascii=False) for v in args)+'); ' for op,args in calls)+'}'
    return dict(formatVersion=1,rendererVersion='motion-2d-v1',source=source,resources=resources,
                scene=dict(width=width,height=height,ticksPerSecond=TICKS,frameRate=dict(numerator=30,denominator=1),
                           duration=total,seed=0,layers=layers))


def save_motion(client,pid,nid,bundle):
    value=query(client,pid,'motion.get',nodeId=nid)
    command(client,pid,'motion.edit',dict(nodeId=nid,baseResultVersionId=value['resultVersionId'],
        baseSelectionRevision=node(client,pid,nid)['selectionRevision'],operation=dict(key='save',bundle=bundle)),value['expectedVersions'])
    value=query(client,pid,'motion.get',nodeId=nid)
    return command(client,pid,'motion.edit',dict(nodeId=nid,baseResultVersionId=value['resultVersionId'],
        baseSelectionRevision=node(client,pid,nid)['selectionRevision'],operation=dict(key='publish')),value['expectedVersions'])


def populate(client,pid):
    manifest=dict(projectId=pid,name=NAME,nodes={},assets={},versions={},controlledFailures=[],modelRequests=0)
    def create(kind,title,x,y):return command(client,pid,'node.create',dict(kind=kind,title=title,position=dict(x=x,y=y)))['location']['nodeId']
    def picture(title,x,y):
        nid=create('image',title,x,y)
        upload=client.upload(pid,'image',BytesIO((ROOT/'apps/web/src/assets/brand/opendirector-logo.png').read_bytes()))
        command(client,pid,'node.import_file',dict(nodeId=nid,name='OpenDirector Logo.png',importToken=upload['importToken'],incomingPolicy='reject',impactFingerprint=None),[version(node(client,pid,nid))])
        result=next(r for r in client.snapshot(pid)['resultVersions'] if r['id']==node(client,pid,nid)['currentResultVersionId'])
        command(client,pid,'node.set_visibility',dict(nodeId=nid,visible=False),[version(node(client,pid,nid))])
        return result['asset']
    logo=picture('固定 Logo 资源',120,120);manifest['assets']['logo']=logo['assetId']
    descriptions=[('landscape','横屏综合 · 三个历史版本',1280,720,100,100,False),
                  ('portrait','竖屏 · 中文与图像',720,1280,720,100,False),
                  ('transparent','方形透明 · 编组与变换',960,960,1100,100,True)]
    for key,title,w,h,x,y,transparent in descriptions:
        nid=create('motion',title,x,y);manifest['nodes'][key]=nid;manifest['versions'][key]=[]
        for revision,accent in enumerate(('#c7000b','#375ccd','#087c69') if key=='landscape' else ('#c7000b',),1):
            bundle=scene(w,h,image=logo,transparent=transparent,accent=accent,revision=revision)
            out=save_motion(client,pid,nid,bundle);rid=out['location']['resultVersionId'];manifest['versions'][key].append(rid)
        manifest['assets'][key]=next(r['asset']['assetId'] for r in client.snapshot(pid)['resultVersions'] if r['id']==rid)
    # A retained asset is browsable even after the public node deletion command.
    nid=create('motion','来源节点已删除 · 保留分镜',100,1100)
    out=save_motion(client,pid,nid,scene(image=logo,accent='#593c91'))
    rid=out['location']['resultVersionId'];manifest['assets']['orphan']=next(r['asset']['assetId'] for r in client.snapshot(pid)['resultVersions'] if r['id']==rid)
    impact=query(client,pid,'nodes.delete_preview',nodeIds=[nid])['impact']
    command(client,pid,'nodes.delete',dict(nodeIds=[nid],impactFingerprint=impact['impactFingerprint']),impact['expectedVersions'])
    # Only this dedicated copied resource is deleted; normal samples keep their Logo.
    bad=picture('受控删除资源',1600,900);nid=create('motion','异常依赖 · 应显示不可用',100,700)
    command(client,pid,'node.set_visibility',dict(nodeId=nid,visible=False),[version(node(client,pid,nid))])
    manifest['nodes']['unavailable']=nid;out=save_motion(client,pid,nid,scene(image=bad))
    manifest['assets']['unavailable']=next(r['asset']['assetId'] for r in client.snapshot(pid)['resultVersions'] if r['id']==out['location']['resultVersionId'])
    impact=query(client,pid,'assets.delete_preview',assetIds=[bad['assetId']])['impact']
    command(client,pid,'assets.delete',dict(assetIds=[bad['assetId']],impactFingerprint=impact['impactFingerprint']),impact['expectedVersions'])
    command(client,pid,'node.set_visibility',dict(nodeId=nid,visible=True),[version(node(client,pid,nid))])
    manifest['controlledFailures'].append(dict(nodeId=nid,deletedDependencyAssetId=bad['assetId']))
    nid=create('audio','音频对照 · 验证播放互斥',720,730);manifest['nodes']['audio']=nid
    sound=BytesIO()
    with wave.open(sound,'wb') as writer:
        writer.setparams((1,2,16000,0,'NONE','not compressed'));writer.writeframes(b'\0\0'*48000)
    sound.seek(0);upload=client.upload(pid,'audio',sound)
    command(client,pid,'node.import_file',dict(nodeId=nid,name='三秒静音对照.wav',importToken=upload['importToken'],incomingPolicy='reject',impactFingerprint=None),[version(node(client,pid,nid))])
    manifest['finalCursor']=client.snapshot(pid)['changeCursor']
    return manifest




