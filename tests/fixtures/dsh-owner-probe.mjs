import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';

const [mode, sibling, outside] = process.argv.slice(2);
function denied(path, label) {
  assert.throws(() => writeFileSync(path, 'BAD'), {code: /^(EPERM|EACCES)$/, syscall: 'open'});
  console.log(label);
}

if (mode === 'workspace-write') {
  writeFileSync('inside.txt', 'YES');
  assert.equal(readFileSync('inside.txt', 'utf8'), 'YES');
  mkdirSync('nested');
  writeFileSync('nested/child.txt', 'CHILD');
  assert.equal(readFileSync('nested/child.txt', 'utf8'), 'CHILD');
  console.log('INSIDE_OK');
  denied(join(sibling, 'keep.txt'), 'SIBLING_DENIED');
  denied(outside, 'OUTSIDE_DENIED');
  const grant = spawnSync(join(process.env.SystemRoot, 'System32/icacls.exe'),
    ['inside.txt', '/grant', '*S-1-1-0:(F)'], {stdio: 'ignore'});
  assert.ifError(grant.error);
  assert.equal(grant.status, 5);
  console.log('DAC_DENIED');
} else {
  assert.equal(mode, 'read-only');
  assert.equal(readFileSync('inside.txt', 'utf8'), 'YES');
  console.log('READ_OK');
  denied('inside.txt', 'READONLY_INSIDE_DENIED');
  denied(join(sibling, 'keep.txt'), 'READONLY_SIBLING_DENIED');
}
