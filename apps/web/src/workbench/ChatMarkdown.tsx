import {memo,useDeferredValue} from 'react';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import type {Components} from 'react-markdown';
import './chat-markdown.css';

export function chatLink(value:string):string {
  try {
    const url=new URL(value);
    return ['http:','https:'].includes(url.protocol)&&!url.username&&!url.password?url.href:'';
  } catch {return ''}
}
const plugins=[remarkGfm];
const components:Components={
  a:({href,children})=>href?<a href={href} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">{children}</a>:<span>{children}</span>,
  // A remote image is a link until deliberately opened. Rendering a reply
  // never fetches third-party images or treats them as imported media.
  img:({src,alt})=>src?<a className="chat-markdown-image" href={src} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">图片：{alt||'查看图片'}</a>:<span>{alt||'图片'}</span>,
  table:({children})=><div className="chat-markdown-table" tabIndex={0}><table>{children}</table></div>,
};

/** Presentation only: saved text, input tokens and tool identities stay intact. */
export const ChatMarkdown=memo(function ChatMarkdown({text}:{text:string}){
  const content=useDeferredValue(text);
  return <div className="chat-message-content chat-markdown"><Markdown remarkPlugins={plugins} skipHtml urlTransform={chatLink} components={components}>{content}</Markdown></div>;
});
