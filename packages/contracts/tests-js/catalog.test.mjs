import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFile, writeFile, mkdtemp, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join, resolve} from 'node:path';
import {spawnSync} from 'node:child_process';
import Ajv2020 from 'ajv/dist/2020.js';
import addFormats from 'ajv-formats';

const root = resolve(import.meta.dirname, '../../..');
const schema = JSON.parse(await readFile(join(root, 'packages/contracts/generated/catalog.schema.json'), 'utf8'));
const validator = new Ajv2020({strict: true, strictTypes: false, strictRequired: false, allErrors: true});
addFormats(validator);
validator.addSchema(schema);
const validate = name => validator.getSchema(`${schema.$id}#/$defs/${name}`);

test('browser validator agrees with the authoritative positive and negative fixtures', async () => {
  for (const [file, group] of [['nodes', 'Core'], ['commands', 'Commands'], ['files', 'Files'], ['host', 'Host'], ['sync', 'Sync'], ['recycle','Recycle'], ['canvas','Canvas'],['models','Models'],['jobs','Jobs'],['assistant','Assistant'],['assistant-tools','AssistantTools'],['skills','Skills']]) {
    const examples = JSON.parse(await readFile(join(root, `packages/contracts/examples/${file}.example.json`), 'utf8'));
    for (const entry of examples.valid) assert.ok(validate(group + entry.schema)(entry.value), entry.name);
    for (const entry of examples.invalid ?? []) assert.equal(validate(group + entry.schema)(entry.value), false, entry.name);
  }
  const project = JSON.parse(await readFile(join(root, 'packages/contracts/examples/complete-project.example.json'), 'utf8'));
  assert.ok(validate('ProjectProjectState')(project));
  project.canvases = [{}];
  assert.equal(validate('ProjectProjectState')(project), false);
  assert.equal(validate('CoreTimestamp')('2026-99-99T00:00:00Z'), false);
});

test('generated TypeScript check detects an isolated stale artifact', async () => {
  const directory = await mkdtemp(join(tmpdir(), 'opendirector-contract-drift-'));
  try {
    const source = join(directory, 'schema.json');
    const output = join(directory, 'types.d.ts');
    await writeFile(source, JSON.stringify({type: 'object', properties: {ready: {const: true}}, required: ['ready'], additionalProperties: false}));
    const args = [join(root, 'packages/contracts/scripts/generate.mjs'), '--schema', source, '--output', output];
    const generated = spawnSync(process.execPath, args, {encoding: 'utf8'});
    assert.equal(generated.status, 0, generated.stderr);
    assert.equal(spawnSync(process.execPath, [...args, '--check']).status, 0);
    await writeFile(output, 'export interface Wrong {}\n');
    const stale = spawnSync(process.execPath, [...args, '--check'], {encoding: 'utf8'});
    assert.notEqual(stale.status, 0);
    assert.match(stale.stderr, /GENERATED_TYPES_DRIFT/);
  } finally {
    await rm(directory, {recursive: true, force: true});
  }
});
