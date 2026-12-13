import {createContext,useContext,type ComponentType,type ComponentProps} from 'react';
import type {CoreNode} from '@opendirector/contracts';
import {PreviewMedia} from './PreviewMedia';
import {EditorRegistry} from './editorRegistry';
import {supportsGenerationConfig} from './generationModel';

export type EditorPreviewProps=ComponentProps<typeof PreviewMedia>&{node:CoreNode};
export interface EditorAdapter {
  render?:ComponentType<EditorPreviewProps>;
  activate?:(node:CoreNode,open:(id:string)=>void)=>void;
}
const existingPreview=({node:_node,...props}:EditorPreviewProps)=><PreviewMedia {...props}/>;
export function builtinEditors(){
  const registry=new EditorRegistry<EditorAdapter>();
  for(const kind of ['text','image','video','audio']){
    registry.register(kind,'content.preview',{render:existingPreview});
    registry.register(kind,'generation.save',{activate:(node,open)=>open(node.id)},node=>['text','empty','generation'].includes(node.binding.role));
  }
  registry.register('motion','generation.save',{activate:(node,open)=>open(node.id)},
    supportsGenerationConfig);
  registry.register('motion','content.preview',{render:existingPreview});
  registry.register('text','node.save_text',{activate:(node,open)=>open(node.id)},node=>node.binding.role==='text');
  registry.register('audio','media.edit',{activate:(node,open)=>open(node.id)},node=>['material','generation'].includes(node.binding.role));
  registry.register('video','media.edit',{activate:(node,open)=>open(node.id)},node=>['material','generation'].includes(node.binding.role));
  registry.register('image','media.edit',{activate:(node,open)=>open(node.id)},node=>['material','generation'].includes(node.binding.role));
  return registry;
}
export const EditorRegistryContext=createContext(builtinEditors());
export const useEditorRegistry=()=>useContext(EditorRegistryContext);

/** Renders through the internal adapter without adding a wrapper, window or request. */
export function EditorHost({operationKey='content.preview',...props}:EditorPreviewProps&{operationKey?:string}){
  const registry=useEditorRegistry(),Adapter=registry.resolve(props.node,operationKey)?.render;
  return Adapter?<Adapter {...props}/>:<span className="preview-unavailable">该类型暂不支持内容预览</span>;
}
