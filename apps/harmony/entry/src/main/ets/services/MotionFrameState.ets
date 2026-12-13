// ArkWeb's native string result can contain a JSON-quoted JavaScript string.
export function motionFrameStateJson(raw: string): string {
  if (!raw || raw.length > 65536) { throw new Error('绘制状态格式不符。'); }
  const serialized = raw.startsWith('"') ? JSON.parse(raw) as string : raw;
  if (typeof serialized !== 'string' || !serialized.trim().startsWith('{')) {
    throw new Error('绘制状态格式不符。');
  }
  return serialized;
}
