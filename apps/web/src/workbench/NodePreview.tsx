import {useState,type ComponentProps} from 'react';
import {EditorHost} from './EditorHost';

/** Keep the current pixels until the new official asset can actually render.
 * Layers retain their keys when readiness changes, so video/audio never reload for a fade.
 */
export function NodePreview(props:ComponentProps<typeof EditorHost>&{arrival?:string|null;onArrivalEnd?:()=>void}){
  const [shown,setShown]=useState(props.asset),[ready,setReady]=useState<string|null>(props.arrival?null:props.asset.id);
  const pending=props.asset.id!==ready;
  const layers=shown.id!==props.asset.id&&pending?[shown,props.asset]:[props.asset];
  return <>{layers.map(asset=>{
    const incoming=asset.id===props.asset.id,waiting=incoming&&pending;
    return <div key={asset.id} className={`node-preview-layer${waiting?' is-preparing':''}${incoming&&!waiting&&props.arrival?' is-new-result':''}`}
      onAnimationEnd={event=>{if(event.animationName==='node-result-arrive')props.onArrivalEnd?.()}}
      data-asset-preview={asset.id} data-result-arrival={incoming&&!waiting?props.arrival??undefined:undefined}
      aria-hidden={waiting||undefined}>
      <EditorHost {...props} asset={asset} onReady={()=>{if(incoming){setReady(asset.id);setShown(asset)}}}
        onFailure={failed=>{props.onFailure?.(failed);if(failed&&incoming){setReady(asset.id);setShown(asset)}}}/>
    </div>;
  })}</>;
}
