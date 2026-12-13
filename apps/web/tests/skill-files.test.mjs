import test from 'node:test';
import assert from 'node:assert/strict';
import {skillFileTree} from '../src/workbench/skillFiles.ts';
test('file hierarchy is always complete and stable regardless of resource input order',()=>{
 const paths=['notes.txt','templates/nested/shot.md','templates/shot.md','data/input.json'];
 const tree=skillFileTree(paths);assert.deepEqual(tree,skillFileTree([...paths].reverse()));
 assert.equal(tree[0].path,'SKILL.md');assert.deepEqual(tree.map(n=>n.kind),['file','directory','directory','file']);
 const templates=tree.find(n=>n.path==='templates');
 assert.equal(templates.children[0].children[0].path,'templates/nested/shot.md');
 assert.equal(templates.children[1].path,'templates/shot.md');
 assert.deepEqual(skillFileTree([]),[{kind:'file',name:'SKILL.md',path:'SKILL.md'}]);
});
test('same-name file and directory paths remain separate and no special object keys are used',()=>{
 const tree=skillFileTree(['guide.md','guide.md/readme.txt','__proto__/readme.md']);
 assert.equal(tree.filter(n=>n.name==='guide.md').length,2);
 assert.equal(tree.find(n=>n.path==='__proto__').children[0].path,'__proto__/readme.md');
});
