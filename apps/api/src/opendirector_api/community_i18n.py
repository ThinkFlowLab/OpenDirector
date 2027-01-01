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
    'folder_browse_failed',
    'edit_handoff_forbidden',
    'edit_handoff_changed',
    'source_unauthorized',
    'voice_delete_unsupported',
    'voice_provider_error',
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
    'audio_subtitle_transport',
    'audio_video_link_storage',
    'audio_video_source',
    'opendev_magi_url',
    'opendev_magi_local_reference',
    'bigmodel_video_cancel',
    'openrouter_video_cancel',
    'runninghub_cancel',
    'kling_cancel',
    'submission_unknown',
    'workshop_discard_confirmation',
    'workshop_replace_confirmation',
    'workshop_analysis_auth',
    'conversation_storage_corrupt',
    'catalog_storage_error',
    'skill_read_only',
    'local_h3_integrity',
    'local_h3_uninstall_empty',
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


_ONE_MANY_OTHER = ('one', 'many', 'other')
_PLURAL_CATEGORY_PRIMARY = {
    'ar': ('zero', 'one', 'two', 'few', 'many', 'other'),
    'zh': ('other',),
    'ja': ('other',),
    'ko': ('other',),
    'th': ('other',),
    'vi': ('other',),
    'id': ('other',),
    'ms': ('other',),
    'lo': ('other',),
    'my': ('other',),
    'km': ('other',),
    'fr': _ONE_MANY_OTHER,
    'es': _ONE_MANY_OTHER,
    'it': _ONE_MANY_OTHER,
    'pt': _ONE_MANY_OTHER,
    'ca': _ONE_MANY_OTHER,
    'ru': ('one', 'few', 'many', 'other'),
    'uk': ('one', 'few', 'many', 'other'),
    'pl': ('one', 'few', 'many', 'other'),
    'cs': ('one', 'few', 'many', 'other'),
    'sk': ('one', 'few', 'many', 'other'),
    'he': ('one', 'two', 'other'),
    'en': ('one', 'other'),
    'de': ('one', 'other'),
    'nl': ('one', 'other'),
    'sv': ('one', 'other'),
    'da': ('one', 'other'),
    'nb': ('one', 'other'),
    'no': ('one', 'other'),
    'fi': ('one', 'other'),
    'et': ('one', 'other'),
    'hu': ('one', 'other'),
    'tr': ('one', 'other'),
    'el': ('one', 'other'),
    'bg': ('one', 'other'),
    'eu': ('one', 'other'),
    'gl': ('one', 'other'),
    'af': ('one', 'other'),
    'fa': ('one', 'other'),
    'ur': ('one', 'other'),
    'hi': ('one', 'other'),
}


def _locale_primary(locale):
    return str(locale or '').strip().lower().replace('_', '-').split('-')[0]


def plural_categories(locale):
    return list(_PLURAL_CATEGORY_PRIMARY.get(_locale_primary(locale), ('other',)))


def plural_category(locale, count):
    try:
        number = abs(float(count))
    except (TypeError, ValueError):
        return 'other'
    is_integer = number.is_integer()
    i = int(number)
    v = 0 if is_integer else 1
    primary = _locale_primary(locale)
    if primary == 'ar':
        if number == 0:
            return 'zero'
        if number == 1:
            return 'one'
        if number == 2:
            return 'two'
        mod100 = i % 100
        if 3 <= mod100 <= 10 and is_integer:
            return 'few'
        if 11 <= mod100 <= 99 and is_integer:
            return 'many'
        return 'other'
    if primary in {'fr', 'es', 'it', 'pt', 'ca'}:
        if is_integer and i in (0, 1):
            return 'one'
        if is_integer and i != 0 and i % 1000000 == 0:
            return 'many'
        return 'other'
    if primary in {'ru', 'uk'}:
        if not is_integer:
            return 'other'
        mod10, mod100 = i % 10, i % 100
        if mod10 == 1 and mod100 != 11:
            return 'one'
        if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14:
            return 'few'
        if mod10 == 0 or 5 <= mod10 <= 9 or 11 <= mod100 <= 14:
            return 'many'
        return 'other'
    if primary == 'pl':
        if not is_integer:
            return 'other'
        mod10, mod100 = i % 10, i % 100
        if i == 1:
            return 'one'
        if 2 <= mod10 <= 4 and not 12 <= mod100 <= 14:
            return 'few'
        if mod10 <= 1 or 5 <= mod10 <= 9 or 12 <= mod100 <= 14:
            return 'many'
        return 'other'
    if primary in {'cs', 'sk'}:
        if is_integer and i == 1:
            return 'one'
        if is_integer and 2 <= i <= 4:
            return 'few'
        if not is_integer:
            return 'many'
        return 'other'
    if primary == 'he':
        if is_integer and i == 1:
            return 'one'
        if is_integer and i == 2:
            return 'two'
        return 'other'
    if primary in {'en', 'de', 'nl', 'sv', 'da', 'nb', 'no', 'fi', 'et', 'hu', 'tr', 'el',
                   'bg', 'eu', 'gl', 'af', 'fa', 'ur', 'hi'}:
        return 'one' if is_integer and i == 1 else 'other'
    return 'other'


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


