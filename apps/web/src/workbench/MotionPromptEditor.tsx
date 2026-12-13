import {useEffect,useMemo,useRef,useState,type ComponentProps} from 'react';
import type {CorePromptPart,MotionLibraryItem} from '@opendirector/contracts';
import {getMotionLibrary} from '../client/motionLibrary';
import {PromptEditor,focusPromptEditor,type PromptEditorHandle,type PromptReferenceDisplay} from './PromptEditor';
import {promptMention,promptSnapshot,promptTokenKey,splicePrompt,type PromptReferenceInsertion} from './generationModel';
import {MotionLibraryPicker,type MotionLibraryPickerHandle} from './MotionLibraryPicker';
import {useMotionLibrary} from './MotionLibraryContext';

type Props=ComponentProps<typeof PromptEditor>&{libraryEnabled:boolean;nodeId:string};
/** # is opt-in: other generation fields retain the existing @ editor behavior. */
export function libraryMention(parts:CorePromptPart[],caret:{start:number;end:number}):PromptReferenceInsertion|null{
  if(caret.start!==caret.end)return null;let at=0;
  for(const part of parts){const count=part.type==='text'?part.text.length:1;
    if(part.type==='text'&&caret.start>at&&caret.start<=at+count){const before=part.text.slice(0,caret.start-at),match=/(?:^|\s)(#[^\s#]*)$/.exec(before);
      return match?{start:caret.start-match[1].length,end:caret.start,snapshot:promptSnapshot(parts),mode:'mention'}:null}
    at+=count;
  }return null;
}
function triggerText(_parts:CorePromptPart[],intent:PromptReferenceInsertion){const parts=JSON.parse(intent.snapshot) as CorePromptPart[];let at=0,text='';for(const part of parts){const n=part.type==='text'?part.text.length:1;if(part.type==='text')text+=part.text.slice(Math.max(0,intent.start-at),Math.max(0,intent.end-at));at+=n}return text}
export function MotionPromptEditor({libraryEnabled,nodeId,...props}:Props){
  const localEdit=useRef<PromptEditorHandle|null>(null),edit=props.editRef??localEdit;
  const library=useMotionLibrary(),[trigger,setTrigger]=useState<PromptReferenceInsertion|null>(null),picker=useRef<MotionLibraryPickerHandle|null>(null),dismissed=useRef<string|null>(null);
  const [metadata,setMetadata]=useState(new Map<string,PromptReferenceDisplay>());
  const selections=props.parts.filter(p=>p.type==='motion_library'),selectedKey=JSON.stringify(selections.map(p=>[p.libraryId,p.version]));
  useEffect(()=>{if(!libraryEnabled||!selections.length){setMetadata(new Map());return}const abort=new AbortController(),unique=new Map(selections.map(p=>[promptTokenKey(p),p]));
    void Promise.all([...unique].map(async([key,part]):Promise<[string,PromptReferenceDisplay]>=>{
      try{const value=await getMotionLibrary({contractVersion:1,libraryId:part.libraryId,version:part.version,projectId:library?.projectId},abort.signal);return [key,{name:value.item.name,kind:'motionLibrary'}]}
      catch{return [key,{name:'动效库参考（不可用）',kind:'motionLibrary',deleted:true}]}
    })).then(rows=>{if(!abort.signal.aborted)setMetadata(new Map(rows))});return()=>abort.abort();
  },[libraryEnabled,selectedKey]);
  const references=useMemo(()=>new Map([...props.references,...metadata]),[props.references,metadata]);
  function resolve(parts:CorePromptPart[],caret:{start:number;end:number}){return libraryEnabled?libraryMention(parts,caret)??(props.mentionResolver??promptMention)(parts,caret):(props.mentionResolver??promptMention)(parts,caret)}
  function close(){dismissed.current=trigger?JSON.stringify(trigger):null;setTrigger(null);props.editorRef.current?.focus({preventScroll:true})}
  function choose(item:MotionLibraryItem,intent=trigger){
    if(!intent||promptSnapshot(props.parts)!==intent.snapshot||props.readOnly)return;
    const duplicate=props.parts.some(p=>p.type==='motion_library'&&p.libraryId===item.libraryId&&p.version===item.version);
    const token:CorePromptPart={type:'motion_library',libraryId:item.libraryId,version:item.version};
    const next=splicePrompt(props.parts,intent.start,intent.end,duplicate?[]:[token]),at=intent.start+(duplicate?0:1),caret={start:at,end:at};
    dismissed.current=null;setTrigger(null);setMetadata(old=>new Map(old).set(promptTokenKey(token),{name:item.name,kind:'motionLibrary'}));
    if(edit.current)edit.current.apply(next,caret);else {props.onChange(next,caret);props.onCaret(caret)}
    requestAnimationFrame(()=>requestAnimationFrame(()=>{const input=props.editorRef.current??document.querySelector<HTMLDivElement>(`[data-generation-node="${nodeId}"] .generation-prompt`);if(input)focusPromptEditor(input,caret)}));
  }
  function mention(intent:PromptReferenceInsertion|null,fromInput:boolean){
    if(libraryEnabled&&intent&&triggerText(props.parts,intent).startsWith('#')){
      if(props.readOnly)return;if(fromInput)dismissed.current=null;if(JSON.stringify(intent)===dismissed.current)return;
      setTrigger(old=>JSON.stringify(old)===JSON.stringify(intent)?old:intent);props.onMention(null,true);return;
    }
    if(!intent)dismissed.current=null;setTrigger(null);props.onMention(intent,fromInput);
  }
  return <><PromptEditor {...props} placeholder={props.placeholder??(libraryEnabled?'描述你希望生成的内容，@ 添加参考，# 参考动效库':undefined)} editRef={edit} preserveLibraryHistory={libraryEnabled} references={references} mentionResolver={resolve} onMention={mention}
    onConfirmPicker={()=>{if(trigger){picker.current?.confirm();return true}return props.onConfirmPicker()}}
    onNavigatePicker={key=>trigger?(picker.current?.navigate(key)??false):props.onNavigatePicker(key)}
    onEditorKeyDown={event=>{if(trigger&&event.key==='Escape'){event.preventDefault();event.stopPropagation();close();return true}return props.onEditorKeyDown?.(event)??false}}/>
    {trigger&&<MotionLibraryPicker ref={picker} anchor={props.editorRef} search={triggerText(props.parts,trigger).slice(1)} onSelect={item=>choose(item)} onClose={close}
      onLibrary={()=>{const intent=trigger;dismissed.current=JSON.stringify(intent);setTrigger(null);library?.open(item=>choose(item,intent))}}/>}</>;
}
