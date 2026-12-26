import { builtInCommunityLocales } from './community/index.mjs';

const PLURAL_CATEGORIES = ['zero', 'one', 'two', 'few', 'many', 'other'];
const encoder = new TextEncoder();
const registry = new Map();

export function canonicalSource(entry) {
  if (typeof entry === 'string') return `s:${JSON.stringify(entry)}`;
  const sorted = {};
  for (const key of Object.keys(entry).sort()) sorted[key] = entry[key];
  return `p:${JSON.stringify(sorted)}`;
}

export function sourceFingerprint(entry) {
  const canonical = canonicalSource(entry);
  let hash = 0xcbf29ce484222325n;
  for (const byte of encoder.encode(canonical)) {
    hash ^= BigInt(byte);
    hash = (hash * 0x100000001b3n) & 0xffffffffffffffffn;
  }
  return hash.toString(16).padStart(16, '0');
}

function isPlainObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function isPluralEntry(value) {
  if (!isPlainObject(value)) return false;
  const keys = Object.keys(value);
  return keys.length > 0 && keys.every(key => PLURAL_CATEGORIES.includes(key) && typeof value[key] === 'string');
}

function pluralCategories(locale) {
  try {
    return [...new Intl.PluralRules(locale).resolvedOptions().pluralCategories].sort();
  } catch {
    return null;
  }
}

