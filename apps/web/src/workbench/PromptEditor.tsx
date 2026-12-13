import {useEffect,useId,useImperativeHandle,useLayoutEffect,useRef,type RefObject,type ClipboardEvent,type KeyboardEvent} from 'react';
import {flushSync} from 'react-dom';
import type {CorePromptPart} from '@opendirector/contracts';
import {normalizePrompt,promptTokenKey,promptLength,splicePrompt,promptMention,promptCharacterDeletion,type PromptReferenceInsertion} from './generationModel';
import {Icon} from '../ui/Icon';
import {nodeIcons} from './nodePresentation';

type Caret={start:number;end:number};
type Edit={parts:CorePromptPart[];caret:Caret};
export interface PromptReferenceDisplay {name:string;kind:string;imageUrl?:string;deleted?:boolean}
export interface PromptPreview {at:number;items:(PromptReferenceDisplay&{referenceId:string})[];onConfirm:()=>boolean}
const iconKinds=[...new Set([...Object.values(nodeIcons),'node','sparkles','motionLibrary'] as const)];
export interface PromptEditorHandle {apply:(parts:CorePromptPart[],caret:Caret)=>void}
function tokenPart(token:HTMLElement):Exclude<CorePromptPart,{type:'text'}>{
  return token.dataset.promptLibrary?JSON.parse(token.dataset.promptLibrary):{type:'reference',referenceId:token.dataset.promptReference!};
}
function readParts(root:Node,end=root.childNodes.length):CorePromptPart[]{
  if(root instanceof HTMLElement&&root.hasAttribute('data-prompt-preview'))return [];
  const result:CorePromptPart[]=[];
  for(const child of [...root.childNodes].slice(0,end)){
    if(child.nodeType===Node.TEXT_NODE)result.push({type:'text',text:child.textContent??''});
    else if(child instanceof HTMLElement){
      if(child.hasAttribute('data-prompt-preview'))continue;
      if(child.dataset.promptReference)result.push(tokenPart(child));
      else if(child.tagName==='BR')result.push({type:'text',text:'\n'});
      else {if(['DIV','P'].includes(child.tagName)&&promptLength(result)>0)result.push({type:'text',text:'\n'});result.push(...readParts(child))}
    }
  }
  return normalizePrompt(result);
}
function length(node:Node){return node instanceof HTMLElement&&node.hasAttribute('data-prompt-preview')?0:node instanceof HTMLElement&&node.dataset.promptReference?1:
  node.nodeType===Node.TEXT_NODE?(node.textContent??'').length:node instanceof HTMLBRElement?1:promptLength(readParts(node))}
function offset(root:Node,node:Node,at:number):number{
  if(root instanceof HTMLElement&&root.hasAttribute('data-prompt-preview'))return 0;
  if(root instanceof HTMLElement&&root.dataset.promptReference)return at>0?1:0;
  if(root===node)return node.nodeType===Node.TEXT_NODE?at:promptLength(readParts(root,at));
  for(let index=0;index<root.childNodes.length;index++){
    const child=root.childNodes[index];
    if(child===node||child.contains(node)){
      const before=promptLength(readParts(root,index));
      const separator=child instanceof HTMLElement&&['DIV','P'].includes(child.tagName)&&before>0?1:0;
      return before+separator+offset(child,node,at);
    }
  }
  return promptLength(readParts(root));
}
function selection(root:HTMLElement):Caret|null{
  const value=window.getSelection();if(!value?.anchorNode||!value.focusNode||!root.contains(value.anchorNode)||!root.contains(value.focusNode))return null;
  const start=offset(root,value.anchorNode,value.anchorOffset),end=offset(root,value.focusNode,value.focusOffset);
  return {start:Math.min(start,end),end:Math.max(start,end)};
}
function point(root:Node,at:number):[Node,number]{
  let before=0;
  for(let index=0;index<root.childNodes.length;index++){
    const child=root.childNodes[index],count=length(child)+(child instanceof HTMLElement&&['DIV','P'].includes(child.tagName)&&before>0?1:0);
    if(at===0)return [root,index];
    if(child.nodeType===Node.TEXT_NODE&&at<=count)return [child,at];
    if(at<count&&!(child instanceof HTMLElement&&child.dataset.promptReference))return point(child,Math.max(0,at-(count-length(child))));
    at-=count;before+=count;
  }
  return [root,root.childNodes.length];
}
function restore(root:HTMLElement,caret:Caret){
  const range=document.createRange(),size=promptLength(readParts(root));
  const [start,startOffset]=point(root,Math.min(size,caret.start)),[end,endOffset]=point(root,Math.min(size,caret.end));
  range.setStart(start,startOffset);range.setEnd(end,endOffset);const value=window.getSelection();value?.removeAllRanges();value?.addRange(range);
}

