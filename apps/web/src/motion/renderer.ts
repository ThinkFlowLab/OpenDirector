import {gsap} from 'gsap';
import type {MotionCompiledProgram,MotionPath,MotionLayerStyle,MotionSampleEffect,MotionNoiseEffect} from '@opendirector/contracts';
import {tracePath,flattenPath,paint,pathSampler} from './geometry';
import {MotionDiagnostic} from './diagnostics';
import {createSpatialRenderer} from './spatialRenderer';
import {drawMotionText,motionColor,type TextLine} from './typography';
import {createSampleEffect,createNoiseEffect} from './sampledEffects';
export {MotionDiagnostic} from './diagnostics';

export type Matrix=readonly [number,number,number,number,number,number];
export type MotionLayer=MotionCompiledProgram['scene']['layers'][number];
/** Editor-only focus: raise a subtree without changing stored order or its internal order. */
export function motionLayerOrder(layers:readonly MotionLayer[],focusLayerId?:string|null):readonly MotionLayer[]{
  if(!focusLayerId||!layers.some(layer=>layer.id===focusLayerId))return layers;
  const children=new Map<string,MotionLayer[]>();
  for(const layer of layers)if(layer.parentId){const list=children.get(layer.parentId)??[];list.push(layer);children.set(layer.parentId,list)}
  const focused=new Set<string>(),pending=[focusLayerId];
  while(pending.length){const id=pending.pop()!;if(focused.has(id))continue;focused.add(id);for(const child of children.get(id)??[])pending.push(child.id)}
  return [...layers.filter(layer=>!focused.has(layer.id)),...layers.filter(layer=>focused.has(layer.id))];
}
const identity:Matrix=[1,0,0,1,0,0];
export function multiply(a:Matrix,b:Matrix):Matrix{
  return [a[0]*b[0]+a[2]*b[1],a[1]*b[0]+a[3]*b[1],a[0]*b[2]+a[2]*b[3],a[1]*b[2]+a[3]*b[3],a[0]*b[4]+a[2]*b[5]+a[4],a[1]*b[4]+a[3]*b[5]+a[5]];
}
export function transformPoint(m:Matrix,x:number,y:number):readonly [number,number]{return [m[0]*x+m[2]*y+m[4],m[1]*x+m[3]*y+m[5]]}
type Values={offsetX:number;offsetY:number;zoom:number;angle:number;opacity:number;progress:number;scaleX:number;scaleY:number;reveal:number;
  width?:number;height?:number;radius?:number;blur?:number;textProgress?:number;counter?:number;dashOffset?:number;color?:string;pathProgress?:number;sampleProgress?:number;noiseProgress?:number};
export type EvaluatedLayer={layer:MotionLayer;active:boolean;localTicks:number;matrix:Matrix;opacity:number;progress:number;values:Values};
const defaults:Values={offsetX:0,offsetY:0,zoom:1,angle:0,opacity:1,progress:1,scaleX:1,scaleY:1,reveal:1};

/** Public edit state can change without invalidating draw calls or GPU objects. */
export function motionStructureKey(program:MotionCompiledProgram){
  const {scene}=program;
  return JSON.stringify([program.rendererVersion,program.spatialPolicy,scene.width,scene.height,scene.seed,scene.ticksPerSecond,scene.frameRate,
    scene.layers.map(layer=>[layer.id,layer.parentId,layer.width,layer.height])]);
}

