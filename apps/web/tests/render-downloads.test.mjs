import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {stripTypeScriptTypes} from 'node:module';

// Exercise the native URL boundary itself, without mocking or loading ArkWeb.
const source=await readFile(new URL('../../harmony/entry/src/main/ets/services/WorkbenchDownloads.ets',import.meta.url),'utf8');
const fragment=source.match(/export function localDownload\([\s\S]*?\n}/)[0];
const code=stripTypeScriptTypes(fragment);
const {localDownload}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
test('Harmony saves the authenticated common render route and rejects other origins or malformed paths',()=>{
  const origin='http://127.0.0.1:12345',id='10000000-0000-4000-8000-000000000001',token='t'.repeat(43);
  const path=`/api/v1/projects/${id}/render-downloads/${id}/${token}`;
  assert.equal(localDownload(origin+path,origin),true);
  assert.equal(localDownload(origin+`/api/v1/projects/${id}/assets/${id}/content?download=true`,origin),true);
  for(const url of ['https://example.com'+path,'http://127.0.0.1:12346'+path,origin+'.example.com/'+path,
    origin+path+'?redirect=https://example.com',origin+path+'/../file',origin+path.slice(0,-40)])
    assert.equal(localDownload(url,origin),false,url);
});
