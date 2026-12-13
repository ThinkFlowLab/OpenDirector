import type {ModelsModel} from '@opendirector/contracts';

export type MediaInputs=ModelsModel['capabilities']['mediaInputs'];
const names={image:'图片',video:'视频',audio:'音频'};
function capability(kind:string,inputs?:MediaInputs){return kind==='image'||kind==='video'||kind==='audio'?inputs?.[kind]:undefined}

export function referenceReadNote(kind:string,ready:boolean,inputs?:MediaInputs){
  if(kind==='text')return '文本内容';
  if(!ready)return '内容尚未就绪，仅引用节点信息';
  if(kind==='motion')return '动效节点信息（暂不读取分镜内容）';
  const cap=capability(kind,inputs);
  if(!cap)return kind in names?'选择模型后确认读取能力':'仅节点信息，暂不读取媒体内容';
  if(cap.status==='unsupported')return kind==='audio'?'仅节点信息，暂未接通音频内容':'仅节点信息，当前接入不支持'+names[kind as keyof typeof names]+'内容';
  return (kind==='video'?'视频画面内容（不含声音理解）':'图片内容')+(cap.status==='unknown'?'（模型能力待确认）':'');
}

export function referenceInputScope(kind:string,ready:boolean,inputs?:MediaInputs){
  if(!ready)return '空白参考仅提供节点信息。';
  if(kind==='motion')return '动效参考仅提供节点信息，暂不读取分镜代码或渲染画面。';
  const cap=capability(kind,inputs);
  if(!cap)return kind in names?'请选择模型以确认媒体读取能力。':'时间线参考仅提供节点信息。';
  if(cap.status==='unsupported')return kind==='audio'?'音频参考仅提供节点信息，尚未接通音频理解。':'当前接入仅提供'+names[kind as keyof typeof names]+'节点信息，不读取其内容。';
  if(kind==='video')return '视频参考将提交真实视频，仅开放画面理解，不理解音轨。'+(cap.status==='unknown'?'模型能否读取以服务响应为准。':'');
  return cap.status==='verified'?'有内容的图片参考将提交真实图片。':'有内容的图片参考将提交真实图片，模型能否读取以服务响应为准。';
}
