import {readFile, writeFile, mkdir} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {resolve} from 'node:path';
import {parseArgs} from 'node:util';
import {compile} from 'json-schema-to-typescript';

const root = new URL('../', import.meta.url);
const {values} = parseArgs({options: {check: {type: 'boolean'}, schema: {type: 'string'}, output: {type: 'string'}}});
const schema = JSON.parse(await readFile(values.schema ? resolve(values.schema) : new URL('generated/catalog.schema.json', root), 'utf8'));
const content = await compile(schema, 'OpenDirectorContracts', {
  bannerComment: '/* Generated from authoritative JSON Schema. Run npm run contracts:generate. */',
  unreachableDefinitions: true,
  style: {singleQuote: true, semi: true},
});
const destination = values.output ? resolve(values.output) : new URL('generated/typescript/index.d.ts', root);
if (values.check) {
  const existing = await readFile(destination, 'utf8').catch(() => '');
  if (existing !== content) throw new Error('GENERATED_TYPES_DRIFT: run npm run contracts:generate');
  console.log('Generated TypeScript matches the schema catalog.');
} else {
  await mkdir(new URL('generated/typescript/', root), {recursive: true});
  await writeFile(destination, content);
  console.log(`Generated ${typeof destination === 'string' ? destination : fileURLToPath(destination)}`);
}
