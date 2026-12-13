import type {MotionCompiledProgram,ProjectAsset} from '@opendirector/contracts';
import {readMotionAsset} from '../client/motion';

/** Identity and resource reader shared by project assets and application library items. */
export interface MotionPreviewSource {
  key:string;
  identity:string;
  projectId?:string;
  readProgram:(signal:AbortSignal)=>Promise<MotionCompiledProgram>;
  readResource?:(ref:MotionCompiledProgram['resources'][string],signal:AbortSignal)=>Promise<Response>;
}
export function projectMotionSource(asset:ProjectAsset):MotionPreviewSource {
  return {key:`project:${asset.projectId}:${asset.id}:${asset.fingerprint}`,identity:asset.id,projectId:asset.projectId,
    readProgram:signal=>readMotionAsset(asset,signal)};
}
