import json
import re
from pathlib import Path

OFFICIAL_LOCALES = ('zh-CN', 'en-US')
SOURCE_LOCALE = 'en-US'
PLURAL_CATEGORIES = ('zero', 'one', 'two', 'few', 'many', 'other')
PLURAL_FORMS = {
    'en-US': ('one', 'other'),
    'zh-CN': ('other',),
    'ar-EG': ('zero', 'one', 'two', 'few', 'many', 'other'),
}

CRITICAL_ERROR_CODES = frozenset({
    'voice_delete_unsupported',
    'voice_provider_quota',
    'motion_provider_permission',
    'motion_provider_quota',
    'harness_quota',
    'model_storage_invalid',
    'model_storage_incomplete',
    'seed_audio_storage',
    'seed_audio_storage_rejected',
    'seed_audio_storage_timeout',
    'seed_audio_storage_unreachable',
    'workshop_discard_confirmation',
    'workshop_replace_confirmation',
    'conversation_storage_corrupt',
    'catalog_storage_error',
})

_registry = {}


def canonical_source(entry):
    if isinstance(entry, str):
        return 's:' + json.dumps(entry, ensure_ascii=False, separators=(',', ':'))
    return 'p:' + json.dumps(entry, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def source_fingerprint(entry):
    canonical = canonical_source(entry)
    value = 0xcbf29ce484222325
    for byte in canonical.encode('utf-8'):
        value ^= byte
        value = (value * 0x100000001b3) & 0xffffffffffffffff
    return f'{value:016x}'


def plural_categories(locale):
    if locale in PLURAL_FORMS:
        return list(PLURAL_FORMS[locale])
    primary = str(locale).lower().split('-')[0]
    if primary == 'ar':
        return list(PLURAL_FORMS['ar-EG'])
    if primary in {'zh', 'ja', 'ko'}:
        return ['other']
    if primary == 'en':
        return list(PLURAL_FORMS['en-US'])
    return ['other']


def _template_info(template):
    placeholders = set(re.findall(r'\{([A-Za-z_]\w*)\}', template))
    problems = []
    if '{{' in template or '}}' in template or re.search(r'\{[A-Za-z_]\w*\s*,', template):
        problems.append('unsupported brace syntax')
    stripped = re.sub(r'\{[A-Za-z_]\w*\}', '', template)
    if '{' in stripped or '}' in stripped:
        problems.append('malformed placeholder braces')
    return placeholders, problems


def _show_set(values):
    return ' '.join(f'{{{name}}}' for name in sorted(values)) or '(none)'


def validate_message_entry(source_entry, translation, locale):
    problems = []
    if isinstance(source_entry, str):
        if not isinstance(translation, str):
            return ['must be a text message like en-US']
        _, syntax = _template_info(translation)
        problems.extend(syntax)
        expected, _ = _template_info(source_entry)
        actual, _ = _template_info(translation)
        if actual != expected:
            problems.append(f'placeholders are {_show_set(actual)}, en-US has {_show_set(expected)}')
        return problems
    if not isinstance(source_entry, dict):
        return ['invalid en-US source']
    if isinstance(translation, str):
        if plural_categories(locale) != ['other']:
            return ['must be a plural object like en-US']
        _, syntax = _template_info(translation)
        problems.extend(syntax)
        expected, _ = _template_info(source_entry.get('other', ''))
        actual, _ = _template_info(translation)
        if actual != expected:
            problems.append(f'placeholders are {_show_set(actual)}, en-US has {_show_set(expected)}')
        return problems
    if not isinstance(translation, dict):
        return ['entry must be a string or plural object']
    forms = {}
    for form, value in translation.items():
        if form not in PLURAL_CATEGORIES:
            problems.append(f'unknown plural form "{form}"')
            continue
        if not isinstance(value, str):
            problems.append(f'plural form "{form}" must be a string')
            continue
        placeholders, syntax = _template_info(value)
        problems.extend(f'plural form "{form}" {problem}' for problem in syntax)
        forms[form] = placeholders
    for category in plural_categories(locale):
        if category not in forms:
            problems.append(f'missing plural form "{category}"')
    for form, placeholders in forms.items():
        expected, _ = _template_info(source_entry.get(form, source_entry.get('other', '')))
        if placeholders == expected:
            continue
        if form in {'zero', 'one', 'two'} and placeholders == expected - {'count'}:
            continue
        problems.append(
            f'{form}: placeholders are {_show_set(placeholders)}, en-US has {_show_set(expected)}'
        )
    return problems


def register_community_locale(locale, *, direction, messages, source_fingerprints=None, display_name=None):
    if not isinstance(locale, str) or not locale or locale in OFFICIAL_LOCALES:
        raise ValueError('Community locale must use a non-official locale code')
    if direction not in {'ltr', 'rtl'}:
        raise ValueError(f'Invalid direction for {locale}')
    if not isinstance(messages, dict):
        raise ValueError(f'Missing messages for {locale}')
    _registry[locale] = {
        'locale': locale,
        'direction': direction,
        'displayName': display_name,
        'messages': dict(messages),
        'sourceFingerprints': dict(source_fingerprints or {}),
    }


def unregister_community_locale(locale):
    return _registry.pop(locale, None) is not None


def clear_community_locales():
    _registry.clear()


def get_community_locale(locale):
    return _registry.get(locale)


def list_community_locales():
    return list(_registry.values())


def is_community_locale(locale):
    return locale in _registry


def direction_for_locale(locale):
    return _registry.get(locale, {}).get('direction', 'ltr')


def locale_for_language(value):
    raw = (value or '').strip()
    if not raw:
        return 'zh-CN'
    primary = raw.split(',', 1)[0].split(';', 1)[0].strip().lower()
    if primary.startswith('zh'):
        return 'zh-CN'
    for definition in _registry.values():
        code = str(definition['locale']).lower()
        if primary == code or primary.split('-')[0] == code.split('-')[0]:
            return definition['locale']
    return 'en-US'


def validate_community_locale(locale, source_messages, messages, fingerprints=None):
    problems = []
    missing = []
    outdated = []
    for key, source in source_messages.items():
        if key not in messages:
            missing.append(key)
            continue
        for problem in validate_message_entry(source, messages[key], locale):
            problems.append(f'{locale}: {key}: {problem}')
        expected = source_fingerprint(source)
        if (fingerprints or {}).get(key) != expected:
            outdated.append(key)
    for key in messages:
        if key not in source_messages:
            problems.append(f'{locale}: extra key {key}')
    return {'problems': problems, 'missing': missing, 'outdated': outdated}


def resolve_community_entry(locale, key, source_entry, critical=False):
    definition = _registry.get(locale)
    if not definition or key not in definition['messages']:
        return None
    translation = definition['messages'][key]
    if isinstance(source_entry, str) and not isinstance(translation, str):
        return None
    if isinstance(source_entry, dict) and not isinstance(translation, (str, dict)):
        return None
    expected = source_fingerprint(source_entry)
    if definition['sourceFingerprints'].get(key) != expected and critical:
        return None
    return translation


def render_message(entry, locale, params=None, category=None):
    if isinstance(entry, str):
        template = entry
    else:
        selected = category or (
            'one' if params and params.get('count') == 1 and 'one' in entry else 'other'
        )
        template = entry.get(selected, entry.get('other', ''))
    if not params:
        return template
    return re.sub(
        r'\{([A-Za-z_]\w*)\}',
        lambda match: str(params[match.group(1)]) if match.group(1) in params else match.group(0),
        template,
    )


def _load_builtin_locales():
    directory = Path(__file__).with_name('community_locales')
    if not directory.is_dir():
        return
    for path in sorted(directory.glob('*.json')):
        data = json.loads(path.read_text(encoding='utf-8'))
        register_community_locale(
            data['locale'],
            direction=data['direction'],
            messages=data.get('messages', {}),
            source_fingerprints=data.get('sourceFingerprints', {}),
            display_name=data.get('displayName'),
        )


_load_builtin_locales()
