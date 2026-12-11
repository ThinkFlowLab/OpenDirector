import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  messages, localeFor, isSupportedLocale, supportedLocales,
  readLocalePreference, writeLocalePreference,
} from '../src/locale.mjs';
import { migrationMessages } from '../src/migration-locale.mjs';

test('Desktop locale mapping and IPC allowlist cover Arabic', () => {
  assert.deepEqual(supportedLocales, ['en-US', 'zh-CN', 'ar-EG']);
  assert.equal(localeFor('ar'), 'ar-EG');
  assert.equal(localeFor('ar-EG'), 'ar-EG');
  assert.equal(localeFor('zh-Hant'), 'zh-CN');
  assert.equal(localeFor('fr-FR'), 'en-US');
  assert.equal(localeFor(undefined), 'en-US');
  assert.equal(isSupportedLocale('ar-EG'), true);
  assert.equal(isSupportedLocale('ar'), false);
  assert.equal(isSupportedLocale('fr-FR'), false);
  for (const locale of supportedLocales) {
    assert.ok(messages[locale], locale);
    assert.ok(migrationMessages[locale], locale);
  }
});

test('Switching to Arabic persists and is restored on relaunch', async () => {
  const directory = await mkdtemp(join(tmpdir(), 'od-locale-'));
  const file = join(directory, 'locale');
  try {
    assert.equal(readLocalePreference(file, 'ar-EG'), 'ar-EG');
    assert.equal(writeLocalePreference(file, 'fr-FR'), false);
    assert.equal(writeLocalePreference(file, 'ar-EG'), true);
    assert.equal(await readFile(file, 'utf8'), 'ar-EG');
    // A fresh launch reads the persisted choice over the system locale.
    const restored = readLocalePreference(file, 'en-US');
    assert.equal(restored, 'ar-EG');
    assert.equal(messages[restored].quit, messages['ar-EG'].quit);
    assert.equal(migrationMessages[restored].title, migrationMessages['ar-EG'].title);
  } finally { await rm(directory, { recursive: true, force: true }); }
});
