export const imageSchemaKey='minimax.image.parameters.v1';
export const imageModeLabel=(mode:unknown)=>mode==='image_edit'?'图片编辑':mode==='text_to_image'?'文生图':'未记录方式';
export const imageRatioLabel=(ratio:unknown)=>ratio==='auto'?'智能比例':String(ratio??'未记录比例');
export function imageOptions(schema:unknown,key:string):string[]{
  const value=(schema as {properties?:Record<string,{enum?:unknown[]}>}|null)?.properties?.[key]?.enum;
  return Array.isArray(value)?value.filter((item):item is string=>typeof item==='string'):[];
}
