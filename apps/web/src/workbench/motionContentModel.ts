import type {MotionContentProjection,MotionContentField,MotionEditCommand} from '@opendirector/contracts';
export type ContentItem=MotionContentProjection['items'][number];
export type ContentDraft=Record<string,string>;
export const contentFieldKey=(field:MotionContentField)=>JSON.stringify(field.path);
export function contentDraft(item:ContentItem):ContentDraft{return Object.fromEntries(item.fields.map(field=>[contentFieldKey(field),String(field.value)]))}

/** Encode already parsed calls. Source parsing and full validation stay in backend. */
export function contentOperation(content:MotionContentProjection,item:ContentItem,draft:ContentDraft,baseFingerprint:string):MotionEditCommand['payload']['operation']|null{
  const original=item.callIndex===null?item.call:content.calls[item.callIndex];if(!original)throw Error('内容依据不可用，请重新读取。');
  const call=structuredClone(original);let changed=false;
  for(const field of item.fields){
    const input=draft[contentFieldKey(field)];let value:string|number|boolean=input;
    if(input===undefined)throw Error('内容字段尚未就绪。');
    if(field.kind==='number'){
      if(!input.trim()||!Number.isFinite(Number(input)))throw Error(field.label+'需要有效数值。');value=Number(input);
      if(field.minimum!==undefined&&value<field.minimum||field.maximum!==undefined&&value>field.maximum||field.step===1&&!Number.isInteger(value))throw Error(field.label+'超出支持范围。');
    }else if(field.kind==='boolean'){
      if(!['true','false'].includes(input))throw Error('请选择有效开关状态。');value=input==='true';
    }else if(field.kind==='choice'){
      const option=field.options?.find(v=>String(v.value)===input);if(!option)throw Error('请选择有效选项。');value=option.value;
    }else if(field.kind==='color'&&!/^#[\da-f]{6}(?:[\da-f]{2})?$/i.test(input))throw Error('颜色需要 #RRGGBB 或 #RRGGBBAA。');
    if(typeof value==='string'&&field.maxLength!==undefined&&Array.from(value).length>field.maxLength)throw Error(field.label+'内容过长。');
    if(value===field.value)continue;changed=true;
    let owner:any=call.args;
    for(const key of field.path.slice(0,-1)){
      if(['__proto__','prototype','constructor'].includes(String(key))||!owner||!Object.hasOwn(owner,key))throw Error('内容字段路径无效。');owner=owner[key];
    }
    const last=field.path.at(-1)!;if(['__proto__','prototype','constructor'].includes(String(last))||!owner||!Object.hasOwn(owner,last))throw Error('内容字段路径无效。');owner[last]=value;
  }
  if(!changed)return null;
  const calls=structuredClone(content.calls);if(item.callIndex===null)calls.push(call);else calls[item.callIndex]=call;
  const source='export default function motion(api) { '+calls.map(c=>'api.'+c.op+'('+c.args.map(v=>JSON.stringify(v)).join(',')+');').join(' ')+' }';
  return {key:'patch',patch:{format:'motion.patch.v1',baseFingerprint,source}};
}