/** Consumes backend-validated instructions. It never evaluates or parses source code. */
export function createMotionEvaluator(input:MotionCompiledProgram){
  const program=structuredClone(input);let scene=program.scene,lastScene=input.scene;
  const structure=motionStructureKey(program),frameTicks=scene.ticksPerSecond/scene.frameRate.numerator;
  const layers=new Map(scene.layers.map(layer=>[layer.id,layer]));
  type Segment={key:keyof Values;from:number|string;to:number|string;start:number;end:number;ease:(t:number)=>number};
  const segments=new Map<string,Segment[]>();
  const followers=new Map(program.calls.filter(c=>c.op==='follow').map(c=>[c.args[0] as string,pathSampler(c.args[1] as MotionPath)]));
  let disposed=false;
  for(const {op,args} of program.calls){
    if(op!=='tween')continue;
    const [id,key,from,to,start,end,ease]=args as [string,keyof Values,number|string,number|string,number,number,string];
    const rows=segments.get(id)??[];rows.push({key,from,to,start,end,ease:gsap.parseEase(ease)});segments.set(id,rows);
  }
  for(const rows of segments.values())rows.sort((a,b)=>a.start-b.start);
  function at(frame:number){
    if(disposed)throw new MotionDiagnostic('evaluate','MOTION_DISPOSED','动效绘制实例已释放。',{frame});
    if(!Number.isInteger(frame)||frame<0||frame>=scene.duration/frameTicks)
      throw new MotionDiagnostic('evaluate','MOTION_FRAME_RANGE','帧号不在分镜有效区间内。',{frame});
    const result=new Map<string,EvaluatedLayer>(),visiting=new Set<string>();
    function evaluate(id:string):EvaluatedLayer{
      const previous=result.get(id);if(previous)return previous;
      if(visiting.has(id))throw new MotionDiagnostic('evaluate','MOTION_LAYER_CYCLE','图层编组存在循环。',{layerId:id,frame});
      const layer=layers.get(id);if(!layer)throw new MotionDiagnostic('evaluate','MOTION_LAYER_ID','图层不存在。',{layerId:id,frame});
      visiting.add(id);
      const parent=layer.parentId?evaluate(layer.parentId):null,parentTicks=parent?parent.localTicks:frame*frameTicks;
      const localTicks=layer.sourceIn+parentTicks-layer.start;
      const active=(!parent||parent.active)&&localTicks>=layer.sourceIn&&localTicks<layer.sourceOut;
      // Evaluate segments from source time, never from the previous seek state.
      const state={...defaults},seen=new Set<keyof Values>(),localFrame=localTicks/frameTicks;
      for(const segment of segments.get(id)??[]){
        const {key,from,to,start,end,ease}=segment;
        if(localFrame<start){if(!seen.has(key))Object.assign(state,{[key]:from})}
        else{
          const amount=ease(Math.min(1,(localFrame-start)/(end-start)));
          Object.assign(state,{[key]:typeof from==='string'?motionColor(from,to as string,amount):from+((to as number)-from)*amount});
        }
        seen.add(key);
      }
      const follow=followers.get(id);if(follow){const [x,y]=follow(state.pathProgress??0);state.offsetX=x;state.offsetY=y}
      const scale=layer.pose.scale*state.zoom,angle=(layer.pose.rotation+state.angle)*Math.PI/180;
      const cx=layer.width/2,cy=layer.height/2,sx=scale*state.scaleX,sy=scale*state.scaleY;
      const a=Math.cos(angle)*sx,b=Math.sin(angle)*sx,c=-Math.sin(angle)*sy,d=Math.cos(angle)*sy;
      // Pose translation denotes the unrotated top-left; rotate around its scaled centre.
      const local:Matrix=[a,b,c,d,layer.pose.x+state.offsetX+cx*sx-a*cx-c*cy,
        layer.pose.y+state.offsetY+cy*sy-b*cx-d*cy];
      const value={layer,active,localTicks,matrix:multiply(parent?.matrix??identity,local),
        opacity:(parent?.opacity??1)*state.opacity,progress:state.progress,values:state};
      result.set(id,value);visiting.delete(id);return value;
    }
    return scene.layers.map(layer=>evaluate(layer.id));
  }
  function updateScene(next:MotionCompiledProgram['scene']){
    if(disposed)throw new MotionDiagnostic('evaluate','MOTION_DISPOSED','动效绘制实例已释放。');
    if(next===lastScene)return;
    if(motionStructureKey({...program,scene:next})!==structure)
      throw new MotionDiagnostic('evaluate','MOTION_STRUCTURE_CHANGED','绘制结构已变化，需要重新创建实例。');
    scene=structuredClone(next);lastScene=next;program.scene=scene;layers.clear();
    for(const layer of scene.layers)layers.set(layer.id,layer);
  }
  return {program,at,updateScene,dispose(){disposed=true;segments.clear();followers.clear()}};
}

