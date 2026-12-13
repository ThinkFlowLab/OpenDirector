/** Reapply only legacy observation deltas to the same player in development.
 * The fixture hash deliberately fails if production playback changes: refresh
 * the observer delta with review rather than silently sampling a different state.
 */
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import type {Plugin} from 'vite';
interface Patch {path:string;sourceSha256:string;edits:{start:number;end:number;expected:string[];replacement:string[]}[]}
export function playbackEvidence(root:string):Plugin {
  const patches=JSON.parse(readFileSync(resolve(root,'tests/fixtures/harmony/playback-evidence-patches.json'),'utf8')) as Patch[];
  return {name:'development-playback-evidence',enforce:'pre',transform(code,id){
    const patch=patches.find(p=>resolve(root,p.path)===id.split('?')[0]);if(!patch)return;
    if(createHash('sha256').update(code).digest('hex')!==patch.sourceSha256)throw Error('Review development observation delta after player changes: '+patch.path);
    const lines=code.match(/[^\n]*\n|[^\n]+$/g)??[];
    for(const edit of [...patch.edits].reverse()){
      if(lines.slice(edit.start,edit.end).join('')!==edit.expected.join(''))throw Error('Observation delta context changed: '+patch.path);
      lines.splice(edit.start,edit.end-edit.start,...edit.replacement);
    }
    return {code:lines.join(''),map:null};
  }};
}
