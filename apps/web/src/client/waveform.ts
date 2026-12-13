import type {FilesAudioWaveformResponse,ProjectAsset} from '@opendirector/contracts';
import {checked} from './contracts';
import {sessionFetch} from './local';

// Limit visible-node preview requests. Unmounted or switched versions never
// start queued analysis, and the backend reuses its fingerprint cache.
let active=0;
const waiting:Array<()=>void>=[];
function drain(){while(active<2&&waiting.length)waiting.shift()!()}

export function readAudioWaveform(asset:ProjectAsset,signal:AbortSignal):Promise<FilesAudioWaveformResponse>{
  return new Promise((resolve,reject)=>{
    const start=()=>{
      if(signal.aborted){reject(new DOMException('Aborted','AbortError'));return}
      active++;
      void sessionFetch(`/api/v1/projects/${asset.projectId}/assets/${asset.id}/waveform`,{signal})
        .then(async response=>{
          if(!response.ok)throw new Error('波形暂不可用');
          const value=checked<FilesAudioWaveformResponse>('FilesAudioWaveformResponse',await response.json());
          if(value.projectId!==asset.projectId||value.assetId!==asset.id||value.waveform.fingerprint!==asset.fingerprint)
            throw new Error('波形与音频不匹配');
          resolve(value);
        }).catch(reject).finally(()=>{active--;drain()});
    };
    const cancel=()=>{const index=waiting.indexOf(start);if(index>=0){waiting.splice(index,1);reject(new DOMException('Aborted','AbortError'))}};
    signal.addEventListener('abort',cancel,{once:true});
    waiting.push(start);drain();
  });
}
