import type {MotionCompiledCall,MotionLayerStyle,MotionNoiseEffect,MotionSampleEffect} from '@opendirector/contracts';
import {drawMotionText,type TextLine} from './typography';
import {paint} from './geometry';
import {MotionDiagnostic} from './diagnostics';

function random(seed:number,index:number,axis:number){
  let value=(seed^Math.imul(index+1,0x9e3779b1)^Math.imul(axis+1,0x85ebca6b))>>>0;
  value=Math.imul(value^(value>>>16),0x7feb352d)>>>0;value=Math.imul(value^(value>>>15),0x846ca68b)>>>0;
  return ((value^(value>>>16))>>>0)/4294967296;
}

/** Samples only frozen pixels/glyphs; the per-cell seed never depends on order. */
export function createSampleEffect(width:number,height:number,call:MotionCompiledCall,style:MotionLayerStyle,spec:MotionSampleEffect,
  images:ReadonlyMap<string,CanvasImageSource>,textCache:Map<string,TextLine[]>){
  const canvas=document.createElement('canvas');canvas.width=spec.columns;canvas.height=spec.rows;canvas.style.fontSynthesis='weight';
  const ctx=canvas.getContext('2d',{willReadFrequently:true})!;ctx.scale(spec.columns/width,spec.rows/height);
  const [,a,b,c,d,e]=call.args as [string,any,any,any,any,any];
  if(call.op==='image'){
    const image=images.get(a);if(!image)throw new MotionDiagnostic('resource','MOTION_RESOURCE_MISSING','素材采样图片不可用。',{resourceId:a});
    ctx.drawImage(image,b,c,d,e);
  }else{
    ctx.fillStyle=paint(ctx,style.color??e);drawMotionText(ctx,a,b,c,d,style,textCache);
  }
  const pixels=ctx.getImageData(0,0,spec.columns,spec.rows).data;
  type Point={x:number;y:number;dx:number;dy:number;color:string};let points:Point[]=[];
  for(let i=0;i<spec.columns*spec.rows;i++){
    const at=i*4;if(!pixels[at+3])continue;
    points.push({x:(i%spec.columns+.5)*width/spec.columns,y:(Math.floor(i/spec.columns)+.5)*height/spec.rows,
      dx:(random(spec.seed,i,0)*2-1)*spec.spread,dy:(random(spec.seed,i,1)*2-1)*spec.spread,
      color:`rgba(${pixels[at]},${pixels[at+1]},${pixels[at+2]},${pixels[at+3]/255})`});
  }
  canvas.width=canvas.height=1;
  return {draw(target:CanvasRenderingContext2D,progress:number){
    const size=Math.min(width/spec.columns,height/spec.rows)*spec.size;
    for(const point of points){
      const x=point.x+point.dx*(1-progress),y=point.y+point.dy*(1-progress);target.fillStyle=point.color;
      if(spec.shape==='circle'){target.beginPath();target.arc(x,y,size/2,0,Math.PI*2);target.fill()}
      else target.fillRect(x-size/2,y-size/2,size,size);
    }
  },dispose(){points=[]}};
}

/** A fixed seeded field, evaluated from progress each time, with exact endpoints. */
export function createNoiseEffect(spec:MotionNoiseEffect){
  const canvas=document.createElement('canvas');canvas.width=spec.columns;canvas.height=spec.rows;
  const ctx=canvas.getContext('2d')!,pixels=ctx.createImageData(spec.columns,spec.rows),field=new Float32Array(spec.columns*spec.rows);
  for(let i=0;i<field.length;i++){
    const x=(i%spec.columns+.5)/spec.columns,y=(Math.floor(i/spec.columns)+.5)/spec.rows,n=random(spec.seed,i,2);
    const direction=spec.direction==='horizontal'?x:spec.direction==='vertical'?y:spec.direction==='radial'?Math.hypot(x-.5,y-.5)/Math.SQRT1_2:n;
    field[i]=direction*(1-spec.strength)+n*spec.strength;pixels.data[i*4]=pixels.data[i*4+1]=pixels.data[i*4+2]=255;
  }
  return {mask(progress:number){
    for(let i=0;i<field.length;i++){
      const t=progress<=0?0:progress>=1?1:Math.max(0,Math.min(1,(progress-field[i])/spec.softness+.5));
      pixels.data[i*4+3]=Math.round(t*t*(3-2*t)*255);
    }
    ctx.putImageData(pixels,0,0);return canvas;
  },dispose(){canvas.width=canvas.height=1;field.fill(0)}};
}
