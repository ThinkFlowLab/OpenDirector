import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isSupportedLocale,
  directionForLocale,
  localeFor,
  localeMessages,
  messages,
} from '../src/locale.mjs';
import { migrationMessages, migrationMessagesFor } from '../src/migration-locale.mjs';
import {
  registerCommunityLocale,
  unregisterCommunityLocale,
  validateCommunityCatalog,
  sourceFingerprint,
} from '../src/community-locale.mjs';
import {
  sourceFingerprint as sharedFingerprint,
  validateCommunityLocaleData,
} from '../../../scripts/lib/i18n-community.mjs';

function fixture() {
  return {
    locale: 'ar-EG',
    direction: 'rtl',
    displayName: 'العربية',
    messages: {
      logs: 'فتح مجلد التشخيص',
      retry: 'إعادة قديمة',
      running: 'تحذير قديم بشأن الرسوم',
      commandWindowsPath: 'أضف {directory} إلى Path',
      title: 'ترحيل المشاريع القديمة',
      reasons: {
        permission: 'صلاحية قديمة',
        unexpected: 'خطأ قديم',
      },
      found: {
        zero: 'لا مشاريع',
        one: '{count} مشروع',
        two: '{count} مشروعان',
        few: '{count} مشاريع',
        many: '{count} مشروعاً',
        other: '{count} مشروع',
      },
    },
    sourceFingerprints: {
      logs: sourceFingerprint(messages['en-US'].logs),
      retry: 'stale',
      running: 'stale',
      commandWindowsPath: sourceFingerprint(messages['en-US'].commandWindowsPath),
      title: sourceFingerprint(migrationMessages['en-US'].title),
      'reasons.permission': 'stale',
      'reasons.unexpected': 'stale',
      found: sourceFingerprint(migrationMessages['en-US'].found),
    },
  };
}

test('desktop community locale uses shared fingerprints and fallback rules', () => {
  assert.equal(sourceFingerprint('Hello {name}'), '80018fa4ae83dda7');
  assert.equal(
    sourceFingerprint({ one: '1 {count}', other: '{count} items' }),
    'cec33224793906ba',
  );
  assert.deepEqual(sourceFingerprint({ one: '1 {count}', other: '{count} items' }),
    sharedFingerprint({ one: '1 {count}', other: '{count} items' }));
  registerCommunityLocale(fixture());
  try {
    assert.equal(isSupportedLocale('ar-EG'), true);
    assert.equal(directionForLocale('ar-EG'), 'rtl');
    assert.equal(directionForLocale('zh-CN'), 'ltr');
    assert.equal(localeFor('ar-EG'), 'ar-EG');
    assert.equal(localeFor('ar'), 'ar-EG');
    assert.equal(localeFor('zh-CN'), 'zh-CN');
    assert.equal(localeFor('fr-FR'), 'en-US');

    const english = localeMessages('ar-EG');
    assert.equal(english.logs, 'فتح مجلد التشخيص');
    assert.equal(english.retry, 'إعادة قديمة');
    assert.equal(english.running, messages['en-US'].running);
    assert.equal(english.failed, messages['en-US'].failed);
    assert.equal(english.commandWindowsPath, 'أضف {directory} إلى Path');
    assert.equal(localeMessages('zh-CN').running, messages['zh-CN'].running);

    const migration = migrationMessagesFor('ar-EG');
    assert.equal(migration.title, 'ترحيل المشاريع القديمة');
    assert.equal(migration.reasons.permission, migrationMessages['en-US'].reasons.permission);
    assert.equal(migration.reasons.unexpected, 'خطأ قديم');
    assert.equal(migration.reasons.disabled, migrationMessages['en-US'].reasons.disabled);
    assert.equal(migration.found.one, '{count} مشروع');
    assert.equal(migration.found.zero, 'لا مشاريع');
  } finally {
    unregisterCommunityLocale('ar-EG');
  }
  assert.equal(isSupportedLocale('ar-EG'), false);
  assert.equal(localeFor('ar-EG'), 'en-US');
});

test('desktop community validation checks placeholders and plural forms', () => {
  const invalid = {
    locale: 'ar-EG',
    direction: 'rtl',
    sourceLocale: 'en-US',
    sourceFingerprints: {},
    messages: {
      commandWindowsPath: 'أضف {{folder}} إلى Path',
      commandRecovery: 'احفظ {other}',
      found: { one: '{count} مشروع' },
      reasons: {},
    },
  };
  const result = validateCommunityLocaleData({
    locale: 'ar-EG',
    sourceCatalog: messages['en-US'],
    catalog: invalid.messages,
    metadata: invalid,
    coreKeys: new Set(['logs']),
    criticalKeys: new Set(['commandRecovery', 'reasons.permission']),
  });
  assert.ok(result.problems.some((problem) => problem.includes('unsupported brace syntax')));
  assert.ok(result.problems.some((problem) => problem.includes('placeholders are')));
  assert.ok(result.problems.some((problem) => problem.includes('missing core key')));
  assert.deepEqual(result.outdated.map(({ key }) => key), ['commandRecovery', 'commandWindowsPath']);
  assert.ok(result.outdated.some(({ key, critical }) => key === 'commandRecovery' && critical));

  const desktopProblems = validateCommunityCatalog({
    locale: 'ar-EG',
    sourceCatalog: migrationMessages['en-US'],
    catalog: {
      title: 'ترحيل',
      found: { one: '{count} مشروع' },
      remaining: { one: 'متبقي {count}', other: 'متبقي {count}', few: 'x', many: 'y', zero: 'z', two: 't' },
      statuses: {},
      reasons: {},
    },
  });
  assert.ok(desktopProblems.some((problem) => problem.includes('missing plural form')));
  assert.ok(desktopProblems.some((problem) => problem.includes('missing key reasons.permission')));
});
