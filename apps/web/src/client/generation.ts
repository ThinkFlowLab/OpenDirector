import type {CanvasGenerationGetResponse,CanvasGenerationCatalogResponse,CommandsGenerationSaveCommand} from '@opendirector/contracts';
import {canvasQuery} from './canvas';
import {checked} from './contracts';
import {cachedQuery} from './queryCache';

function assertConfiguration(projectId:string,nodeId:string,value:CanvasGenerationGetResponse){
  const binding=value.node.binding,specId='generationSpecId' in binding?binding.generationSpecId:null;
  if(value.projectId!==projectId||value.nodeId!==nodeId||value.node.id!==nodeId||value.node.projectId!==projectId||
    (value.spec?.id??null)!==specId||value.spec&&(value.spec.ownerNodeId!==nodeId||value.spec.projectId!==projectId||value.spec.kind!==value.node.kind))
    throw new Error('生成配置身份不匹配');
  const expected=[{objectType:'node',id:nodeId,revision:value.node.revision},
    ...(value.spec?[{objectType:'generation_spec',id:value.spec.id,revision:value.spec.revision}]:[])];
  if(value.expectedVersions.length!==expected.length||expected.some(v=>
    value.expectedVersions.filter(row=>row.objectType===v.objectType&&row.id===v.id&&row.revision===v.revision).length!==1))
    throw new Error('生成配置版本不匹配');
  if(value.references.some(ref=>ref.targetSpecId!==value.spec?.id||ref.projectId!==projectId)||
    new Set(value.references.map(ref=>ref.id)).size!==value.references.length)
    throw new Error('生成参考身份不匹配');
  return value;
}

export async function readGenerationConfiguration(projectId:string,nodeId:string,signal?:AbortSignal,key?:string):Promise<CanvasGenerationGetResponse>{
  if(key!==undefined)return cachedQuery(`generation:get:${projectId}:${nodeId}:${key}`,()=>readGenerationConfiguration(projectId,nodeId),signal);
  const value=await canvasQuery<CanvasGenerationGetResponse>(projectId,'generation.get',{nodeId},'CanvasGenerationGetResponse',signal);
  return assertConfiguration(projectId,nodeId,value);
}

/** Configured models and registered capabilities are distinct from execution availability. */
export async function readGenerationCatalog(projectId:string,nodeId:string,signal?:AbortSignal,parameters?:Record<string,unknown>,contextKey?:string):Promise<CanvasGenerationCatalogResponse>{
  if(contextKey!==undefined)return cachedQuery(`generation:catalog:${projectId}:${nodeId}:${contextKey}:${JSON.stringify(parameters)}`,
    ()=>readGenerationCatalog(projectId,nodeId,undefined,parameters),signal);
  const value=await canvasQuery<CanvasGenerationCatalogResponse>(projectId,'generation.catalog',{nodeId,...(parameters?{parameters}:{})},'CanvasGenerationCatalogResponse',signal);
  if(value.nodeId!==nodeId||new Set(value.items.map(m=>m.modelConfigId)).size!==value.items.length||
    value.defaultModelConfigId&&!value.items.some(m=>m.modelConfigId===value.defaultModelConfigId)||
    value.items.some(m=>new Set(m.capabilities.map(c=>c.key)).size!==m.capabilities.length||m.capabilities.some(c=>c.kind!==value.kind)))
    throw new Error('生成模型目录身份不匹配');
  return value;
}

export type GenerationValues=Pick<CommandsGenerationSaveCommand['payload'],'promptParts'|'modelBinding'|'parameterSchemaKey'|'parameters'>;
/** Freeze the read baseline; submit through WorkspaceController.mutateCanvas for normal recovery. */
export function generationSaveCommand(configuration:CanvasGenerationGetResponse,values:GenerationValues,operationId=crypto.randomUUID()):CommandsGenerationSaveCommand{
  checked('CanvasGenerationGetResponse',configuration);
  assertConfiguration(configuration.projectId,configuration.nodeId,configuration);
  return checked('CommandsGenerationSaveCommand',{contractVersion:1,projectId:configuration.projectId,operationId,
    command:'generation.save',expectedVersions:structuredClone(configuration.expectedVersions),
    payload:{...structuredClone(values),nodeId:configuration.nodeId,specId:configuration.spec?.id??null}});
}
