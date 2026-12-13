import {Fragment,type ReactNode} from 'react';
import type {SkillsDocument,SkillsMetadataValue} from '@opendirector/contracts';

/** Readonly Markdown. React escapes HTML; links never load executable or remote resources automatically. */
export function SkillMarkdown({text,metadata,onResource}:{text:string;metadata?:Pick<SkillsDocument,'name'|'description'|'requiredTools'|'extraMetadata'>;onResource?:(path:string)=>void}){
  function inline(value:string):ReactNode[]{
    const expression=/(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g;
    return value.split(expression).map((s,i)=>{
      if(s.startsWith('`'))return <code key={i}>{s.slice(1,-1)}</code>;
      if(s.startsWith('**'))return <strong key={i}>{s.slice(2,-2)}</strong>;
      if(s.startsWith('*'))return <em key={i}>{s.slice(1,-1)}</em>;
      const link=/^\[([^\]]+)\]\(([^)]+)\)$/.exec(s);
      if(link){const [,label,target]=link;if(/^https?:\/\//i.test(target))return <a key={i} href={target} target="_blank" rel="noopener noreferrer">{label}</a>;
        if(!/^[a-z][\w+.-]*:/i.test(target)&&!target.startsWith('//'))return <button type="button" key={i} className="skill-resource-link" onClick={()=>onResource?.(target)}>{label}</button>;
        return <span key={i}>{label}</span>}
      return <Fragment key={i}>{s}</Fragment>;
    });
  }
  const lines=text.replace(/\r\n/g,'\n').split('\n'),blocks:ReactNode[]=[];let i=0;
  // Resource front matter belongs to that file; SKILL metadata comes from its stored document.
  const frontMatterEnd=lines[0]==='---'?lines.indexOf('---',1):-1;
  if(frontMatterEnd>0){blocks.push(<pre key="frontmatter">{lines.slice(0,frontMatterEnd+1).join('\n')}</pre>);i=frontMatterEnd+1}
  while(i<lines.length){
    const line=lines[i++];if(!line.trim())continue;
    if(/^\s*(```|~~~)/.test(line)){const fence=line.trim().slice(0,3),code:string[]=[];while(i<lines.length&&!lines[i].trim().startsWith(fence))code.push(lines[i++]);if(i<lines.length)i++;blocks.push(<pre key={i}><code>{code.join('\n')}</code></pre>);continue}
    const h=/^(#{1,6})\s+(.+)/.exec(line);if(h){const content=inline(h[2]);blocks.push(h[1].length===1?<h2 key={i}>{content}</h2>:h[1].length===2?<h3 key={i}>{content}</h3>:<h4 key={i}>{content}</h4>);continue}
    if(/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)){blocks.push(<hr key={i}/>);continue}
    if(/^\s*>/.test(line)){const quote=[line.replace(/^\s*>\s?/,'')];while(i<lines.length&&/^\s*>/.test(lines[i]))quote.push(lines[i++].replace(/^\s*>\s?/,''));blocks.push(<blockquote key={i}>{inline(quote.join('\n'))}</blockquote>);continue}
    if(/^\s*(?:[-+*]|\d+\.)\s+/.test(line)){const ordered=/^\s*\d+\./.test(line),items=[line.replace(/^\s*(?:[-+*]|\d+\.)\s+/,'')];while(i<lines.length&&/^\s*(?:[-+*]|\d+\.)\s+/.test(lines[i]))items.push(lines[i++].replace(/^\s*(?:[-+*]|\d+\.)\s+/,''));const nodes=items.map((s,n)=><li key={n}>{inline(s)}</li>);blocks.push(ordered?<ol key={i}>{nodes}</ol>:<ul key={i}>{nodes}</ul>);continue}
    if(line.includes('|')&&i<lines.length&&/^\s*\|?\s*:?-{3}/.test(lines[i])){i++;const cells=(s:string)=>s.replace(/^\s*\||\|\s*$/g,'').split('|').map(v=>v.trim()),head=cells(line),rows:string[][]=[];while(i<lines.length&&lines[i].includes('|'))rows.push(cells(lines[i++]));blocks.push(<div key={i} className="skill-table"><table><thead><tr>{head.map((c,n)=><th key={n}>{inline(c)}</th>)}</tr></thead><tbody>{rows.map((row,n)=><tr key={n}>{row.map((c,k)=><td key={k}>{inline(c)}</td>)}</tr>)}</tbody></table></div>);continue}
    const paragraph=[line];while(i<lines.length&&lines[i].trim()&&!/^(?:#{1,6}\s|\s*```|\s*~~~|\s*[-+*>]\s|\s*\d+\.\s)/.test(lines[i]))paragraph.push(lines[i++]);blocks.push(<p key={i}>{inline(paragraph.join('\n'))}</p>);
  }
  const fields:[string,SkillsMetadataValue][]=metadata?[
    ['name',metadata.name],['description',metadata.description],['required_tools',metadata.requiredTools],...Object.entries(metadata.extraMetadata??{})]:[];
  const visible=fields.filter(([,value])=>value!==null&&(typeof value==='string'?!!value.trim():typeof value==='object'?Object.keys(value).length>0:true));
  function valueContent(value:SkillsMetadataValue):ReactNode{
    if(Array.isArray(value))return <ul>{value.map((item,index)=><li key={index}>{Array.isArray(item)?valueContent(item):item!==null&&typeof item==='object'?<pre>{JSON.stringify(item,null,2)}</pre>:String(item)}</li>)}</ul>;
    if(value!==null&&typeof value==='object')return <pre>{JSON.stringify(value,null,2)}</pre>;
    return String(value);
  }
  return <div className="skill-markdown">{visible.length>0&&<div className="skill-table skill-metadata"><table aria-label="SKILL.md 元数据"><tbody>
    {visible.map(([key,value])=><tr key={key}><th scope="row">{key}</th><td>{valueContent(value)}</td></tr>)}
  </tbody></table></div>}{blocks}</div>;
}
