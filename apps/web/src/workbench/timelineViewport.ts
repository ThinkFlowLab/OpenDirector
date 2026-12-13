/** Time pixels exclude the sticky track controls. Scrolling never changes edit state. */
export function followScroll(pixel:number,left:number,visible:number,maximum:number,paging=true){
  if(visible<=0)return left;
  const margin=Math.min(16,visible*.1),right=left+visible;
  if(pixel<left+margin||pixel>right-margin||paging&&pixel>=left+visible*.8)
    return Math.max(0,Math.min(maximum,pixel-visible*.25));
  return Math.max(0,Math.min(maximum,left));
}
