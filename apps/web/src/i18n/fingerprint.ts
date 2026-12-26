import type { MessageEntry } from "./types.ts";

const encoder = new TextEncoder();

export function canonicalSource(entry: MessageEntry): string {
  if (typeof entry === "string") return `s:${JSON.stringify(entry)}`;
  const sorted: Record<string, string> = {};
  for (const key of Object.keys(entry).sort()) {
    const value = entry[key as keyof typeof entry];
    if (value !== undefined) sorted[key] = value;
  }
  return `p:${JSON.stringify(sorted)}`;
}

export function sourceFingerprint(entry: MessageEntry): string {
  const canonical = canonicalSource(entry);
  let hash = 0xcbf29ce484222325n;
  for (const byte of encoder.encode(canonical)) {
    hash ^= BigInt(byte);
    hash = (hash * 0x100000001b3n) & 0xffffffffffffffffn;
  }
  return hash.toString(16).padStart(16, "0");
}
