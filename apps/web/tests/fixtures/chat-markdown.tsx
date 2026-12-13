import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server.edge';
import {ChatMarkdown,chatLink} from '../../src/workbench/ChatMarkdown';
export {chatLink};
export function render(text:string){return renderToStaticMarkup(createElement(ChatMarkdown,{text}))}
