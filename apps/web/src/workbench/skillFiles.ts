export type SkillFileNode={kind:'file';name:string;path:string}|{kind:'directory';name:string;path:string;children:SkillFileNode[]};

export function skillFileTree(paths:string[]):SkillFileNode[]{
  const root:SkillFileNode[]=[];
  for(const path of ['SKILL.md',...paths]){
    const parts=path.split('/');let children=root;
    for(let i=0;i<parts.length-1;i++){
      const directoryPath=parts.slice(0,i+1).join('/');
      let directory=children.find((node):node is Extract<SkillFileNode,{kind:'directory'}>=>node.kind==='directory'&&node.path===directoryPath);
      if(!directory){directory={kind:'directory',name:parts[i],path:directoryPath,children:[]};children.push(directory)}
      children=directory.children;
    }
    children.push({kind:'file',name:parts.at(-1)!,path});
  }
  function sort(nodes:SkillFileNode[]):SkillFileNode[]{
    nodes.sort((a,b)=>a.kind==='file'&&a.path==='SKILL.md'?-1:b.kind==='file'&&b.path==='SKILL.md'?1:
      a.kind!==b.kind?a.kind==='directory'?-1:1:a.name<b.name?-1:a.name>b.name?1:0);
    for(const node of nodes)if(node.kind==='directory')sort(node.children);
    return nodes;
  }
  return sort(root);
}
