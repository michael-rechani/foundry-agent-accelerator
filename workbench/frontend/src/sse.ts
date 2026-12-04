// Incremental W3C Server-Sent Events parser for fetch() streaming responses.
// Uses erasable TypeScript only so `node --test` can import it directly.

export type SseEvent = {
  event: string
  data: string
}

function stripLeadingSpace(value: string) {
  return value.startsWith(' ') ? value.slice(1) : value
}

export async function readEventStream(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: SseEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  signal?.throwIfAborted()
  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let eventName = ''
  let dataLines: string[] = []

  const cancel = () => {
    void reader.cancel().catch(() => {})
  }
  signal?.addEventListener('abort', cancel, { once: true })

  function flushEvent() {
    if (dataLines.length === 0) {
      eventName = ''
      return
    }
    const event = eventName || 'message'
    const data = dataLines.join('\n')
    eventName = ''
    dataLines = []
    onEvent({ event, data })
  }

  function processLine(line: string) {
    if (line === '') {
      flushEvent()
      return
    }
    if (line.startsWith(':')) return
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    const value = colon === -1 ? '' : stripLeadingSpace(line.slice(colon + 1))
    if (field === 'event') eventName = value
    else if (field === 'data') dataLines.push(value)
  }

  function drainBuffer(final: boolean) {
    // Keep a trailing CR until the next chunk so a split CRLF stays one newline.
    let carry = ''
    if (!final && buffer.endsWith('\r')) {
      carry = '\r'
      buffer = buffer.slice(0, -1)
    }
    const normalized = buffer.replace(/\r\n/g, '\n').replace(/\r/g, '\n')
    const lines = normalized.split('\n')
    if (!final) {
      buffer = (lines.pop() ?? '') + carry
    } else {
      buffer = ''
    }
    for (const line of lines) processLine(line)
    if (final) flushEvent()
  }

  try {
    while (true) {
      signal?.throwIfAborted()
      const { value, done } = await reader.read()
      signal?.throwIfAborted()
      if (done) break
      if (value && value.byteLength > 0) {
        buffer += decoder.decode(value, { stream: true })
        drainBuffer(false)
      }
    }
    buffer += decoder.decode()
    drainBuffer(true)
  } finally {
    signal?.removeEventListener('abort', cancel)
    reader.releaseLock()
  }
}
