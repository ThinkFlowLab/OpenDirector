import type {RuntimeCapabilityCatalog} from '@opendirector/contracts';
import type {IconName} from '../ui/Icon';

/** Shared by both hosts; the capability catalog still owns availability. */
export const nodeIcons:Readonly<Record<string,IconName>>={
  text:'text',image:'image',video:'video',audio:'audio',motion:'motion',timeline:'timeline',subject:'subject',
};

/** Shared reference labels; each picker retains its own public participation rules. */
export const referenceNodeCategories=[['all','全部'],['image','图片'],['video','视频'],['audio','音频'],
  ['text','文本'],['motion','动效'],['timeline','时间线']] as const;

const creationOrder=new Map(['text','image','video','audio','motion','timeline'].map((kind,index)=>[kind,index]));

/** Presentation order is independent of backend registration order. */
export function creationNodeTypes(nodeTypes:RuntimeCapabilityCatalog['nodeTypes']){
  return nodeTypes.filter(n=>n.availability.available&&(n.definition.initialBinding||n.definition.createCommand))
    .sort((a,b)=>(creationOrder.get(a.definition.kind)??creationOrder.size)-
                 (creationOrder.get(b.definition.kind)??creationOrder.size));
}
