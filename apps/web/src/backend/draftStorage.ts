export function markDraftStale(area: "localStorage" | "sessionStorage", key: string, generation?: string) {
  try {
    const storage = globalThis[area];
    const raw = storage.getItem(key);
    if (!raw) return;
    const record = JSON.parse(raw);
    if (record.stale || (generation && record.generation !== generation)) return;
    record.stale = true;
    storage.setItem(key, JSON.stringify(record));
  } catch {
  }
}
