export const CAPTURE_FRAME_LIMIT=5;
export interface Rect {x:number;y:number;width:number;height:number}
export interface ImageTransform {rotation:0|90|180|270;flipHorizontal:boolean;flipVertical:boolean;rectangle:Rect}
export const clamp=(v:number,a:number,b:number)=>Math.min(b,Math.max(a,v));
export function imageSize(width:number,height:number,rotation:number){return rotation%180?{width:height,height:width}:{width,height}}
export function rotateSelection(value:ImageTransform,width:number,height:number,direction:1|-1):ImageTransform{
  const size=imageSize(width,height,value.rotation),r=value.rectangle;
  // Reflection composition swaps axes when the entire displayed image rotates.
  return {rotation:((value.rotation+direction*90+360)%360) as ImageTransform['rotation'],
    flipHorizontal:value.flipVertical,flipVertical:value.flipHorizontal,rectangle:direction===1?
      {x:size.height-r.y-r.height,y:r.x,width:r.height,height:r.width}:
      {x:r.y,y:size.width-r.x-r.width,width:r.height,height:r.width}};
}
export function flipSelection(value:ImageTransform,width:number,height:number,horizontal:boolean):ImageTransform{
  const size=imageSize(width,height,value.rotation),r=value.rectangle;
  return {...value,flipHorizontal:horizontal?!value.flipHorizontal:value.flipHorizontal,flipVertical:horizontal?value.flipVertical:!value.flipVertical,
    rectangle:{...r,...(horizontal?{x:size.width-r.x-r.width}:{y:size.height-r.y-r.height})}};
}
export function ratioRectangle(r:Rect,width:number,height:number,ratio:number):Rect{
  let w=r.width,h=w/ratio;if(h>r.height){h=r.height;w=h*ratio}
  w=Math.max(1,Math.round(w));h=Math.max(1,Math.round(h));
  return {x:clamp(Math.round(r.x+(r.width-w)/2),0,width-w),y:clamp(Math.round(r.y+(r.height-h)/2),0,height-h),width:w,height:h};
}
export function dragRectangle(r:Rect,handle:string,dx:number,dy:number,width:number,height:number,ratio:number|null):Rect{
  if(handle==='move')return {...r,x:clamp(Math.round(r.x+dx),0,width-r.width),y:clamp(Math.round(r.y+dy),0,height-r.height)};
  let x=handle.includes('w')?clamp(Math.round(r.x+dx),0,r.x+r.width-1):r.x;
  let y=handle.includes('n')?clamp(Math.round(r.y+dy),0,r.y+r.height-1):r.y;
  let right=handle.includes('e')?clamp(Math.round(r.x+r.width+dx),r.x+1,width):r.x+r.width;
  let bottom=handle.includes('s')?clamp(Math.round(r.y+r.height+dy),r.y+1,height):r.y+r.height;
  if(ratio){
    let w=right-x,h=bottom-y;
    if(handle==='n'||handle==='s')w=h*ratio;else h=w/ratio;
    const maxW=handle.includes('w')?right:width-x,maxH=handle.includes('n')?bottom:height-y;
    const scale=Math.min(1,maxW/w,maxH/h);w=Math.max(1,Math.round(w*scale));h=Math.max(1,Math.round(h*scale));
    if(handle.includes('w'))x=right-w;else right=x+w;
    if(handle.includes('n'))y=bottom-h;else bottom=y+h;
  }
  return {x,y,width:right-x,height:bottom-y};
}
