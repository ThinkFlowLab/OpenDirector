import {test} from 'node:test';
import assert from 'node:assert/strict';
import {build} from 'vite';
import {resolve} from 'node:path';
import {mkdtemp,writeFile,rm} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const output=await build({configFile:false,logLevel:'silent',build:{ssr:resolve(import.meta.dirname,'fixtures/chat-markdown.tsx'),write:false,minify:false}});
const chunk=(Array.isArray(output)?output[0]:output).output.find(c=>c.type==='chunk');
const temporary=await mkdtemp(resolve(import.meta.dirname,'../../../.local/markdown-test-'));
const entry=resolve(temporary,'fixture.mjs');await writeFile(entry,chunk.code);
const {render,chatLink}=await import(pathToFileURL(entry).href);await rm(temporary,{recursive:true});
test('chat renders headings, nested lists, quotes and fenced code without changing content',()=>{
 const html=render('# 标题\n\n**重点**与*强调*、`code`\n\n1. 第一项\n   - 嵌套项\n\n> 引用\n\n```js\nconst x = "<tag>";\n```');
 for(const tag of ['<h1>标题</h1>','<strong>重点</strong>','<em>强调</em>','<ol>','<ul>','<blockquote>','<pre>'])assert.ok(html.includes(tag),tag);
 assert.ok(html.includes('&lt;tag&gt;'));
});
test('GFM tables, autolinks, strikethrough and readonly task lists render',()=>{
 const html=render('| 项目 | 内容 |\n| --- | --- |\n| A | ~~旧~~ |\n\n- [x] 完成\n\nhttps://example.com/path');
 for(const s of ['chat-markdown-table','<table>','<del>旧</del>','disabled=""','target="_blank"','rel="noopener noreferrer"'])assert.ok(html.includes(s),s);
});
test('raw HTML, executable links and remote image requests stay out of rendered chat',()=>{
 const html=render('<script>alert(1)</script>\n\n[危险](javascript:alert%281%29) ![参考](https://example.com/image.png)\n\n<iframe src="https://example.com"></iframe>');
 assert.ok(!/<script|<iframe|<img|javascript:/i.test(html));assert.ok(html.includes('图片：参考'));assert.ok(html.includes('referrerPolicy="no-referrer"'));
 for(const u of ['javascript:alert(1)','data:text/html,test','file:///tmp/secret','//example.com','https://user:secret@example.com','/api/private'])assert.equal(chatLink(u),'');
});
test('incomplete streaming Markdown remains renderable and final source is preserved',()=>{
 for(const text of ['**未完','```ts\nconst x = 1;','[来源](https://example.com','| A | B |\n|---|---|'])assert.ok(render(text).includes('chat-markdown'));
 assert.ok(render('第一行\n\n第二行').includes('<p>第二行</p>'));
});