def entry_shape_problems(entry, locale):
    problems = []
    if isinstance(entry, str):
        _, syntax = _template_info(entry)
        problems.extend(syntax)
        return problems
    if not isinstance(entry, dict):
        return ['entry must be a string or plural object']
    forms = set()
    for form, value in entry.items():
        if form not in PLURAL_CATEGORIES:
            problems.append(f'unknown plural form "{form}"')
            continue
        if not isinstance(value, str):
            problems.append(f'plural form "{form}" must be a string')
            continue
        forms.add(form)
        _, syntax = _template_info(value)
        problems.extend(f'plural form "{form}" {problem}' for problem in syntax)
    for category in plural_categories(locale):
        if category not in forms:
            problems.append(f'missing plural form "{category}"')
    return problems


def entry_compatibility_problems(source_entry, translation, locale):
    problems = []
    if isinstance(source_entry, str):
        if not isinstance(translation, str):
            return ['must be a text message like en-US']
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
        expected, _ = _template_info(source_entry.get('other', ''))
        actual, _ = _template_info(translation)
        if actual != expected:
            problems.append(f'placeholders are {_show_set(actual)}, en-US has {_show_set(expected)}')
        return problems
    if not isinstance(translation, dict):
        return ['entry must be a string or plural object']
    for form, value in translation.items():
        if not isinstance(value, str):
            continue
        expected, _ = _template_info(source_entry.get(form, source_entry.get('other', '')))
        actual, _ = _template_info(value)
        if actual == expected:
            continue
        if form in {'zero', 'one', 'two'} and actual == expected - {'count'}:
            continue
        problems.append(
            f'{form}: placeholders are {_show_set(actual)}, en-US has {_show_set(expected)}'
        )
    return problems


def validate_message_entry(source_entry, translation, locale):
    problems = []
    if isinstance(source_entry, str) and not isinstance(translation, str):
        return ['must be a text message like en-US']
    problems.extend(entry_shape_problems(translation, locale))
    problems.extend(entry_compatibility_problems(source_entry, translation, locale))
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


def _locale_code_sort_key(definition):
    code = str(definition['locale'])
    return (code.lower(), code)


def _sorted_community_definitions():
    return sorted(_registry.values(), key=_locale_code_sort_key)


def locale_for_language(value):
    raw = (value or '').strip()
    if not raw:
        return 'zh-CN'
    primary = raw.split(',', 1)[0].split(';', 1)[0].strip().lower().replace('_', '-')
    for code in OFFICIAL_LOCALES:
        if code.lower() == primary:
            return code
    definitions = _sorted_community_definitions()
    for definition in definitions:
        code = str(definition['locale']).lower().replace('_', '-')
        if primary == code:
            return definition['locale']
    language = primary.split('-')[0]
    if language == 'zh':
        return 'zh-CN'
    if language == 'en':
        return 'en-US'
    for definition in definitions:
        code = str(definition['locale']).lower().replace('_', '-')
        if code.split('-')[0] == language:
            return definition['locale']
    return 'en-US'


def validate_community_locale(locale, source_messages, messages, fingerprints=None):
    problems = []
    missing = []
    outdated = []
    retired = []
    fingerprints = fingerprints or {}
    for key in sorted(messages):
        entry = messages[key]
        shape = entry_shape_problems(entry, locale)
        if shape:
            problems.extend(f'{locale}: {key}: {problem}' for problem in shape)
            continue
        if key not in source_messages:
            retired.append(key)
            continue
        stale = fingerprints.get(key) != source_fingerprint(source_messages[key])
        compatibility = entry_compatibility_problems(source_messages[key], entry, locale)
        if compatibility:
            if stale:
                outdated.append(key)
            else:
                problems.extend(f'{locale}: {key}: {problem}' for problem in compatibility)
            continue
        if stale:
            outdated.append(key)
    for key in source_messages:
        if key not in messages:
            missing.append(key)
    return {
        'problems': problems,
        'missing': missing,
        'outdated': outdated,
        'retired': retired,
    }


def resolve_community_entry(locale, key, source_entry, critical=False):
    definition = _registry.get(locale)
    if not definition or key not in definition['messages']:
        return None
    translation = definition['messages'][key]
    if entry_shape_problems(translation, locale):
        return None
    if entry_compatibility_problems(source_entry, translation, locale):
        return None
    expected = source_fingerprint(source_entry)
    if definition['sourceFingerprints'].get(key) != expected and critical:
        return None
    return translation


def render_message(entry, locale, params=None, category=None):
    if isinstance(entry, str):
        template = entry
    else:
        count = params.get('count') if params else None
        selected = category or (
            plural_category(locale, count) if count is not None else 'other'
        )
        if selected not in entry:
            selected = 'one' if 'other' not in entry and 'one' in entry else 'other'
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
        locale = data['locale']
        messages = data.get('messages', {})
        if not isinstance(messages, dict):
            raise ValueError(f'Missing messages for {locale}')
        for key, entry in messages.items():
            problems = entry_shape_problems(entry, locale)
            if problems:
                raise ValueError(f'{locale}: {key}: {problems[0]}')
        register_community_locale(
            locale,
            direction=data['direction'],
            messages=messages,
            source_fingerprints=data.get('sourceFingerprints', {}),
            display_name=data.get('displayName'),
        )


_load_builtin_locales()
