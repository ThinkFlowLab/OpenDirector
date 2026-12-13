import {useEffect,useState} from 'react';
import type {ProjectAsset} from '@opendirector/contracts';
import {assetContentUrl,assetThumbnailUrl} from '../client/local';
import {Icon} from '../ui/Icon';
import {MotionThumbnail} from '../motion/MotionThumbnail';

/** Small views decode a still; full previews continue to use original media. */
export function MediaThumbnail({asset,onFailure}:{asset:ProjectAsset;onFailure?:()=>void}){
  const [attempt,setAttempt]=useState(0);
  useEffect(()=>setAttempt(0),[asset.id]);
  if(asset.kind==='motion')return <MotionThumbnail asset={asset} onFailure={onFailure}/>;
  if(attempt>1)return <Icon name={asset.kind}/>;
  const fail=()=>{if(attempt===1)onFailure?.();setAttempt(n=>n+1)};
  if(attempt===1&&asset.kind==='video')return <video src={assetContentUrl(asset.projectId,asset.id)} muted playsInline preload="metadata" onError={fail}/>;
  return <img src={attempt?assetContentUrl(asset.projectId,asset.id):assetThumbnailUrl(asset.projectId,asset.id)}
    alt="" loading="lazy" decoding="async" draggable={false} onError={fail}/>;
}
