import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { failureFromStreamError } from '../src/chat-failure.ts'
import { readEventStream, type SseEvent } from '../src/sse.ts'

function streamFromChunks(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  let index = 0
  return new ReadableStream<Uint8Array>({
    pull(controller) {
      if (index < chunks.length) {
        controller.enqueue(chunks[index++])
      } else {
        controller.close()
      }
    },
  })
}

describe('readEventStream', () => {
  it('parses events split across arbitrary byte, UTF-8, and CRLF boundaries', async () => {
    const encoder = new TextEncoder()
    const payload = [
      ': keepalive\r\n\r\n',
      'event: start\r\ndata: {"request_id":"req-1"}\r\n\r\n',
      'event: delta\r\ndata: {"text":"Hello 👋"}\r\n\r\n',
      'data: line 1\ndata: line 2\n\n',
      'event: done\ndata: {"ok":true}',
    ].join('')
    const bytes = encoder.encode(payload)
    // Slice every 3 bytes to split UTF-8 sequences, field names, and CRLF pairs.
    const chunks: Uint8Array[] = []
    for (let offset = 0; offset < bytes.length; offset += 3) {
      chunks.push(bytes.subarray(offset, offset + 3))
    }

    const events: SseEvent[] = []
    await readEventStream(streamFromChunks(chunks), (event) =>
      events.push(event),
    )

    assert.deepEqual(events, [
      { event: 'start', data: '{"request_id":"req-1"}' },
      { event: 'delta', data: '{"text":"Hello 👋"}' },
      { event: 'message', data: 'line 1\nline 2' },
      { event: 'done', data: '{"ok":true}' },
    ])
  })

  it('cancels the underlying reader promptly when aborted', async () => {
    let cancelled = false
    const stalled = new ReadableStream<Uint8Array>({
      start() {},
      cancel() {
        cancelled = true
      },
    })
    const controller = new AbortController()
    const reading = readEventStream(stalled, () => {}, controller.signal)
    controller.abort()
    await assert.rejects(reading, (err: unknown) => {
      return err instanceof DOMException && err.name === 'AbortError'
    })
    assert.equal(cancelled, true)
  })
})

describe('failureFromStreamError', () => {
  it('maps error codes, request references, and clamped retry-after values', () => {
    const busy = failureFromStreamError({
      error: 'busy',
      request_id: 'req-429',
      status: 429,
      retry_after: 999,
    })
    assert.equal(busy.reference, 'req-429')
    assert.equal(busy.retryAfter, 120)
    assert.match(busy.message, /countdown/i)
    assert.match(busy.details, /HTTP 429/)

    const filtered = failureFromStreamError({
      error: 'content_filtered',
      request_id: 'req-400',
      status: 400,
    })
    assert.equal(filtered.reference, 'req-400')
    assert.equal(filtered.retryAfter, undefined)
    assert.match(filtered.message, /content safety/i)

    const tooLarge = failureFromStreamError({
      error: 'response_too_large',
      status: 502,
    })
    assert.match(tooLarge.message, /too long to display/i)
  })
})