function stroke(ctx:CanvasRenderingContext2D,points:number[],thickness:number,color:string|CanvasGradient,progress:number){
  const lengths:number[]=[];let total=0;
  for(let i=2;i<points.length;i+=2){const length=Math.hypot(points[i]-points[i-2],points[i+1]-points[i-1]);lengths.push(length);total+=length}
  let remaining=total*progress;if(remaining<=0)return;
  ctx.lineWidth=thickness;ctx.strokeStyle=color;ctx.lineCap='round';ctx.lineJoin='round';ctx.beginPath();ctx.moveTo(points[0],points[1]);
  for(let i=0;i<lengths.length&&remaining>0;i++){
    const at=i*2,length=lengths[i];if(!length)continue;const part=Math.min(1,remaining/length);
    ctx.lineTo(points[at]+(points[at+2]-points[at])*part,points[at+1]+(points[at+3]-points[at+1])*part);remaining-=length;
  }
  ctx.stroke();
}

export function createMotionPainter(canvas:HTMLCanvasElement,program:MotionCompiledProgram,images:ReadonlyMap<string,CanvasImageSource>=new Map()){
  // Use the fixed regular font with optional synthetic bold, isolated from CSS
  // so preview, candidate probes and exported frames select the same glyphs.
  canvas.style.fontSynthesis='weight';
  const context=canvas.getContext('2d',{alpha:true});
  if(!context)throw new MotionDiagnostic('draw','MOTION_CONTEXT','无法创建二维绘制环境。');
  const evaluator=createMotionEvaluator(program);let scene=evaluator.program.scene;
  let disposed=false;
  let buffer:HTMLCanvasElement|null=null;
  const spatial=program.calls.some(call=>call.op==='viewport')?createSpatialRenderer(program,images):null;
  const calls=new Map<string,MotionCompiledProgram['calls']>();
  const pathCache=new Map<MotionPath,{paths:number[][];lengths:number[];total:number}>();
  const clips=new Map<string,MotionPath>(),blurs=new Map<string,number>(),shadows=new Map<string,[number,number,number,string]>();
  const styles=new Map<string,MotionLayerStyle>(),textCache=new Map<string,TextLine[]>();
  const sampleSpecs=new Map<string,MotionSampleEffect>(),samples=new Map<string,ReturnType<typeof createSampleEffect>>(),noises=new Map<string,ReturnType<typeof createNoiseEffect>>();
  for(const call of evaluator.program.calls){
    if(call.op==='background'||call.op==='tween'||call.op==='object'||call.op==='spatial'||call.op==='follow')continue;
    if(call.op==='clip'){clips.set(call.args[0] as string,call.args[1] as MotionPath);continue}
    if(call.op==='style'){styles.set(call.args[0] as string,call.args[1] as MotionLayerStyle);continue}
    if(call.op==='sample'){sampleSpecs.set(call.args[0] as string,call.args[1] as MotionSampleEffect);continue}
    if(call.op==='noise'){noises.set(call.args[0] as string,createNoiseEffect(call.args[1] as MotionNoiseEffect));continue}
    if(call.op==='blur'){blurs.set(call.args[0] as string,call.args[1] as number);continue}
    if(call.op==='shadow'){shadows.set(call.args[0] as string,call.args.slice(1) as [number,number,number,string]);continue}
    if(call.op==='path'){
      const path=call.args[1] as MotionPath,paths=flattenPath(path),lengths=paths.map(p=>{
        let length=0;for(let i=2;i<p.length;i+=2)length+=Math.hypot(p[i]-p[i-2],p[i+1]-p[i-1]);return length;
      });pathCache.set(path,{paths,lengths,total:lengths.reduce((a,b)=>a+b,0)});
    }
    const id=call.args[0] as string;calls.set(id,[...(calls.get(id)??[]),call]);
  }
  for(const [id,spec] of sampleSpecs){const layer=scene.layers.find(v=>v.id===id)!;
    samples.set(id,createSampleEffect(layer.width,layer.height,calls.get(id)![0],styles.get(id)??{},spec,images,textCache))}
  function draw(frame:number,options:{focusLayerId?:string|null}={}){
    const started=performance.now(),layers=evaluator.at(frame),ctx=context!;
    if(!canvas.width||!canvas.height||canvas.width>4096||canvas.height>4096||canvas.width*canvas.height>8294400)
      throw new MotionDiagnostic('draw','MOTION_CANVAS_SIZE','绘制尺寸超出当前支持范围。',{frame});
    ctx.setTransform(1,0,0,1,0,0);ctx.globalAlpha=1;ctx.clearRect(0,0,canvas.width,canvas.height);
    const background=evaluator.program.calls[0].args[0] as string;
    if(background!=='transparent'){ctx.fillStyle=background;ctx.fillRect(0,0,canvas.width,canvas.height)}
    const evaluated=new Map(layers.map(item=>[item.layer.id,item]));
    const setLocal=(target:CanvasRenderingContext2D,item:EvaluatedLayer,padding=0)=>{
      target.setTransform(canvas.width/scene.width,0,0,canvas.height/scene.height,padding,padding);target.transform(...item.matrix);
    };
    for(const layer of motionLayerOrder(scene.layers,options.focusLayerId)){
      const item=evaluated.get(layer.id)!;
      if(!item.active||item.opacity<=0)continue;
      const noise=noises.get(item.layer.id),noiseProgress=item.values.noiseProgress??1;
      if(noise&&noiseProgress<=0)continue;
      ctx.save();let drawing=ctx;
      try{
        const sx=canvas.width/scene.width,sy=canvas.height/scene.height;
        const effectScale=Math.max(Math.hypot(item.matrix[0]*sx,item.matrix[1]*sy),Math.hypot(item.matrix[2]*sx,item.matrix[3]*sy));
        // Clips live in each owner's local coordinates and follow its time/pose.
        for(let owner:EvaluatedLayer|undefined=item;owner;owner=owner.layer.parentId?evaluated.get(owner.layer.parentId):undefined){
          const clip=clips.get(owner.layer.id);if(clip){setLocal(ctx,owner);tracePath(ctx,clip);ctx.clip()}
          if(owner.values.reveal<1){setLocal(ctx,owner);ctx.beginPath();const vertical=styles.get(owner.layer.id)?.clipDirection==='vertical';
            ctx.rect(0,0,owner.layer.width*(vertical?1:owner.values.reveal),owner.layer.height*(vertical?owner.values.reveal:1));ctx.clip()}
        }
        const blur=item.values.blur??blurs.get(layer.id)??0,style=styles.get(layer.id)??{};
        const offscreenEffect=blur>0||!!noise&&noiseProgress<1;
        const padding=Math.ceil(blur*effectScale*3);
        if(offscreenEffect){
          if(blur*effectScale>256||(canvas.width+padding*2)*(canvas.height+padding*2)>8294400)
            throw new MotionDiagnostic('draw','MOTION_EFFECT_BUDGET','模糊半径或离屏画面面积超过绘制预算。',{layerId:layer.id,frame});
          if(blur>0&&!('filter' in ctx))throw new MotionDiagnostic('draw','MOTION_FILTER_UNAVAILABLE','当前绘制环境不支持图层模糊。',{layerId:layer.id,frame});
          buffer??=document.createElement('canvas');
          if(buffer.width!==canvas.width+padding*2||buffer.height!==canvas.height+padding*2){buffer.width=canvas.width+padding*2;buffer.height=canvas.height+padding*2}
          buffer.style.fontSynthesis='weight';
          const offscreen=buffer.getContext('2d',{alpha:true});if(!offscreen)throw Error('离屏绘制不可用。');
          offscreen.setTransform(1,0,0,1,0,0);offscreen.clearRect(0,0,buffer.width,buffer.height);drawing=offscreen;drawing.save();
        }
        setLocal(drawing,item,offscreenEffect?padding:0);drawing.globalAlpha=offscreenEffect?1:item.opacity;
        drawing.setLineDash(style.dash??[]);drawing.lineDashOffset=item.values.dashOffset??0;
        const shadow=shadows.get(layer.id);
        if(shadow){
          if(shadow[2]*effectScale>256)throw new MotionDiagnostic('draw','MOTION_EFFECT_BUDGET','变换后的阴影半径超过 256 个输出像素。',{layerId:layer.id,frame});
          drawing.shadowOffsetX=(item.matrix[0]*shadow[0]+item.matrix[2]*shadow[1])*sx;
          drawing.shadowOffsetY=(item.matrix[1]*shadow[0]+item.matrix[3]*shadow[1])*sy;
          drawing.shadowBlur=shadow[2]*effectScale;drawing.shadowColor=shadow[3];
        }
        const sample=samples.get(layer.id),spec=sampleSpecs.get(layer.id),progress=item.values.sampleProgress??1;
        const originalAlpha=drawing.globalAlpha,settle=spec?.settle?Math.max(0,Math.min(1,(progress-.85)/.15)):0;
        if(sample&&settle<1){drawing.globalAlpha=originalAlpha*(1-settle);sample.draw(drawing,progress);drawing.globalAlpha=originalAlpha}
        for(const {op,args} of !sample||settle>0?calls.get(layer.id)??[]:[]){
          if(sample)drawing.globalAlpha=originalAlpha*settle;
          const [,a,b,c,d,e,f]=args as [string,any,any,any,any,any,any];
          const ctx=drawing;
          switch(op){
            case 'viewport':{
              const image=spatial!.draw(layer.id,item.localTicks/(scene.ticksPerSecond/30),Math.max(1,Math.round(layer.width*effectScale)),Math.max(1,Math.round(layer.height*effectScale)));
              ctx.drawImage(image,0,0,layer.width,layer.height);break;
            }
            case 'rect':{const w=item.values.width??c,h=item.values.height??d,r=Math.min(item.values.radius??e,w/2,h/2);
              ctx.fillStyle=paint(ctx,item.values.color??style.color??f);ctx.beginPath();ctx.roundRect(a,b,w,h,r);ctx.fill();break}
            case 'oval':ctx.fillStyle=paint(ctx,item.values.color??style.color??e);ctx.beginPath();ctx.ellipse(a,b,c,d,0,0,Math.PI*2);ctx.fill();break;
            case 'text':{
              let text=item.values.counter===undefined?d:(style.prefix??'')+item.values.counter.toFixed(style.decimals??0)+(style.suffix??'');
              if(item.values.textProgress!==undefined){const units=style.textUnit==='word'?(String(text).match(/\S+\s*|\s+/gu)??[]):Array.from(String(text));
                text=units.slice(0,Math.floor(units.length*item.values.textProgress)).join('')}
              ctx.fillStyle=paint(ctx,item.values.color??style.color??e);drawMotionText(ctx,a,b,c,text,style,textCache);break;
            }
            case 'line':stroke(ctx,a,b,paint(ctx,item.values.color??style.color??c),item.progress);break;
            case 'path':{
              tracePath(ctx,a);if(b!=='none'){ctx.fillStyle=paint(ctx,item.values.color??style.color??b);ctx.fill()}
              if(c!=='none'){
                const {paths,lengths,total}=pathCache.get(a)!;
                let remaining=total*item.progress;
                paths.forEach((p,i)=>{if(lengths[i]>0&&remaining>0)stroke(ctx,p,d,paint(ctx,item.values.color??style.color??c),Math.min(1,remaining/lengths[i]));remaining-=lengths[i]});
              }
              break;
            }
            case 'image':{
              const image=images.get(a);if(!image)throw new MotionDiagnostic('resource','MOTION_RESOURCE_MISSING','动效图片尚未就绪。',{layerId:layer.id,frame,resourceId:a});
              ctx.drawImage(image,b,c,d,e);break;
            }
            case 'rayburst':{
              if(item.progress<=0)break;ctx.fillStyle=paint(ctx,item.values.color??style.color??e);
              for(let i=0;i<d;i++){const angle=i*Math.PI*2/d,radius=(.55+(i%3)*.13)*c*item.progress;
                ctx.beginPath();ctx.arc(a+Math.cos(angle)*radius,b+Math.sin(angle)*radius,1.5+(i%4),0,Math.PI*2);ctx.fill()}
              break;
            }
            default:throw new MotionDiagnostic('draw','MOTION_CAPABILITY_UNAVAILABLE','绘制指令尚未接入。',{layerId:layer.id,frame});
          }
        }
        if(noise&&noiseProgress<1){
          drawing.save();drawing.globalCompositeOperation='destination-in';drawing.globalAlpha=1;drawing.shadowColor='transparent';drawing.shadowBlur=0;drawing.shadowOffsetX=drawing.shadowOffsetY=0;
          drawing.drawImage(noise.mask(noiseProgress),0,0,layer.width,layer.height);drawing.restore();
        }
        if(offscreenEffect){
          drawing.restore();drawing=ctx;
          ctx.setTransform(1,0,0,1,0,0);ctx.globalAlpha=item.opacity;if(blur>0)ctx.filter=`blur(${blur*effectScale}px)`;ctx.drawImage(buffer!,-padding,-padding);
        }
      }catch(error){if(error instanceof MotionDiagnostic){error.detail={layerId:layer.id,frame,...error.detail};throw error}throw new MotionDiagnostic('draw','MOTION_DRAW_FAILED',error instanceof Error?error.message:'绘制失败。',{layerId:layer.id,frame})}
      finally{if(drawing!==ctx)drawing.restore();ctx.restore()}
    }
    return {frame,elapsedMs:performance.now()-started,layers};
  }
  return {draw,updateScene(next:MotionCompiledProgram['scene']){evaluator.updateScene(next);scene=evaluator.program.scene},
    dispose:()=>{if(disposed)return;disposed=true;spatial?.dispose();evaluator.dispose();pathCache.clear();styles.clear();textCache.clear();for(const v of samples.values())v.dispose();for(const v of noises.values())v.dispose();samples.clear();noises.clear();sampleSpecs.clear();if(buffer){buffer.width=1;buffer.height=1;buffer=null}context.setTransform(1,0,0,1,0,0);context.clearRect(0,0,canvas.width,canvas.height)}};
}

