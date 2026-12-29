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
      commandWindowsPath: 'أضف {other} إلى Path',
      migration: {
        retry: 'إعادة مشاريع قديمة',
        title: 'ترحيل المشاريع القديمة',
        reasons: {
          permission: 'صلاحية قديمة',
          unexpected: 'خطأ قديم',
        },
        found: {
          zero: 'لا مشاريع، الحجم {size}، المتاح {free}',
          one: 'مشروع واحد {count}، الحجم {size}، المتاح {free}',
          two: 'مشروعان {count}، الحجم {size}، المتاح {free}',
          few: '{count} مشاريع، الحجم {size}، المتاح {free}',
          many: '{count} مشروعاً، الحجم {size}، المتاح {free}',
          other: '{count} مشروع، الحجم {size}، المتاح {free}',
        },
        remaining: {
          zero: 'لا مشاريع',
          one: '{from} مشروع متبقٍ',
          two: '{from} مشروعان متبقيان',
          few: '{from} مشاريع متبقية',
          many: '{from} مشروعاً متبقياً',
          other: '{from} مشروع متبقٍ',
        },
      },
    },
    sourceFingerprints: {
      logs: sourceFingerprint(messages['en-US'].logs),
      retry: 'stale',
      running: 'stale',
      commandWindowsPath: 'stale',
      'migration.retry': sourceFingerprint(migrationMessages['en-US'].retry),
      'migration.title': sourceFingerprint(migrationMessages['en-US'].title),
      'migration.reasons.permission': 'stale',
      'migration.reasons.unexpected': 'stale',
      'migration.found': sourceFingerprint(migrationMessages['en-US'].found),
      'migration.remaining': 'stale',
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
  registerCommunityLocale({ locale: 'en-GB', direction: 'ltr', messages: {}, sourceFingerprints: {} });
  registerCommunityLocale({ locale: 'zh-TW', direction: 'ltr', messages: {}, sourceFingerprints: {} });
  try {
    assert.equal(isSupportedLocale('ar-EG'), true);
    assert.equal(directionForLocale('ar-EG'), 'rtl');
    assert.equal(directionForLocale('zh-CN'), 'ltr');
    assert.equal(localeFor('ar-EG'), 'ar-EG');
    assert.equal(localeFor('ar'), 'ar-EG');
    assert.equal(localeFor('en-US'), 'en-US');
    assert.equal(localeFor('en-GB'), 'en-GB');
    assert.equal(localeFor('en-AU'), 'en-US');
    assert.equal(localeFor('zh-CN'), 'zh-CN');
    assert.equal(localeFor('zh-TW'), 'zh-TW');
    assert.equal(localeFor('zh-Hant'), 'zh-CN');
    assert.equal(localeFor('zh-CN,zh;q=0.9'), 'zh-CN');
    assert.equal(localeFor('en-GB,en;q=0.8'), 'en-GB');
    assert.equal(localeFor('fr-FR'), 'en-US');

    const english = localeMessages('ar-EG');
    assert.equal(english.logs, 'فتح مجلد التشخيص');
    assert.equal(english.retry, 'إعادة قديمة');
    assert.equal(english.running, messages['en-US'].running);
    assert.equal(english.failed, messages['en-US'].failed);
    assert.equal(english.commandWindowsPath, messages['en-US'].commandWindowsPath);
    assert.equal(localeMessages('zh-CN').running, messages['zh-CN'].running);

    const migration = migrationMessagesFor('ar-EG');
    assert.equal(migration.retry, 'إعادة مشاريع قديمة');
    assert.notEqual(english.retry, migration.retry);
    assert.equal(migration.title, 'ترحيل المشاريع القديمة');
    assert.equal(migration.reasons.permission, migrationMessages['en-US'].reasons.permission);
    assert.equal(migration.reasons.unexpected, 'خطأ قديم');
    assert.equal(migration.reasons.disabled, migrationMessages['en-US'].reasons.disabled);
    assert.equal(migration.found.one, 'مشروع واحد {count}، الحجم {size}، المتاح {free}');
    assert.equal(migration.found.zero, 'لا مشاريع، الحجم {size}، المتاح {free}');
    assert.deepEqual(migration.remaining, migrationMessages['en-US'].remaining);
  } finally {
    unregisterCommunityLocale('ar-EG');
    unregisterCommunityLocale('en-GB');
    unregisterCommunityLocale('zh-TW');
  }
  assert.equal(isSupportedLocale('ar-EG'), false);
  assert.equal(localeFor('ar-EG'), 'en-US');
});

test('desktop community validation checks placeholders and plural forms', () => {
  const invalidSource = {
    commandWindowsPath: 'Add {directory} to Path in your user environment variables.',
    commandRecovery: 'Could not restore the previous command. The original entry is saved in {directory}.',
    logs: 'Open diagnostics folder',
    found: { one: '{count} project', other: '{count} projects' },
    permission: 'OpenDirector lacks permission to access this folder or file.',
  };
  const invalid = {
    locale: 'ar-EG',
    direction: 'rtl',
    sourceLocale: 'en-US',
    sourceFingerprints: {
      commandWindowsPath: 'stale',
      commandRecovery: 'stale',
      found: 'stale',
      permission: 'stale',
    },
    messages: {
      commandWindowsPath: 'أضف {{folder}} إلى Path',
      commandRecovery: 'احفظ {other}',
      found: { one: '{count} مشروع' },
      permission: 'نص قديم',
    },
  };
  const result = validateCommunityLocaleData({
    locale: 'ar-EG',
    sourceCatalog: invalidSource,
    catalog: invalid.messages,
    metadata: invalid,
    coreKeys: new Set(['logs']),
    criticalKeys: new Set(['commandRecovery', 'permission']),
  });
  assert.ok(result.problems.some((problem) => problem.includes('unsupported brace syntax')));
  assert.ok(result.problems.some((problem) => problem.includes('missing plural form')));
  assert.ok(result.problems.some((problem) => problem.includes('missing core key logs')));
  assert.ok(!result.problems.some((problem) => problem.includes('commandRecovery:')));
  assert.deepEqual(result.outdated.map(({ key }) => key), ['commandRecovery', 'permission']);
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

test('desktop community locale orders same-primary fallback candidates by locale code', () => {
  const orders = [
    ['fr-FR', 'fr-CA'],
    ['fr-CA', 'fr-FR'],
  ];
  try {
    for (const order of orders) {
      unregisterCommunityLocale('fr-CA');
      unregisterCommunityLocale('fr-FR');
      for (const locale of order) {
        registerCommunityLocale({ locale, direction: 'ltr', messages: {}, sourceFingerprints: {} });
      }
      assert.equal(localeFor('fr-BE'), 'fr-CA', `fallback for ${order.join(' -> ')}`);
      assert.equal(localeFor('fr'), 'fr-CA', `primary for ${order.join(' -> ')}`);
      assert.equal(localeFor('fr-CA'), 'fr-CA', `exact fr-CA for ${order.join(' -> ')}`);
      assert.equal(localeFor('fr-FR'), 'fr-FR', `exact fr-FR for ${order.join(' -> ')}`);
      assert.equal(localeFor('fr_CA'), 'fr-CA', `normalized exact for ${order.join(' -> ')}`);
      assert.equal(localeFor('en-US'), 'en-US');
      assert.equal(localeFor('en-AU'), 'en-US');
      assert.equal(localeFor('zh-Hant'), 'zh-CN');
    }
  } finally {
    unregisterCommunityLocale('fr-CA');
    unregisterCommunityLocale('fr-FR');
  }
});
