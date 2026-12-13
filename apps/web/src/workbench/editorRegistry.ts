import type {CoreNode} from '@opendirector/contracts';

/** Application-start registration, not persisted editor state or permission. */
export class EditorRegistry<T> {
  private entries=new Map<string,Map<string,{value:T;accepts:(node:CoreNode)=>boolean}>>();
  register(kind:string,operationKey:string,value:T,accepts:(node:CoreNode)=>boolean=()=>true):this {
    if(!kind||!operationKey)throw new Error('编辑适配必须声明节点类型和操作。');
    const operations=this.entries.get(kind)??new Map();
    if(operations.has(operationKey))throw new Error(`编辑适配重复：${kind}/${operationKey}`);
    operations.set(operationKey,{value,accepts});this.entries.set(kind,operations);return this;
  }
  resolve(node:CoreNode,operationKey:string):T|null {
    const entry=this.entries.get(node.kind)?.get(operationKey);
    return entry?.accepts(node)?entry.value:null;
  }
}

export type EditorGuard=()=>Promise<boolean|void>;
/** Keep failed drafts with their owner. Replaced registrations cannot be removed by old cleanup. */
export class EditorLifecycle {
  private guards=new Map<string,EditorGuard>();
  register(operationKey:string,guard:EditorGuard):()=>void {
    if(!operationKey)throw new Error('编辑保存协调必须声明操作。');
    this.guards.set(operationKey,guard);
    return ()=>{if(this.guards.get(operationKey)===guard)this.guards.delete(operationKey)};
  }
  async prepare({only,except=[]}:{only?:string[];except?:string[]}={}):Promise<boolean> {
    const skipped=new Set(except),included=only&&new Set(only);
    for(const [key,guard] of [...this.guards]){
      if(skipped.has(key)||included&&!included.has(key)||this.guards.get(key)!==guard)continue;
      if(await guard()===false)return false;
    }
    return true;
  }
}