/** Same bounded review anchors as the backend; preserve them when thinning probes. */
export function motionReviewFrames(frameCount:number,maximum=7){
  if(!Number.isInteger(maximum)||maximum<2)throw new Error('视觉采样至少为 2。');
  return [...new Set(Array.from({length:maximum},(_,i)=>Math.round((frameCount-1)*i/(maximum-1))))].sort((a,b)=>a-b);
}

/** Bounded representative frames, all within the half-open scene interval. */
export function motionProbeFrames(program:MotionCompiledProgram,maximum=24){
  if(!Number.isInteger(maximum)||maximum<2)throw new Error('试绘帧预算至少为 2。');
  const {scene}=program,ticks=scene.ticksPerSecond/scene.frameRate.numerator,last=scene.duration/ticks-1;
  const anchors=new Set(motionReviewFrames(last+1,Math.min(7,maximum))),candidates=new Set<number>(anchors);
  function visit(layer:MotionLayer,parentStart:number,parentIn:number){
    const start=parentStart+(layer.start-parentIn)/ticks,end=start+(layer.sourceOut-layer.sourceIn)/ticks;
    for(const frame of [start,start-1,end-1,end])if(Number.isInteger(frame)&&frame>=0&&frame<=last)candidates.add(frame);
    for(const call of program.calls)if((call.op==='tween'||call.op==='spatial')&&call.args[0]===layer.id){
      for(const boundary of call.op==='tween'?[call.args[4],call.args[5]]:[call.args[5],call.args[6]]){
        const frame=start+(Number(boundary)*ticks-layer.sourceIn)/ticks;
        for(const at of [frame-1,frame])if(Number.isInteger(at)&&at>=0&&at<=last)candidates.add(at);
      }
    }
    for(const child of scene.layers)if(child.parentId===layer.id)visit(child,start,layer.sourceIn);
  }
  for(const layer of scene.layers)if(layer.parentId===null)visit(layer,0,0);
  const frames=[...candidates].sort((a,b)=>a-b);
  if(frames.length<=maximum)return frames;
  const extras=frames.filter(v=>!anchors.has(v)),slots=maximum-anchors.size;
  const chosen=extras.length<=slots?extras:slots>1?Array.from({length:slots},(_,i)=>extras[Math.round(i*(extras.length-1)/(slots-1))]):slots?[extras[Math.floor(extras.length/2)]]:[];
  return [...new Set([...anchors,...chosen])].sort((a,b)=>a-b);
}
