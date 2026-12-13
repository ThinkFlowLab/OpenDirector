import {memo} from 'react';
import type {AssistantToolCall} from '@opendirector/contracts';
import {chatLink} from './ChatMarkdown';
import './web-research.css';
type Source={url:string;title:string;read:boolean;fetchedAt:string;fingerprint?:string};
/** Only recorded successful tool receipts can produce source cards. */
export function webSources(calls:AssistantToolCall[]):Source[]{
 const sources=new Map<string,Source>();
 for(const call of calls){
  if(!['web_search','web_read'].includes(call.intent.name)||call.result?.status!=='succeeded')continue;
  const raw=call.result.data;if(!raw||typeof raw!=='object'||Array.isArray(raw))continue;const data=raw as Record<string,unknown>;
  const rows=call.intent.name==='web_search'&&Array.isArray(data.sources)?data.sources:call.intent.name==='web_read'&&data.source?[data.source]:[];
  for(const row of rows){
   if(!row||typeof row!=='object'||typeof row.url!=='string'||typeof row.title!=='string')continue;
   const url=chatLink(row.url);if(!url)continue;
   const old=sources.get(url),read=row.evidence==='page_text';
   if(old?.read&&!read)continue;
   sources.set(url,{url,title:row.title||new URL(url).hostname,read,fetchedAt:typeof row.fetchedAt==='string'?row.fetchedAt:typeof data.fetchedAt==='string'?data.fetchedAt:'',...(typeof row.fingerprint==='string'?{fingerprint:row.fingerprint}:{})});
  }
 }
 return [...sources.values()];
}
export const WebSources=memo(function WebSources({calls}:{calls:AssistantToolCall[]}){
 const sources=webSources(calls);if(!sources.length)return null;
 return <details className="agent-web-sources"><summary>网页来源 · {sources.length} 项</summary><ol>{sources.map(source=><li key={source.url}><a href={source.url} target="_blank" rel="noopener noreferrer" referrerPolicy="no-referrer">{source.title}</a><small>{new URL(source.url).hostname} · {source.read?'已读取正文':'搜索摘要'}{source.fetchedAt?` · ${new Date(source.fetchedAt).toLocaleString()}`:''}</small></li>)}</ol></details>;
});
