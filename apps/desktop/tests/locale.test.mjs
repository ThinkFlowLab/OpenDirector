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
  assert.equal(localeFor('ar_EG'), 'ar-EG');
  assert.equal(localeFor('ar-SA'), 'ar-EG');
  assert.equal(localeFor('zh_CN'), 'zh-CN');
  assert.equal(localeFor('ar-EG\n'), 'ar-EG');
  assert.equal(localeFor('arn'), 'en-US');
  assert.equal(localeFor('arn-CL'), 'en-US');
  assert.equal(localeFor('zh-Hant'), 'zh-CN');
  assert.equal(localeFor('fr-FR'), 'en-US');
  assert.equal(localeFor(undefined), 'en-US');
  assert.equal(isSupportedLocale('ar-EG'), true);
  assert.equal(isSupportedLocale('ar'), false);
  assert.equal(isSupportedLocale('fr-FR'), false);
  assert.equal(
    messages['ar-EG'].interrupted,
    'توقفت الخدمة المحلية. أعد تشغيل OpenDirector لإعادة الاتصال. لن تُلغى المهام البعيدة الحالية تلقائيًا.',
  );
  assert.equal(messages['ar-EG'].startup, 'تعذّر بدء OpenDirector');
  assert.equal(messages['ar-EG'].commandMissing, 'تثبيت أمر OpenDirector في الطرفية');
  assert.equal(messages['ar-EG'].quit, 'إنهاء');
  for (const locale of supportedLocales) {
    assert.ok(messages[locale], locale);
    assert.ok(migrationMessages[locale], locale);
  }
});

function keyPaths(value, prefix = '') {
  if (!value || typeof value !== 'object') return [prefix];
  return Object.entries(value).flatMap(([key, child]) =>
    keyPaths(child, prefix ? `${prefix}.${key}` : key));
}

test('Desktop catalogs expose the same keys in every locale', () => {
  for (const catalog of [messages, migrationMessages]) {
    const expected = keyPaths(catalog['en-US']).sort();
    const collapsePlurals = paths => [...new Set(paths.map(path =>
      path.replace(/\.(zero|one|two|few|many|other)$/, '')))].sort();
    assert.deepEqual(
      collapsePlurals(keyPaths(catalog['ar-EG'])),
      collapsePlurals(expected),
      'ar-EG',
    );
    const zh = keyPaths(catalog['zh-CN']).sort();
    assert.deepEqual(
      zh,
      expected.filter((key) => !key.endsWith('.one')),
      'zh-CN',
    );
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
    const restored = readLocalePreference(file, 'en-US');
    assert.equal(restored, 'ar-EG');
    assert.equal(messages[restored].quit, messages['ar-EG'].quit);
    assert.equal(migrationMessages[restored].title, migrationMessages['ar-EG'].title);
  } finally { await rm(directory, { recursive: true, force: true }); }
});
