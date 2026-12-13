"""Read-only advisory projection of checked 2D clocks/transforms, never a painter.

Scalar easing matches the registered GSAP subset (parity-tested). Counts are
potentially visible layers/text, not OCR, occlusion or semantic importance.
"""
from collections import Counter,defaultdict
from math import cos,sin,pi,hypot,isfinite
from .program import FRAME


def review_frames(frame_count,maximum=7):
    last=frame_count-1
    if maximum<2:raise ValueError('At least two review frames are required')
    return sorted({int(last*i/(maximum-1)+.5) for i in range(maximum)})


def ease(name,t):
    if name=='linear':return t
    if name=='power2.out':return 1-(1-t)**3
    if name=='power3.out':return 1-(1-t)**4
    if name=='power2.inOut':return (2*t)**3/2 if t<.5 else 1-(2*(1-t))**3/2
    if name=='sine.out':return sin(t*pi/2)
    if name=='sine.inOut':return (1-cos(t*pi))/2
    if name=='expo.out':
        q=1-t
        return 1-(2**(-10*t)*q+q**6*t)
    raise ValueError('Unregistered motion ease')


def multiply(p,m):
    a,b,c,d,e,f=p;A,B,C,D,E,F=m
    return (a*A+c*B,b*A+d*B,a*C+c*D,b*C+d*D,a*E+c*F+e,b*E+d*F+f)


def projector(program):
    layers={v['id']:v for v in program['scene']['layers']};segments=defaultdict(list)
    for call in program['calls']:
        if call['op']=='tween':segments[call['args'][0]].append(call['args'][1:])
    for rows in segments.values():rows.sort(key=lambda v:v[3])
    def at(frame):
        result={}
        def evaluate(identity):
            if identity in result:return result[identity]
            layer=layers[identity];parent=evaluate(layer['parentId']) if layer['parentId'] else None
            tick=layer['sourceIn']+(parent['localTicks'] if parent else frame*FRAME)-layer['start']
            values=dict(offsetX=0,offsetY=0,zoom=1,scaleX=1,scaleY=1,angle=0,opacity=1,reveal=1,textProgress=1)
            seen=set()
            for key,initial,final,start,end,curve in segments[identity]:
                if not isinstance(initial,(int,float)):continue
                if tick/FRAME<start:
                    if key not in seen:values[key]=initial
                else:values[key]=initial+(final-initial)*ease(curve,min(1,(tick/FRAME-start)/(end-start)))
                seen.add(key)
            pose=layer['pose'];scale=pose['scale']*values['zoom'];sx=scale*values['scaleX'];sy=scale*values['scaleY'];angle=(pose['rotation']+values['angle'])*pi/180
            a,b,c,d=cos(angle)*sx,sin(angle)*sx,-sin(angle)*sy,cos(angle)*sy;cx,cy=layer['width']/2,layer['height']/2
            matrix=multiply(parent['matrix'] if parent else (1,0,0,1,0,0),(a,b,c,d,pose['x']+values['offsetX']+cx*sx-a*cx-c*cy,pose['y']+values['offsetY']+cy*sy-b*cx-d*cy))
            state=dict(localTicks=tick,active=(parent is None or parent['active']) and layer['sourceIn']<=tick<layer['sourceOut'],
                opacity=(parent['opacity'] if parent else 1)*values['opacity'],matrix=matrix,values=values)
            result[identity]=state;return state
        for identity in layers:evaluate(identity)
        return result
    return at


