/** Streaming UTF-8/SSE decoding. Transport EOF never implies that a write failed. */
export interface SseMessage {event: string; data: string; id: string | null}

export async function* readSse(body: ReadableStream<Uint8Array>, onActivity?: () => void): AsyncGenerator<SseMessage> {
  const reader = body.getReader();
  const decoder = new TextDecoder('utf-8', {fatal: true});
  let buffer = '', event = '', data: string[] = [], id: string | null = null, size = 0;
  function line(value: string): SseMessage | null {
    size += value.length;
    if (size > 8 * 1024 * 1024) throw new Error('变化通知过大，请重新读取工程。');
    if (value === '') {
      const message = data.length ? {event: event || 'message', data: data.join('\n'), id} : null;
      event = ''; data = []; id = null; size = 0;
      return message;
    }
    if (value.startsWith(':')) return null;
    const split = value.indexOf(':');
    const field = split < 0 ? value : value.slice(0, split);
    let content = split < 0 ? '' : value.slice(split + 1);
    if (content.startsWith(' ')) content = content.slice(1);
    if (field === 'event') event = content;
    if (field === 'data') data.push(content);
    if (field === 'id' && !content.includes('\0')) id = content;
    return null;
  }
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) {decoder.decode(); break;}
      onActivity?.();
      buffer += decoder.decode(value, {stream: true});
      if (buffer.length > 8 * 1024 * 1024) throw new Error('变化通知过大，请重新读取工程。');
      let end: number;
      while ((end = buffer.search(/[\r\n]/)) >= 0) {
        // A split CRLF belongs to one line terminator.
        if (buffer[end] === '\r' && end === buffer.length - 1) break;
        const length = buffer[end] === '\r' && buffer[end + 1] === '\n' ? 2 : 1;
        const message = line(buffer.slice(0, end));
        buffer = buffer.slice(end + length);
        if (message) yield message;
      }
    }
    // A partial frame at EOF is discarded; resume from the last complete cursor.
  } finally {
    try {await reader.cancel();} finally {reader.releaseLock();}
  }
}
