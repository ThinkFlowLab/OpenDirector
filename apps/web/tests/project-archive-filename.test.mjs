import test from 'node:test';
import assert from 'node:assert/strict';
import {archiveBaseUnits,archiveBaseName,archiveFilename,archiveFilenameError,defaultArchiveBaseName} from '../src/workbench/projectArchiveFilename.ts';

test('archive names retain Unicode and spaces, with exactly one fixed extension',()=>{
  assert.equal(archiveFilename('  OpenDirector 宣传片.OPENDIRECTOR.opendirector  '),'OpenDirector 宣传片.opendirector');
  assert.equal(archiveBaseName('cafe\u0301.opendirector'),'café');
  for(const name of ['OpenDirector 宣传片','版本 2.1','片段🎬'])assert.equal(archiveFilenameError(name),'');
});
test('archive delivery rejects path and Windows-reserved names',()=>{
  for(const name of ['', '  ', '../片段','a/b','a\\b','a:b','a"b','a?b','a\nb','CON','com1.note','LPT²','name.','\ud800'])assert.ok(archiveFilenameError(name),JSON.stringify(name));
});
test('name length preserves the Harmony filename limit without splitting emoji',()=>{
  assert.equal(archiveFilenameError('文'.repeat(archiveBaseUnits)),'');assert.ok(archiveFilenameError('文'.repeat(archiveBaseUnits+1)));
  assert.equal(archiveFilenameError('🎬'.repeat(Math.floor(archiveBaseUnits/2))),'');assert.ok(archiveFilenameError('🎬'.repeat(Math.floor(archiveBaseUnits/2)+1)));
  const base=defaultArchiveBaseName('🎬'.repeat(40));assert.equal(base,'🎬'.repeat(Math.floor(archiveBaseUnits/2)));assert.ok((base+'.opendirector').length<80);
});
test('project titles become safe filename defaults without changing the title',()=>{
  assert.equal(defaultArchiveBaseName('介绍/制作:总览'),'介绍_制作_总览');
  assert.equal(defaultArchiveBaseName('CON'),'_CON');assert.equal(defaultArchiveBaseName('...'),'项目');
  assert.equal(defaultArchiveBaseName('演示.opendirector'),'演示');
});
