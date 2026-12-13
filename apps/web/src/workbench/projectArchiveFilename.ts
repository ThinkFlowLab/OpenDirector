const extension='.opendirector';
export const archiveBaseUnits=79-extension.length;
const invalid=/[<>:"/\\|?*\x00-\x1f\x7f\p{Cs}]/u;
const reserved=/^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)/i;

export const archiveBaseName=(value:string)=>value.normalize('NFC').trim().replace(/(?:\.opendirector)+$/i,'');
export const archiveFilename=(value:string)=>archiveBaseName(value)+extension;
export function archiveFilenameError(value:string){
  const base=archiveBaseName(value);
  if(!base)return '请填写文件名。';
  if(invalid.test(base)||/[. ]$/.test(base)||reserved.test(base))return '文件名不能包含路径、非法字符或系统保留名称。';
  if(base.length>archiveBaseUnits)return `文件名过长，请缩短至 ${archiveBaseUnits} 个字符以内。`;
  return '';
}
export function defaultArchiveBaseName(projectName:string){
  let base=archiveBaseName(projectName).replace(/[<>:"/\\|?*\x00-\x1f\x7f\p{Cs}]/gu,'_').replace(/[. ]+$/,'');
  if(reserved.test(base))base='_'+base;
  let result='';
  for(const char of base){if(result.length+char.length>archiveBaseUnits)break;result+=char}
  return result.replace(/[. ]+$/,'')||'项目';
}