function templateInfo(template) {
  const placeholders = new Set([...template.matchAll(/\{([A-Za-z_]\w*)\}/g)].map(match => match[1]));
  const problems = [];
  if (/\{\{|\}\}/.test(template) || /\{[A-Za-z_]\w*\s*,/.test(template)) {
    problems.push('unsupported brace syntax');
  }
  const stripped = template.replace(/\{[A-Za-z_]\w*\}/g, '');
  if (/[{}]/.test(stripped)) problems.push('malformed placeholder braces');
  return { placeholders, problems };
}

function sameSet(a, b) {
  return a.size === b.size && [...a].every(item => b.has(item));
}

function showSet(set) {
  return [...set].sort().map(name => `{${name}}`).join(' ') || '(none)';
}

export function validateMessageEntry(sourceEntry, translation, locale) {
  const problems = [];
  const checkShape = entry => {
    if (typeof entry === 'string') {
      for (const problem of templateInfo(entry).problems) problems.push(problem);
      return entry;
    }
    if (!isPlainObject(entry)) {
      problems.push('entry must be a string or plural object');
      return null;
    }
    const forms = new Set();
    for (const [form, value] of Object.entries(entry)) {
      if (!PLURAL_CATEGORIES.includes(form)) {
        problems.push(`unknown plural form "${form}"`);
        continue;
      }
      if (typeof value !== 'string') {
        problems.push(`plural form "${form}" must be a string`);
        continue;
      }
      forms.add(form);
      for (const problem of templateInfo(value).problems) {
        problems.push(`plural form "${form}" ${problem}`);
      }
    }
    const categories = pluralCategories(locale);
    if (!categories) problems.push(`unsupported locale "${locale}"`);
    else {
      for (const category of categories) {
        if (!forms.has(category)) problems.push(`missing plural form "${category}"`);
      }
    }
    return entry;
  };
  if (typeof sourceEntry === 'string') {
    if (typeof translation !== 'string') {
      problems.push('must be a text message like en-US');
      return problems;
    }
    checkShape(translation);
    const source = templateInfo(sourceEntry).placeholders;
    const actual = templateInfo(translation).placeholders;
    if (!sameSet(source, actual)) {
      problems.push(`placeholders are ${showSet(actual)}, en-US has ${showSet(source)}`);
    }
    return problems;
  }
  if (!isPlainObject(sourceEntry)) return ['invalid en-US source'];
  checkShape(translation);
  const categories = pluralCategories(locale) ?? [];
  if (typeof translation === 'string') {
    if (!(categories.length === 1 && categories[0] === 'other')) {
      problems.push('must be a plural object like en-US');
      return problems;
    }
    const expected = templateInfo(sourceEntry.other ?? '').placeholders;
    const actual = templateInfo(translation).placeholders;
    if (!sameSet(expected, actual)) {
      problems.push(`placeholders are ${showSet(actual)}, en-US has ${showSet(expected)}`);
    }
    return problems;
  }
  if (!isPlainObject(translation)) return problems;
  for (const [form, value] of Object.entries(translation)) {
    if (typeof value !== 'string') continue;
    const expected = templateInfo(sourceEntry[form] ?? sourceEntry.other ?? '').placeholders;
    const actual = templateInfo(value).placeholders;
    if (sameSet(expected, actual)) continue;
    const withoutCount = new Set([...expected].filter(name => name !== 'count'));
    if (['zero', 'one', 'two'].includes(form) && sameSet(withoutCount, actual)) continue;
    problems.push(`${form}: placeholders are ${showSet(actual)}, en-US has ${showSet(expected)}`);
  }
  return problems;
}

export function validateCommunityCatalog({ locale, sourceCatalog, catalog }) {
  const problems = [];
  const visit = (source, target, path) => {
    if (typeof source === 'string' || isPluralEntry(source)) {
      if (!target) {
        problems.push(`${locale}: missing key ${path}`);
        return;
      }
      for (const problem of validateMessageEntry(source, target, locale)) {
        problems.push(`${locale}: ${path}: ${problem}`);
      }
      return;
    }
    if (!isPlainObject(source)) return;
    for (const [key, value] of Object.entries(source)) {
      visit(value, isPlainObject(target) ? target[key] : undefined, path ? `${path}.${key}` : key);
    }
  };
  visit(sourceCatalog, catalog, '');
  return problems;
}

export function registerCommunityLocale(definition) {
  if (!definition || typeof definition.locale !== 'string' || !definition.locale ||
      definition.locale === 'zh-CN' || definition.locale === 'en-US') {
    throw new Error('Community locale must use a non-official locale code');
  }
  if (definition.direction !== 'ltr' && definition.direction !== 'rtl') {
    throw new Error(`Invalid direction for ${definition.locale}`);
  }
  if (!isPlainObject(definition.messages)) {
    throw new Error(`Missing messages for ${definition.locale}`);
  }
  registry.set(definition.locale, {
    ...definition,
    sourceFingerprints: definition.sourceFingerprints ?? {},
  });
}

export function unregisterCommunityLocale(locale) {
  return registry.delete(locale);
}

export function getCommunityLocale(locale) {
  return registry.get(locale);
}

export function listCommunityLocales() {
  return [...registry.values()];
}

export function isSupportedLocale(value) {
  return value === 'en-US' || value === 'zh-CN' || registry.has(value);
}

export function directionForLocale(locale) {
  return registry.get(locale)?.direction ?? 'ltr';
}

function getPath(source, path) {
  let current = source;
  for (const part of path) {
    if (!isPlainObject(current) || !Object.hasOwn(current, part)) return undefined;
    current = current[part];
  }
  return current;
}

function setPath(target, path, value) {
  let current = target;
  for (let index = 0; index < path.length - 1; index += 1) {
    const part = path[index];
    if (!isPlainObject(current[part])) current[part] = {};
    current = current[part];
  }
  current[path[path.length - 1]] = value;
}

function communityTranslation(definition, prefix, path) {
  const fullPath = prefix ? [prefix, ...path] : path;
  const nested = getPath(definition.messages, fullPath);
  if (nested !== undefined) return nested;
  const flatKey = fullPath.join('.');
  return Object.hasOwn(definition.messages, flatKey) ? definition.messages[flatKey] : undefined;
}

function resolveNode(source, definition, criticalKeys, path, prefix) {
  if (typeof source === 'string' || isPluralEntry(source)) {
    const key = (prefix ? [prefix, ...path] : path).join('.');
    const translation = communityTranslation(definition, prefix, path);
    if (translation === undefined) return source;
    if (validateMessageEntry(source, translation, definition.locale).length) return source;
    const outdated = definition.sourceFingerprints[key] !== sourceFingerprint(source);
    if (outdated && criticalKeys.has(key)) return source;
    return translation;
  }
  if (!isPlainObject(source)) return source;
  const result = {};
  for (const [name, value] of Object.entries(source)) {
    setPath(result, [name], resolveNode(value, definition, criticalKeys, [...path, name], prefix));
  }
  return result;
}

export function localizedCatalog(sourceCatalogs, locale, criticalKeys = new Set(), prefix = '') {
  if (locale === 'zh-CN' || locale === 'en-US') {
    return sourceCatalogs[locale] ?? sourceCatalogs['en-US'];
  }
  const definition = registry.get(locale);
  if (!definition) return sourceCatalogs['en-US'];
  return resolveNode(sourceCatalogs['en-US'], definition, criticalKeys, [], prefix);
}

for (const definition of builtInCommunityLocales) {
  registerCommunityLocale(definition);
}