def analyze(program,frames):
    scene=program['scene'];layers={v['id']:v for v in scene['layers']};parents={v['parentId'] for v in layers.values() if v['parentId']};draws=Counter();texts=[];follow=set();opacity=set()
    for call in program['calls']:
        op,a=call['op'],call['args']
        if op in {'rect','oval','path','line','image','text','rayburst','viewport'}:draws[a[0]]+=1
        if op=='text':texts.append(a)
        if op=='follow':follow.add(a[0])
        if op=='tween' and a[1]=='opacity':opacity.add(a[0])
    for identity in layers:
        parent=layers[identity]['parentId']
        while parent:
            if parent in follow:follow.add(identity);break
            parent=layers[parent]['parentId']
    at=projector(program);short_scale=1080/min(scene['width'],scene['height']);sampled=[];small={};padding=Counter();active_counts=Counter();shown=Counter();small_samples=Counter();text_samples=Counter()
    last=scene['duration']//FRAME-1
    # Extra scalar-only samples do not request extra PNGs or rendering sessions.
    analysis_frames=sorted(set(frames)|{round(last*i/30) for i in range(31)})
    for frame in analysis_frames:
        states=at(frame);visible=set()
        for identity,state in states.items():
            if not state['active']:continue
            active_counts[identity]+=1
            if state['values']['opacity']<=.001:padding[identity]+=1
            else:shown[identity]+=1
            if state['opacity']<.8 or state['values']['reveal']<.8:continue
            layer=layers[identity];a,b,c,d,e,f=state['matrix'];w,h=layer['width'],layer['height']
            corners=[(a*x+c*y+e,b*x+d*y+f) for x,y in [(0,0),(w,0),(0,h),(w,h)]]
            if identity not in follow and (max(x for x,y in corners)<=0 or min(x for x,y in corners)>=scene['width'] or max(y for x,y in corners)<=0 or min(y for x,y in corners)>=scene['height']):continue
            parent=layer['parentId'];masked=False
            while parent:
                if states[parent]['values']['reveal']<.8:masked=True;break
                parent=layers[parent]['parentId']
            if masked:continue
            visible.add(identity)
        sizes=[];small_count=0;visible_texts=0;small_ids=set();text_ids=set()
        for a in texts:
            identity=a[0];state=states[identity]
            if identity not in visible or state['values']['textProgress']<.8:continue
            size=a[3]*hypot(state['matrix'][2],state['matrix'][3])*short_scale
            if not isfinite(size) or size<1:continue
            visible_texts+=1;sizes.append(size);text_ids.add(identity)
            if size<18:
                small_count+=1;small_ids.add(identity)
                previous=small.get(identity)
                if previous is None or size<previous['sizePx']:small[identity]=dict(layerId=identity,sizePx=round(size,2),frame=frame)
        small_samples.update(small_ids);text_samples.update(text_ids)
        if frame in frames:sampled.append(dict(frame=frame,visibleLayers=len(visible-parents),visibleTextCalls=visible_texts,smallTextCalls=small_count,
            minTextSizePx=round(min(sizes),2) if sizes else None,maxTextSizePx=round(max(sizes),2) if sizes else None))
    padded=[]
    for identity in layers:
        layer=layers[identity];parent=layers.get(layer['parentId']);span=parent['sourceDuration'] if parent else scene['duration']
        if identity not in opacity or not shown[identity] or active_counts[identity]<4:continue
        if layer['start']!=0 or layer['sourceOut']-layer['sourceIn']!=span:continue
        if padding[identity]/active_counts[identity]<.25:continue
        padded.append(identity)
    # Prefer the stage group; don't repeat its inherited padding on every child.
    roots=[]
    for identity in padded:
        parent=layers[identity]['parentId'];covered=False
        while parent:
            if parent in padded:covered=True;break
            parent=layers[parent]['parentId']
        if not covered:roots.append(identity)
    roots.sort(key=lambda k:(k not in parents,-padding[k]/active_counts[k]))
    # Resolve effective scene windows through parent crops/source offsets.
    windows={}
    def window(identity):
        if identity in windows:return windows[identity]
        layer=layers[identity];parent=window(layer['parentId']) if layer['parentId'] else (0,scene['duration'],0)
        lo=max(parent[0],layer['start']-parent[2]);hi=min(parent[1],layer['start']-parent[2]+layer['sourceOut']-layer['sourceIn'])
        value=(lo,hi,parent[2]+layer['sourceIn']-layer['start']);windows[identity]=value;return value
    for identity in layers:window(identity)
    metrics=dict(groupCount=len(parents),leafLayerCount=len(layers)-len(parents),callCount=len(program['calls']),drawCalls=sum(draws.values()),
        singleDrawLeafLayers=sum(n==1 and k not in parents for k,n in draws.items()),
        fullSpanLayerCount=sum(v[0]==0 and v[1]==scene['duration'] for v in windows.values()),
        referenceShortSide=1080,frames=sampled)
    return metrics,sorted((v for k,v in small.items() if small_samples[k]>=max(2,text_samples[k]*.2)),key=lambda v:v['sizePx']),roots
