import {createContext,useContext} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
export const DeletedAssetsContext=createContext<ReadonlySet<string>>(new Set());
export const assetKey=(asset:Pick<ProjectAsset,'projectId'|'id'>)=>asset.projectId+':'+asset.id;
export const useDeletedAssets=()=>useContext(DeletedAssetsContext);
export function useAssetDeleted(asset?:Pick<ProjectAsset,'projectId'|'id'>|null){const deleted=useDeletedAssets();return !!asset&&deleted.has(assetKey(asset))}
