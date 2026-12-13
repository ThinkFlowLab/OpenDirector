"""Pure adapter-owned size hints, never provider requests or media facts."""
from math import sqrt

SCALE = .4
IMAGE_KEY = 'minimax.image.parameters.v1'
VIDEO_KEY = 'minimax.video.parameters.v1'
IMAGE_RATIOS = ['auto','1:1','3:4','16:9','4:3','9:16','2:3','3:2','21:9']
VIDEO_RATIOS = ['adaptive','21:9','16:9','4:3','1:1','3:4','9:16']


def display_size(metadata):
    if 'displaySize' in metadata:
        return metadata['displaySize']['width'],metadata['displaySize']['height']
    width,height=metadata['width'],metadata['height']
    display=metadata.get('displayAspectRatio')
    if display:
        ratio=display['numerator']/display['denominator']
        # Older facts recorded rotation only through DAR. Preserve the display
        # direction; non-square pixels conventionally adjust the coded width.
        if abs(ratio-height/width)<1e-9 and abs(ratio-width/height)>1e-9:
            width,height=height,width
        else:width=height*ratio
    return width,height


def estimate(kind,parameters=None,reference=None):
    p=parameters or {}
    if kind=='motion':
        from ..motion.parameters import estimate as motion_estimate
        return motion_estimate(p)
    if kind=='image':
        ratio=p.get('aspect_ratio','auto');area=p.get('area','1K')
        if not isinstance(ratio,str) or ratio not in IMAGE_RATIOS:ratio='auto'
        if not isinstance(area,str):area='1K'
        side={'1K':1024,'2K':2048,'4K':4096}.get(area,1024)
        if ratio=='auto':return {'width':side,'height':side,'basis':'placeholder'}
        a,b=map(int,ratio.split(':'));r=a/b
        documented={('2K','4:3'):(2368,1760),('2K','3:4'):(1760,2368),
            ('2K','16:9'):(2720,1536),('2K','9:16'):(1536,2720),
            ('4K','4:3'):(4736,3552),('4K','3:4'):(3552,4736),
            ('4K','16:9'):(5472,3072),('4K','9:16'):(3072,5472)}
        w,h=documented.get((area,ratio),(round(side*sqrt(r)),round(side/sqrt(r))))
        return {'width':w,'height':h,'basis':'estimated'}
    ratio=p.get('ratio','16:9');basis='estimated'
    if not isinstance(ratio,str) or ratio not in VIDEO_RATIOS:ratio='16:9'
    if ratio=='adaptive':
        if reference:
            w,h=display_size(reference);r=w/h
        else:r=16/9;basis='placeholder'
    else:
        a,b=map(int,ratio.split(':'));r=a/b
    resolution=p.get('resolution','768P')
    short={'480P':480,'768P':768,'2K':1536}.get(resolution,768) if isinstance(resolution,str) else 768
    return {'width':short*max(1,r),'height':short*max(1,1/r),'basis':basis}


def rules(kind,reference=None):
    keys=['aspect_ratio','area'] if kind=='image' else ['ratio','resolution']
    ratios=IMAGE_RATIOS if kind=='image' else VIDEO_RATIOS
    levels=['1K','2K','4K'] if kind=='image' else ['480P','768P','2K']
    return {'parameterKeys':keys,'presets':[{'selection':[ratio,level],**estimate(kind,dict(zip(keys,[ratio,level])),reference)}
        for ratio in ratios for level in levels]}
