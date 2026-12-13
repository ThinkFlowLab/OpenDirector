import type {HostProjectView,HostProjectViewInput} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch} from './local';

async function response(response:Response,projectId:string):Promise<HostProjectView> {
  if(!response.ok)throw new Error('暂时无法读取或保存本机视口偏好。');
  const value=checked<HostProjectView>('HostProjectView',await response.json());
  if(value.projectId!==projectId)throw new Error('视口偏好的画布身份不匹配。');
  return value;
}
export async function readProjectView(projectId:string):Promise<HostProjectView> {
  checked('CoreId',projectId);
  return response(await sessionFetch(`/api/v1/projects/${projectId}/view`),projectId);
}
export async function writeProjectView(projectId:string,viewport:HostProjectViewInput['viewport']):Promise<void> {
  checked('CoreId',projectId);
  const input=checked<HostProjectViewInput>('HostProjectViewInput',{contractVersion:1,viewport});
  await response(await sessionFetch(`/api/v1/projects/${projectId}/view`,{method:'POST',keepalive:true,
    headers:{'Content-Type':'application/json'},body:JSON.stringify(input)}),projectId);
}
