export const ASSISTANT_MIN_WIDTH=420,ASSISTANT_MAX_WIDTH=800,ASSISTANT_MODE_THRESHOLD=32;

export function assistantWidthBounds(viewport:number){
  const mobile=viewport<=640,available=Math.max(1,viewport-(mobile?32:36));
  const min=Math.min(ASSISTANT_MIN_WIDTH,available);
  return {mobile,available,min,max:mobile?available:Math.min(ASSISTANT_MAX_WIDTH,available,Math.max(min,viewport*.6))};
}
export function assistantResizeIntent(width:number,min:number,max:number){
  return width<min-ASSISTANT_MODE_THRESHOLD?'collapse':width>max+ASSISTANT_MODE_THRESHOLD?'fullscreen':null;
}
