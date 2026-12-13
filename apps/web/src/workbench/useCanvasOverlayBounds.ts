import {useLayoutEffect,useState,type RefObject} from 'react';
import type {Bounds} from './viewport';
import {visibleCanvasBounds} from './canvasOverlay';

export function useCanvasOverlayBounds(element:RefObject<HTMLElement|null>){
  const [bounds,setBounds]=useState(()=>{
    const surface={x:0,y:0,width:innerWidth,height:innerHeight};
    return {surface,visible:surface};
  });
  useLayoutEffect(()=>{
    const canvas=element.current;if(!canvas)return;
    const workbench=canvas.closest('.workbench'),assistant=workbench?.querySelector<HTMLElement>('.assistant-panel');
    const measure=()=>{
      const box=canvas.getBoundingClientRect(),surface={x:box.left,y:box.top,width:box.width,height:box.height};
      // Use layout coordinates, independent of the assistant's entry animation transform.
      const assistantLeft=assistant?.classList.contains('is-open')?
        assistant.offsetLeft+(assistant.offsetParent?.getBoundingClientRect().left??0):undefined;
      const visible=visibleCanvasBounds(surface,{x:0,y:0,width:innerWidth,height:innerHeight},assistantLeft);
      const same=(a:Bounds,b:Bounds)=>a.x===b.x&&a.y===b.y&&a.width===b.width&&a.height===b.height;
      setBounds(old=>same(old.surface,surface)&&same(old.visible,visible)?old:{surface,visible});
    };
    measure();const observer=new ResizeObserver(measure);observer.observe(canvas);if(assistant)observer.observe(assistant);
    const attributes=new MutationObserver(measure);
    if(workbench)attributes.observe(workbench,{attributes:true,attributeFilter:['class','style']});
    if(assistant)attributes.observe(assistant,{attributes:true,attributeFilter:['class','style']});
    window.addEventListener('resize',measure);
    return ()=>{observer.disconnect();attributes.disconnect();window.removeEventListener('resize',measure)};
  },[element]);
  return bounds;
}
