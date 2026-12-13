import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
import {mkdtemp,writeFile,rm} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const output=await build({configFile:false,logLevel:'silent',build:{ssr:resolve(import.meta.dirname,'fixtures/web-sources.tsx'),write:false,minify:false}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(c=>c.type==='chunk');
const temp=await mkdtemp(resolve(import.meta.dirname,'../../../.local/source-test-'));const entry=resolve(temp,'fixture.mjs');await writeFile(entry,chunk.code);
const {render,webSources}=await import(pathToFileURL(entry).href);await rm(temp,{recursive:true});
const call=(name,data,status='succeeded')=>({intent:{name},result:{status,data}});
const row={url:'https://example.com/guide',title:'构图',evidence:'search_summary'};
test('cards use successful actual research receipts, deduplicate pages and distinguish full text',()=>{
 const calls=[call('web_search',{sources:[row],fetchedAt:'2026-11-23T01:00:00Z'}),call('web_read',{source:{...row,evidence:'page_text',fingerprint:'sha256:fixture',fetchedAt:'2026-11-23T01:01:00Z'}}),call('web_search',{sources:[row]})];
 assert.equal(webSources(calls).length,1);assert.equal(webSources(calls)[0].read,true);
 const html=render(calls);assert.ok(html.includes('已读取正文'));assert.ok(html.includes('https://example.com/guide'));assert.ok(html.includes('noopener noreferrer'));
});
test('failed, unrelated and unsafe sources never become cards',()=>{
 assert.equal(render([call('web_read',{source:row},'failed'),call('node_read',{source:row}),call('web_search',{sources:[{...row,url:'javascript:alert(1)'}]})]),'');
 assert.ok(render([call('web_search',{sources:[row]})]).includes('搜索摘要'));
});
