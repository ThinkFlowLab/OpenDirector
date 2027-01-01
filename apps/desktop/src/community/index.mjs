import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const localesDirectory = join(dirname(fileURLToPath(import.meta.url)), 'locales');

function loadBuiltInLocales() {
  if (!existsSync(localesDirectory)) return [];
  return readdirSync(localesDirectory)
    .filter((name) => name.endsWith('.json'))
    .sort()
    .map((name) => JSON.parse(readFileSync(join(localesDirectory, name), 'utf8')));
}

export const builtInCommunityLocales = loadBuiltInLocales();
