import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server.edge';
import {EditorHost,EditorRegistryContext,type EditorAdapter,type EditorPreviewProps} from '../../src/workbench/EditorHost';
import {EditorRegistry} from '../../src/workbench/editorRegistry';

export function renderAdapter(props:EditorPreviewProps&{operationKey?:string}){
  const registry=new EditorRegistry<EditorAdapter>();
  registry.register('test.director','test.scene.edit',{
    render:({node,asset})=>createElement('article',{'data-editor-node':node.id},asset.name)
  });
  return renderToStaticMarkup(createElement(EditorRegistryContext.Provider,{value:registry},createElement(EditorHost,props)));
}
