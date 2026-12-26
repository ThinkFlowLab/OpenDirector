#!/usr/bin/env node
import { refreshCommunityFingerprints } from "./lib/i18n-community.mjs";

const [locale, ...keys] = process.argv.slice(2);
if (!locale || locale.startsWith("-")) {
  console.error("Usage: node scripts/refresh-i18n-fingerprints.mjs <locale> [key ...]");
  process.exit(2);
}
try {
  const changed = await refreshCommunityFingerprints(process.cwd(), locale, keys);
  console.log(
    `refreshed ${changed.length} fingerprint(s) for ${locale}${changed.length ? `: ${changed.join(", ")}` : ""}`,
  );
} catch (error) {
  console.error(`- ${error.message}`);
  process.exit(1);
}
