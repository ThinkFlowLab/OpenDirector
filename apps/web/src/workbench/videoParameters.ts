export const videoSchemaKey='minimax.video.parameters.v1';
export const videoModeLabel=(value:unknown)=>value==='frames'?'首尾帧':value==='reference'?'全能参考':'未记录方式';
export const videoRatioLabel=(value:unknown)=>value==='adaptive'?'自适应':String(value??'未记录比例');
type Property={enum?:unknown[];minimum?:number;maximum?:number};
export function videoDurations(schema:unknown):string[]{
  const p=(schema as {properties?:Record<string,Property>}|null)?.properties?.duration;
  return p&&Number.isInteger(p.minimum)&&Number.isInteger(p.maximum)?Array.from({length:p.maximum!-p.minimum!+1},(_,i)=>String(p.minimum!+i)):[];
}
/** Options come from the adapter; retain valid selections across model/mode/reference changes. */
export function normalizeVideoParameters(values:Record<string,unknown>,schema:unknown,defaults:Record<string,unknown>):Record<string,unknown>{
  const properties=(schema as {properties?:Record<string,Property>}|null)?.properties??{},next={...values};
  for(const [key,p] of Object.entries(properties)){
    if(p.enum&&!p.enum.includes(next[key])||typeof next[key]==='number'&&((p.minimum!==undefined&&(next[key] as number)<p.minimum)||(p.maximum!==undefined&&(next[key] as number)>p.maximum)))next[key]=defaults[key];
  }
  return next;
}
