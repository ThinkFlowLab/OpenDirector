import type {ProjectAsset} from '@opendirector/contracts';
import {Icon} from '../ui/Icon';
import {useMotionPoster} from './useMotionPoster';
import './preview.css';

export function MotionThumbnail({asset,onReady,onFailure}:{asset:ProjectAsset;onReady?:()=>void;onFailure?:()=>void}){
  const {root,poster,error}=useMotionPoster(asset,onReady,failed=>{if(failed)onFailure?.()});
  return <div ref={root} className="motion-thumbnail" data-motion-asset={asset.id} title={error||undefined}>
    {poster?<img className="node-media" src={poster.url} alt="" draggable={false}/>:<Icon name="motion"/>}
  </div>;
}
