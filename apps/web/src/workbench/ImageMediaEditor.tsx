import {useEffect,useRef,useState,type PointerEvent} from 'react';
import type {ProjectAsset,ProjectMediaEditOperation} from '@opendirector/contracts';
import {assetContentUrl} from '../client/local';
import {dragRectangle,flipSelection,imageSize,ratioRectangle,rotateSelection,type ImageTransform} from './mediaEditGeometry';
const ratios=['自由','21:9','16:9','4:3','1:1','3:4','9:16'];
export function ImageMediaEditor({asset,busy,submit}:{asset:ProjectAsset;busy:boolean;submit:(op:ProjectMediaEditOperation)=>void}){
  const image=useRef<HTMLImageElement>(null),canvas=useRef<HTMLCanvasElement>(null),stage=useRef<HTMLDivElement>(null);
  const [size,setSize]=useState({width:0,height:0}),[value,setValue]=useState<ImageTransform|null>(null),[ratio,setRatio]=useState<number|null>(null),[error,setError]=useState('');
  const drag=useRef<{pointer:number;x:number;y:number;handle:string;value:ImageTransform}|null>(null);
  const dims=value?imageSize(size.width,size.height,value.rotation):{width:1,height:1};
  useEffect(()=>{
    const el=image.current;if(!el||!value||!canvas.current||!size.width)return;
    const target=canvas.current;target.width=dims.width;target.height=dims.height;
    const ctx=target.getContext('2d');if(!ctx)return;
    ctx.clearRect(0,0,dims.width,dims.height);ctx.save();ctx.translate(dims.width/2,dims.height/2);
    ctx.scale(value.flipHorizontal?-1:1,value.flipVertical?-1:1);ctx.rotate(value.rotation*Math.PI/180);
    ctx.drawImage(el,-size.width/2,-size.height/2,size.width,size.height);ctx.restore();
  },[value?.rotation,value?.flipHorizontal,value?.flipVertical,size]);
  function start(event:PointerEvent,handle:string){
    if(!value||busy)return;event.preventDefault();event.currentTarget.setPointerCapture(event.pointerId);
    drag.current={pointer:event.pointerId,x:event.clientX,y:event.clientY,handle,value};
  }
  const r=value?.rectangle;
  const cropStyle=r?{left:`${r.x/dims.width*100}%`,top:`${r.y/dims.height*100}%`,width:`${r.width/dims.width*100}%`,height:`${r.height/dims.height*100}%`}:undefined;
  return <div className="image-media-editor">
    <img ref={image} hidden src={assetContentUrl(asset.projectId,asset.id)} onError={()=>setError('图片无法解码，请退出后重试。')}
      onLoad={()=>{const el=image.current!;const width=el.naturalWidth,height=el.naturalHeight;setSize({width,height});setValue({rotation:0,flipHorizontal:false,flipVertical:false,rectangle:{x:0,y:0,width,height}})}}/>
    {error?<p role="alert">{error}</p>:<div className="media-image-stage" ref={stage} style={{width:Math.min(760,520*dims.width/dims.height),height:Math.min(520,760*dims.height/dims.width)}}
      onPointerMove={event=>{const d=drag.current;if(!d||d.pointer!==event.pointerId||!stage.current)return;const box=stage.current.getBoundingClientRect();
        setValue({...d.value,rectangle:dragRectangle(d.value.rectangle,d.handle,(event.clientX-d.x)*dims.width/box.width,(event.clientY-d.y)*dims.height/box.height,dims.width,dims.height,ratio)})}}
      onPointerUp={()=>{drag.current=null}} onPointerCancel={()=>{drag.current=null}}>
      <canvas ref={canvas} aria-label="图片编辑预览"/>
      {r&&<div className="media-crop-mask" aria-hidden="true"><div style={cropStyle}/></div>}
      {r&&<div className="media-crop-selection" role="group" aria-label="裁剪区域" data-rectangle={`${r.x},${r.y},${r.width},${r.height}`}
        style={cropStyle}
        onPointerDown={event=>start(event,'move')}>
        <div className="media-crop-grid"/>{['nw','n','ne','e','se','s','sw','w'].map(h=><span key={h} className={`media-crop-handle handle-${h}`} role="slider"
          aria-label={`裁剪边界 ${h}`} aria-valuetext={`${r.width} × ${r.height}`} tabIndex={busy?-1:0}
          onKeyDown={event=>{const dx=event.key==='ArrowRight'?1:event.key==='ArrowLeft'?-1:0,dy=event.key==='ArrowDown'?1:event.key==='ArrowUp'?-1:0;
            if(!busy&&(dx||dy)){event.preventDefault();setValue({...value!,rectangle:dragRectangle(r,h,dx,dy,dims.width,dims.height,ratio)})}}}
          onPointerDown={event=>{event.stopPropagation();start(event,h)}}/>)}</div>}
    </div>}
    <div className="media-edit-controls" role="toolbar" aria-label="图片编辑工具">
      {ratios.map(label=><button key={label} disabled={busy||!value} aria-pressed={label==='自由'?ratio===null:ratio===Number(label.split(':')[0])/Number(label.split(':')[1])}
        onClick={()=>{const next=label==='自由'?null:Number(label.split(':')[0])/Number(label.split(':')[1]);setRatio(next);
          if(next&&value)setValue({...value,rectangle:ratioRectangle(value.rectangle,dims.width,dims.height,next)})}}>{label}</button>)}
      <span className="media-edit-divider"/>
      <button disabled={busy||!value} aria-label="左旋90°" onClick={()=>{setValue(rotateSelection(value!,size.width,size.height,-1));if(ratio)setRatio(1/ratio)}}>↶</button>
      <button disabled={busy||!value} aria-label="右旋90°" onClick={()=>{setValue(rotateSelection(value!,size.width,size.height,1));if(ratio)setRatio(1/ratio)}}>↷</button>
      <button disabled={busy||!value} onClick={()=>setValue(flipSelection(value!,size.width,size.height,true))}>水平翻转</button>
      <button disabled={busy||!value} onClick={()=>setValue(flipSelection(value!,size.width,size.height,false))}>垂直翻转</button>
      <button disabled={busy||!value} onClick={()=>{setRatio(null);setValue({rotation:0,flipHorizontal:false,flipVertical:false,rectangle:{x:0,y:0,...size}})}}>重置</button>
      <button className="media-edit-confirm" disabled={busy||!value||!!error} onClick={()=>submit({key:'image.transform',...value!})}>{busy?'提交中…':'确认'}</button>
    </div>
  </div>;
}
