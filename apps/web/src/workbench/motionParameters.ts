import type {CanvasGenerationCapability} from '@opendirector/contracts';

export const motionSchemaKey='motion.parameters.v1';
export interface MotionStyleChoice {id:string;label:string;description:string}
/** Names and descriptions come from the same public schema as accepted values. */
export function motionStyleChoices(capability:CanvasGenerationCapability|null|undefined):MotionStyleChoice[]{
  const schema=capability?.parameterSchema as {properties?:{visualStyle?:{enum?:unknown[];oneOf?:{const?:unknown;title?:unknown;description?:unknown}[]}}}|null;
  const field=schema?.properties?.visualStyle,seen=new Set<string>();
  return (field?.oneOf??[]).flatMap(row=>{
    if(typeof row.const!=='string'||typeof row.title!=='string'||!field?.enum?.includes(row.const)||seen.has(row.const))return [];
    seen.add(row.const);return [{id:row.const,label:row.title,description:typeof row.description==='string'?row.description:''}];
  });
}
export function motionStyleLabel(choices:MotionStyleChoice[],value:unknown){
  return choices.find(row=>row.id===value)?.label??(value===undefined||value==='none'?'无预设风格':'未识别风格');
}
/** UI limits come from the capability contract, not a second provider policy. */
export function motionDurationLimits(capability:CanvasGenerationCapability){
  const schema=capability.parameterSchema as {properties?:{duration?:{minimum?:number;maximum?:number}}}|null;
  const duration=schema?.properties?.duration;
  return {min:duration?.minimum??5,max:duration?.maximum??15};
}
export function motionDurations(capability:CanvasGenerationCapability):string[]{
  const {min,max}=motionDurationLimits(capability);
  return Array.from({length:max-min+1},(_,i)=>String(min+i));
}
