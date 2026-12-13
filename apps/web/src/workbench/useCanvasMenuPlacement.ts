import {useLayoutEffect,useState,type RefObject} from 'react';
import type {ConnectedMenu} from '../client/references';
import type {Bounds,Point,Viewport} from './viewport';
import {canvasMenuPlacement} from './menuGeometry';

interface MenuAnchor extends Point {position:Point;target?:string;referenceId?:string;connection?:ConnectedMenu}
export function useCanvasMenuPlacement(menu:MenuAnchor|null,viewport:Viewport,surface:RefObject<HTMLElement|null>,element:RefObject<HTMLDivElement|null>){
  const [measured,setMeasured]=useState<{height:number;canvas:Bounds}>(()=>({height:300,canvas:{x:0,y:0,width:innerWidth,height:innerHeight}}));
  const scale=menu&&!menu.target&&!menu.referenceId?viewport.zoom:1;
  const anchor=menu&&!menu.target&&!menu.referenceId?
    {x:measured.canvas.x+viewport.x+menu.position.x*scale,y:measured.canvas.y+viewport.y+menu.position.y*scale}:menu??{x:0,y:0};
  const placement=canvasMenuPlacement(anchor,measured.canvas,scale,measured.height,menu?.connection?.direction);
  useLayoutEffect(()=>{
    if(!menu||!element.current)return;
    const measure=()=>{
      const box=surface.current?.getBoundingClientRect();
      const x=Math.max(0,box?.left??0),y=Math.max(0,box?.top??0);
      const canvas={x,y,width:Math.max(1,Math.min(innerWidth,box?.right??innerWidth)-x),
        height:Math.max(1,Math.min(innerHeight,box?.bottom??innerHeight)-y)};
      const height=element.current!.getBoundingClientRect().height/scale;
      setMeasured(old=>old.height===height&&Object.keys(canvas).every(key=>old.canvas[key as keyof Bounds]===canvas[key as keyof Bounds])?old:{height,canvas});
    };
    measure();const observer=new ResizeObserver(measure);observer.observe(element.current);
    if(surface.current)observer.observe(surface.current);
    window.addEventListener('resize',measure);
    return ()=>{observer.disconnect();window.removeEventListener('resize',measure)};
  },[menu,scale,placement.width,placement.maxHeight,surface,element]);
  return placement;
}