export function PromptEditor({parts,caret,references,readOnly,placeholder='描述你希望生成的内容，输入 @ 添加参考',onChange,onCaret,onMention,onNavigatePicker,onConfirmPicker,editorRef,label='生成提示词',mentionResolver=promptMention,onEditorKeyDown,editRef,preserveTokenHistory=false,preserveLibraryHistory=false,preview}:{parts:CorePromptPart[];caret:Caret;
  references:Map<string,PromptReferenceDisplay>;readOnly:boolean;placeholder?:string;onChange:(parts:CorePromptPart[],caret:Caret)=>void;onCaret:(caret:Caret)=>void;
  onMention:(mention:PromptReferenceInsertion|null,fromInput:boolean)=>void;onNavigatePicker:(key:string)=>boolean;onConfirmPicker:()=>boolean;editorRef:RefObject<HTMLDivElement|null>;
  label?:string;mentionResolver?:typeof promptMention;onEditorKeyDown?:(event:KeyboardEvent<HTMLDivElement>)=>boolean;editRef?:RefObject<PromptEditorHandle|null>;preserveTokenHistory?:boolean;preserveLibraryHistory?:boolean;preview?:PromptPreview}){
  const fallbackHandle=useRef<PromptEditorHandle|null>(null);
  const composing=useRef(false),drag=useRef<{start:number;id:string;part:Exclude<CorePromptPart,{type:'text'}>}|null>(null),focusNext=useRef(false);
  const inputEdit=useRef<Edit|null>(null),beforeCaret=useRef<Caret|null>(null),composition=useRef<Edit|null>(null);
  const tabIntent=useRef(false),tabArrival=useRef(false);
  const previewContainer=useRef<HTMLElement|null>(null);
  const history=useRef({current:{parts:normalizePrompt(parts),caret},past:[] as Edit[],future:[] as Edit[],references:''});
  const icons=useId().replace(/[^a-zA-Z0-9_-]/g,'');
  const latest=useRef({readOnly,onCaret,onMention,travel,commit});latest.current={readOnly,onCaret,onMention,travel,commit};
  function apply(next:Edit,previousCaret?:Caret){
    const state=history.current;
    if(JSON.stringify(next.parts)!==JSON.stringify(state.current.parts)){
      state.past.push({parts:state.current.parts,caret:previousCaret??beforeCaret.current??state.current.caret});
      if(state.past.length>100)state.past.shift();state.future=[];
    }
    beforeCaret.current=null;state.current=next;focusNext.current=true;onChange(next.parts,next.caret);
  }
  function commit(next:Edit,previousCaret?:Caret){
    apply(next,previousCaret);onCaret(next.caret);onMention(mentionResolver(next.parts,next.caret),true);
  }
  useImperativeHandle(editRef??fallbackHandle,()=>({apply:(next,at)=>commit({parts:normalizePrompt(next),caret:at})}));
  function travel(forward:boolean){
    if(readOnly||composing.current)return;
    const state=history.current,source=forward?state.future:state.past,destination=forward?state.past:state.future;
    const next=source.pop();if(!next)return;
    destination.push(state.current);state.current=next;
    inputEdit.current=null;beforeCaret.current=null;focusNext.current=true;
    onChange(next.parts,next.caret);onCaret(next.caret);onMention(mentionResolver(next.parts,next.caret),false);
  }
  function paint(token:HTMLElement,display=references.get(token.dataset.promptReference!)??{name:'参考',kind:'node'}){
    const kind=nodeIcons[display.kind]??(display.kind==='motionLibrary'?'motionLibrary':display.kind==='sparkles'?'sparkles':'node');
    token.draggable=!readOnly;token.title=display.name+(display.deleted?' · 素材已删除':'');token.setAttribute('aria-label',token.title);token.dataset.referenceKind=display.kind;
    token.classList.toggle('is-unavailable',!!display.deleted);
    let thumb=token.querySelector<HTMLElement>('.prompt-reference-thumbnail'),name=token.querySelector<HTMLElement>('.prompt-reference-name');
    if(!thumb||!name){
      thumb=document.createElement('span');thumb.className='prompt-reference-thumbnail';thumb.setAttribute('aria-hidden','true');
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg'),use=document.createElementNS('http://www.w3.org/2000/svg','use');
      svg.setAttribute('viewBox','0 0 20 20');svg.classList.add('icon');svg.append(use);thumb.append(svg);
      name=document.createElement('span');name.className='prompt-reference-name';token.replaceChildren(thumb,name);
    }
    thumb.querySelector('use')!.setAttribute('href',`#${icons}-${kind}`);
    if(name.textContent!==display.name)name.textContent=display.name;
    const image=thumb.querySelector('img');
    if(token.dataset.imageUrl!==(display.imageUrl??'')){
      token.dataset.imageUrl=display.imageUrl??'';delete token.dataset.failedImage;image?.remove();thumb.classList.remove('is-image-loaded');
    }
    if(display.imageUrl&&token.dataset.failedImage!==display.imageUrl&&!thumb.querySelector('img')){
      const img=document.createElement('img'),thumbnail=thumb,imageUrl=display.imageUrl;img.alt='';img.draggable=false;
      const isCurrent=()=>img.parentElement===thumbnail&&token.dataset.imageUrl===imageUrl;
      img.onload=()=>{if(isCurrent())thumbnail.classList.add('is-image-loaded')};
      img.onerror=()=>{if(isCurrent()){token.dataset.failedImage=imageUrl;thumbnail.classList.remove('is-image-loaded');img.remove()}};
      thumb.append(img);img.src=imageUrl;
    }
  }
  useLayoutEffect(()=>{
    const root=editorRef.current;if(!root||composing.current)return;
    const normalized=normalizePrompt(parts),current=readParts(root);
    const state=history.current,referenceKey=[...references.keys()].filter(key=>!preserveLibraryHistory||!key.startsWith('library:')).sort().join(',');
    // External prompt/reference changes form a new editing baseline. Undo must
    // never restore a reference removed through the strip or the canvas.
    if(JSON.stringify(state.current.parts)!==JSON.stringify(normalized)||!preserveTokenHistory&&state.references!==referenceKey){
      state.past=[];state.future=[];
    }
    state.current={parts:normalized,caret};state.references=referenceKey;
    // Remove only the extra layout break, leaving the existing reference tags attached.
    const placeholder=root.firstChild instanceof HTMLBRElement&&
      JSON.stringify(splicePrompt(current,0,1,[]))===JSON.stringify(normalized);
    if(placeholder)root.firstChild!.remove();
    const canonical=[...root.childNodes].every(child=>child.nodeType===Node.TEXT_NODE||child instanceof HTMLElement&&(!!child.dataset.promptReference||child.hasAttribute('data-prompt-preview')));
    const changed=!canonical||JSON.stringify(readParts(root))!==JSON.stringify(normalized);
    if(changed){
      const fragment=document.createDocumentFragment();
      const reusable=new Map<string,HTMLElement[]>();
      for(const token of root.querySelectorAll<HTMLElement>('[data-prompt-reference],[data-preview-reference]')){
        const id=token.dataset.promptReference??token.dataset.previewReference!,items=reusable.get(id)??[];items.push(token);reusable.set(id,items);
      }
      for(const part of normalized){
        if(part.type==='text')fragment.append(document.createTextNode(part.text));
        else {const key=promptTokenKey(part),token=reusable.get(key)?.shift()??document.createElement('span');token.contentEditable='false';token.dataset.promptReference=key;
          if(part.type==='motion_library')token.dataset.promptLibrary=JSON.stringify(part);else delete token.dataset.promptLibrary;
          delete token.dataset.previewReference;token.className='prompt-reference';paint(token);fragment.append(token)}
      }
      root.replaceChildren(fragment);
    }else for(const chip of root.querySelectorAll<HTMLElement>('[data-prompt-reference]'))paint(chip);
    if((changed||placeholder||focusNext.current)&&(document.activeElement===root||focusNext.current)){root.focus({preventScroll:true});restore(root,caret)}
    focusNext.current=false;
  },[parts,references,caret,readOnly]);
  useLayoutEffect(()=>{
    const root=editorRef.current;if(!root||composing.current)return;
    const existing=root.querySelector<HTMLElement>('[data-prompt-preview]');
    if(!preview?.items.length){previewContainer.current?.remove();previewContainer.current=null;if(existing){const value=selection(root);existing.remove();root.normalize();if(document.activeElement===root&&value)restore(root,value)}return}
    const value=selection(root),container=existing??previewContainer.current??document.createElement('span');previewContainer.current=container;
    container.dataset.promptPreview='';container.contentEditable='false';container.className='prompt-preview';
    container.setAttribute('role','group');container.setAttribute('aria-label','待确认参考');container.title='点击输入框确认所选节点参考';
    const reusable=new Map([...container.querySelectorAll<HTMLElement>('[data-preview-reference]')].map(token=>[token.dataset.previewReference!,token]));
    const wanted=new Set(preview.items.map(item=>item.referenceId));
    for(const [id,token] of reusable)if(!wanted.has(id))token.remove();
    let previous:HTMLElement|null=null;
    for(const item of preview.items){
      const token=reusable.get(item.referenceId)??document.createElement('span');token.dataset.previewReference=item.referenceId;token.contentEditable='false';
      token.className='prompt-reference prompt-reference--pending';paint(token,item);token.draggable=false;token.title=`${item.name} · 待确认参考`;
      if((previous?previous.nextSibling:container.firstChild)!==token)container.insertBefore(token,previous?previous.nextSibling:container.firstChild);previous=token;
    }
    // A preview has zero logical length: moving it never changes the draft or undo history.
    if(!existing||offset(root,container.parentNode!,[...container.parentNode!.childNodes].indexOf(container))!==preview.at){
      container.remove();root.normalize();const range=document.createRange(),[node,at]=point(root,preview.at);range.setStart(node,at);range.collapse(true);range.insertNode(container);
    }
    if(document.activeElement===root&&value)restore(root,value);
  },[preview?.items,preview?.at,parts,references,readOnly]);
  useEffect(()=>{
    const key=(event:globalThis.KeyboardEvent)=>{tabIntent.current=event.key==='Tab'&&!event.ctrlKey&&!event.metaKey&&!event.altKey};
    const pointer=()=>{tabIntent.current=false;tabArrival.current=false};
    const focus=(event:FocusEvent)=>{tabArrival.current=event.target===editorRef.current&&tabIntent.current;tabIntent.current=false};
    document.addEventListener('keydown',key,true);document.addEventListener('pointerdown',pointer,true);document.addEventListener('focusin',focus,true);
    return()=>{document.removeEventListener('keydown',key,true);document.removeEventListener('pointerdown',pointer,true);document.removeEventListener('focusin',focus,true)};
  },[editorRef]);
  useEffect(()=>{
    const inspect=()=>{const root=editorRef.current,callbacks=latest.current;
      if(!root||document.activeElement!==root||callbacks.readOnly||composing.current||focusNext.current)return;
      const value=selection(root);if(value){callbacks.onCaret(value);callbacks.onMention(mentionResolver(readParts(root),value),false)}
    };
    document.addEventListener('selectionchange',inspect);return ()=>document.removeEventListener('selectionchange',inspect);
  },[editorRef]);
  useEffect(()=>{
    const root=editorRef.current;if(!root)return;
    const before=(event:InputEvent)=>{
      inputEdit.current=null;
      if(latest.current.readOnly||composing.current||event.isComposing)return;
      if(['historyUndo','historyRedo'].includes(event.inputType)&&event.cancelable){
        event.preventDefault();flushSync(()=>latest.current.travel(event.inputType==='historyRedo'));return;
      }
      beforeCaret.current=selection(root);
      if(event.inputType==='insertText'&&typeof event.data==='string'&&beforeCaret.current){
        const value=beforeCaret.current,at=value.start+event.data.length;
        const next={parts:splicePrompt(readParts(root),value.start,value.end,[{type:'text',text:event.data}]),caret:{start:at,end:at}};
        if(event.cancelable){event.preventDefault();flushSync(()=>latest.current.commit(next,value))}else inputEdit.current=next;
        return;
      }
      if(latest.current.readOnly||composing.current||event.isComposing||!event.inputType.startsWith('delete')||event.inputType==='deleteCompositionText')return;
      const caret=selection(root);if(!caret)return;
      const source=readParts(root);
      let range:Caret|null=null;
      if(caret.start!==caret.end)range=caret;
      else if(['deleteContentBackward','deleteContentForward'].includes(event.inputType))
        range=promptCharacterDeletion(source,caret,event.inputType==='deleteContentBackward');
      else {
        const target=event.getTargetRanges?.()[0];
        if(target&&root.contains(target.startContainer)&&root.contains(target.endContainer))
          range={start:offset(root,target.startContainer,target.startOffset),end:offset(root,target.endContainer,target.endOffset)};
      }
      if(range){const next={parts:splicePrompt(source,range.start,range.end,[]),caret:{start:range.start,end:range.start}};
        if(event.cancelable){event.preventDefault();flushSync(()=>latest.current.commit(next,caret))}else inputEdit.current=next;
      }
    };
    root.addEventListener('beforeinput',before);return ()=>root.removeEventListener('beforeinput',before);
  },[editorRef]);
  function report(fromInput=false){const root=editorRef.current;if(!root||readOnly||composing.current||focusNext.current)return;
    const value=selection(root);if(value){onCaret(value);if(document.activeElement===root)onMention(mentionResolver(readParts(root),value),fromInput)}
  }
  function emit(){const root=editorRef.current;if(root){
    const expected=inputEdit.current;inputEdit.current=null;
    if(expected)commit(expected);
    else commit({parts:readParts(root),caret:selection(root)??caret});
  }}
  function replace(value:Caret,insert:CorePromptPart[]=[]){
    const root=editorRef.current;if(!root||readOnly||composing.current)return;
    const next={start:value.start+promptLength(insert),end:value.start+promptLength(insert)};
    inputEdit.current=null;focusNext.current=true;apply({parts:splicePrompt(readParts(root),value.start,value.end,insert),caret:next},value);
  }
  function insertText(text:string){
    const root=editorRef.current,value=root&&selection(root);if(value)replace(value,[{type:'text',text}]);
  }
  function copy(event:ClipboardEvent<HTMLDivElement>){if(composing.current)return null;
    const root=editorRef.current,value=root&&selection(root);if(!value)return null;
    if(value.start===value.end){if(root?.querySelector('[data-prompt-preview]')&&!window.getSelection()?.isCollapsed){event.preventDefault();event.clipboardData.setData('text/plain','')}return null}
    let at=0;const plain=readParts(root!).map(part=>{const end=at+(part.type==='text'?part.text.length:1);
      const text=part.type==='text'?part.text.slice(Math.max(0,value.start-at),Math.max(0,value.end-at)):
        value.start<=at&&value.end>=end?references.get(promptTokenKey(part))?.name??'参考':'';at=end;return text;
    }).join('');event.preventDefault();event.clipboardData.setData('text/plain',plain);return value;
  }
  return <><svg className="prompt-reference-icons" width="0" height="0" aria-hidden="true"><defs>{iconKinds.map(kind=>
    <symbol key={kind} id={`${icons}-${kind}`} viewBox="0 0 20 20"><Icon name={kind}/></symbol>)}</defs></svg>
    <div ref={editorRef} className="generation-prompt" role="textbox" aria-label={label} aria-multiline="true"
    aria-readonly={readOnly} contentEditable={!readOnly} suppressContentEditableWarning spellCheck={false} data-placeholder={placeholder}
    onFocus={()=>{const root=editorRef.current,confirm=tabArrival.current;tabArrival.current=false;if(root&&!readOnly){if(confirm&&preview&&!composing.current&&preview.onConfirm())return;restore(root,caret)}}}
    onPointerDown={event=>{if(event.button===0&&preview&&!readOnly&&!composing.current){let confirmed=false;flushSync(()=>{confirmed=preview.onConfirm()});if(confirmed){event.preventDefault();event.stopPropagation()}}}}
    onCompositionStart={()=>{inputEdit.current=null;beforeCaret.current=editorRef.current?selection(editorRef.current):null;
      composition.current=beforeCaret.current?{parts:history.current.current.parts,caret:beforeCaret.current}:null;
      composing.current=true;onMention(null,false)}} onCompositionEnd={event=>{
      const original=composition.current;composition.current=null;composing.current=false;
      if(original&&event.data){const at=original.caret.start+event.data.length;
        inputEdit.current={parts:splicePrompt(original.parts,original.caret.start,original.caret.end,[{type:'text',text:event.data}]),caret:{start:at,end:at}};
      }
      emit();
    }}
    onInput={event=>{if(composing.current)return;const type=(event.nativeEvent as InputEvent).inputType;
      if(['historyUndo','historyRedo'].includes(type))travel(type==='historyRedo');else emit()}} onKeyUp={()=>report()}
    onPointerUp={()=>report()}
    onBlur={()=>{const root=editorRef.current;if(root&&!focusNext.current){const value=selection(root);if(value)onCaret(value)}}}
    onKeyDown={event=>{
      if(event.nativeEvent.isComposing||event.nativeEvent.keyCode===229||composing.current)return;
      if(onEditorKeyDown?.(event))return;
      if(!readOnly&&(event.ctrlKey||event.metaKey)&&!event.altKey&&['z','y'].includes(event.key.toLowerCase())){
        event.preventDefault();event.stopPropagation();travel(event.key.toLowerCase()==='y'||event.shiftKey);return;
      }
      // Keep text/IME focus in the editor while an open picker owns plain arrows.
      if(!readOnly&&!event.altKey&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&onNavigatePicker(event.key)){event.preventDefault();event.stopPropagation();return}
      if(event.key==='Enter'&&!readOnly){event.preventDefault();
        if(onConfirmPicker()){event.stopPropagation();return}
        insertText('\n');
      }
    }} onCopy={copy} onCut={event=>{const value=copy(event);if(value&&!readOnly)replace(value)}}
    onPaste={event=>{event.preventDefault();if(!readOnly)insertText(event.clipboardData.getData('text/plain').replace(/\r\n?/g,'\n'))}}
    onDragStart={event=>{
      const chip=(event.target as Element).closest<HTMLElement>('[data-prompt-reference]'),root=editorRef.current;
      if(!chip||!root||readOnly){event.preventDefault();return}
      const parent=chip.parentNode!,index=[...parent.childNodes].indexOf(chip);
      drag.current={start:offset(root,parent,index),id:chip.dataset.promptReference!,part:tokenPart(chip)};
      event.dataTransfer.setData('text/plain',chip.textContent??'');event.dataTransfer.effectAllowed='move';
    }} onDragOver={event=>{if(drag.current&&!readOnly){event.preventDefault();event.dataTransfer.dropEffect='move'}}}
    onDragEnd={()=>{drag.current=null}} onDrop={event=>{
      event.preventDefault();const source=drag.current,root=editorRef.current;drag.current=null;if(!source||!root||readOnly)return;
      const range=document.caretRangeFromPoint(event.clientX,event.clientY);if(!range||!root.contains(range.startContainer))return;
      const at=offset(root,range.startContainer,range.startOffset),target=at>source.start?at-1:at;
      const remaining=splicePrompt(parts,source.start,source.start+1,[]);
      focusNext.current=true;apply({parts:splicePrompt(remaining,target,target,[source.part]),caret:{start:target+1,end:target+1}});
    }}/></>;
}

/** Restore the logical selection after returning from a reference library. */
export function focusPromptEditor(root:HTMLDivElement,caret:Caret){root.focus({preventScroll:true});restore(root,caret)}
