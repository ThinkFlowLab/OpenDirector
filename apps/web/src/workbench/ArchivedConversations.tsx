import {useEffect,useState} from 'react';
import type {ProjectArchiveTranscript} from '@opendirector/contracts';
import {archiveTranscript} from '../client/projectArchives';
import {Dialog} from '../ui/Dialog';

export function ArchivedConversations({projectId}:{projectId:string}){
  const [value,setValue]=useState<ProjectArchiveTranscript|null>(null),[open,setOpen]=useState(false),[error,setError]=useState('');
  useEffect(()=>{let live=true;void archiveTranscript(projectId).then(v=>{if(live)setValue(v)}).catch(()=>{if(live)setError('导入的对话记录读取失败，请稍后重试。')});return()=>{live=false}},[projectId]);
  if(error)return <p role="alert">{error}</p>;
  if(!value?.sessions.length)return null;
  return <><button type="button" onClick={()=>setOpen(true)}>导入的对话记录（只读）</button>{open&&<Dialog title="导入的对话记录" onClose={()=>setOpen(false)}><div className="dialog-body" style={{maxHeight:'65vh',overflow:'auto'}}><p>这些记录仅供查阅。继续创作请新建会话。</p>{value.sessions.map((s,i)=><section key={i}><h3>{s.title}</h3>{s.messages.map((m,j)=><article key={j}><strong>{m.role==='user'?'你':'助手'}</strong> <small>{new Date(m.createdAt).toLocaleString()}</small><p style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{m.text}</p></article>)}</section>)}</div></Dialog>}</>;
}
