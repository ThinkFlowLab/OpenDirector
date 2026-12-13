import type {MotionLayerStyle} from '@opendirector/contracts';
import {MotionDiagnostic} from './diagnostics';

export type TextLine={text:string;width:number};
export function layoutMotionText(ctx:CanvasRenderingContext2D,text:string,style:MotionLayerStyle,cache:Map<string,TextLine[]>){
  const spacing=style.letterSpacing??0,width=style.wrapWidth;
  const key=JSON.stringify([ctx.font,text,spacing,width]);
  const existing=cache.get(key);if(existing)return existing;
  const measure=(value:string)=>spacing?Array.from(value).reduce((total,char)=>total+ctx.measureText(char).width,0)+Math.max(0,Array.from(value).length-1)*spacing:ctx.measureText(value).width;
  const lines:TextLine[]=[];
  for(const paragraph of text.split('\n')){
    let line='';
    for(const char of Array.from(paragraph)){
      if(width&&line&&measure(line+char)>width){lines.push({text:line,width:measure(line)});line=''}
      line+=char;
    }
    lines.push({text:line,width:measure(line)});
  }
  if(lines.length>64)throw new MotionDiagnostic('draw','MOTION_TEXT_LAYOUT_BUDGET','文字换行超过 64 行，请减少文案或增加换行宽度。');
  if(cache.size>=128)cache.delete(cache.keys().next().value!);
  cache.set(key,lines);return lines;
}

export function drawMotionText(ctx:CanvasRenderingContext2D,x:number,y:number,size:number,text:string,style:MotionLayerStyle,cache:Map<string,TextLine[]>){
  ctx.font=`${style.fontWeight??700} ${size}px OpenDirectorMotion,sans-serif`;ctx.textBaseline='alphabetic';
  const lines=layoutMotionText(ctx,text,style,cache),spacing=style.letterSpacing??0,align=style.textAlign??'left';
  ctx.textAlign='left';
  for(let i=0;i<lines.length;i++){
    const line=lines[i],start=x-(align==='center'?line.width/2:align==='right'?line.width:0),baseline=y+i*size*(style.lineHeight??1.2);
    if(!spacing)ctx.fillText(line.text,start,baseline);
    else{let at=start;for(const char of Array.from(line.text)){ctx.fillText(char,at,baseline);at+=ctx.measureText(char).width+spacing}}
  }
}

/** Straight RGBA channel interpolation; browser-independent, no CSS parsing. */
export function motionColor(from:string,to:string,amount:number){
  const a=from.length===7?from+'ff':from,b=to.length===7?to+'ff':to;
  return '#'+[1,3,5,7].map(i=>Math.round(parseInt(a.slice(i,i+2),16)+(parseInt(b.slice(i,i+2),16)-parseInt(a.slice(i,i+2),16))*amount).toString(16).padStart(2,'0')).join('');
}
