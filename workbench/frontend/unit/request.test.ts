import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'
import {
  FIREWALL_BLOCKED_MESSAGE,
  errorBody,
  isFirewallBlock,
  readJson,
  requestJson,
} from '../src/request.ts'
import { failureFromResponse } from '../src/chat-failure.ts'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

function respond(body: string, status = 200) {
  globalThis.fetch = async () => new Response(body, { status })
}

describe('requestJson', () => {
  it('returns the response with its parsed body', async () => {
    let received: RequestInit | undefined
    globalThis.fetch = async (_url, options) => {
      received = options
      return new Response('{"ok":true}')
    }
    const signal = new AbortController().signal
    const { response, data } = await requestJson(
      '/api/config',
      { method: 'POST' },
      signal,
    )
    assert.equal(response.status, 200)
    assert.deepEqual(data, { ok: true })
    assert.equal(received?.method, 'POST')
    assert.equal(received?.signal, signal)
  })

  describe('error bodies', () => {
    it('keeps only string error codes and references', () => {
      assert.deepEqual(
        errorBody({ error: 'busy', request_id: 'sample-1', ignored: true }),
        { error: 'busy', request_id: 'sample-1' },
      )
      for (const value of [null, [], '', 503, true, undefined])
        assert.deepEqual(errorBody(value), {})
      assert.deepEqual(errorBody({ error: [], request_id: 1 }), {
        error: undefined,
        request_id: undefined,
      })
    })

    it('keeps HTTP errors distinct from connection failures', () => {
      for (const value of [null, [], 'error', 503, true]) {
        const failure = failureFromResponse(
          new Response('', {
            status: 503,
            headers: { 'X-Correlation-ID': 'sample-reference' },
          }),
          value,
        )
        assert.match(failure.message, /temporarily unavailable/)
        assert.equal(failure.reference, 'sample-reference')
        assert.match(failure.details, /HTTP 503/)
      }
    })

    it('turns HTTP 403 WAF or sign-in blocks into plain-English guidance', () => {
      const failure = failureFromResponse(
        new Response('<html>Blocked</html>', {
          status: 403,
          headers: { 'X-Correlation-ID': '20261209T012701Z-waf-ref' },
        }),
        {},
      )
      assert.match(failure.message, /security filter or your sign-in session/)
      assert.doesNotMatch(failure.message, /Request failed \(HTTP 403\)/)
      assert.equal(failure.reference, '20261209T012701Z-waf-ref')
      assert.match(failure.details, /HTTP 403/)
    })

    it('surfaces Foundry content safety blocks clearly without retry delay', () => {
      const failure = failureFromResponse(
        new Response('', {
          status: 400,
          headers: { 'X-Correlation-ID': 'safety-ref' },
        }),
        { error: 'content_filtered', request_id: 'safety-ref' },
      )
      assert.match(failure.message, /content safety filter/i)
      assert.equal(failure.reference, 'safety-ref')
      assert.equal(failure.retryAfter, undefined)
      assert.match(failure.details, /HTTP 400/)
    })

    it('explains daily limits and a paused Lab without a retry countdown', () => {
      const cases = [
        {
          error: 'daily_limit_caller',
          status: 429,
          text: /used your turns for today/,
        },
        {
          error: 'daily_limit_lab',
          status: 429,
          text: /Lab has used all of its turns/,
        },
        { error: 'lab_paused', status: 503, text: /paused by its owner/ },
      ]
      for (const { error, status, text } of cases) {
        const failure = failureFromResponse(
          new Response('', {
            status,
            headers: { 'Retry-After': '3600', 'X-Correlation-ID': 'limit-ref' },
          }),
          { error, request_id: 'limit-ref' },
        )
        assert.match(failure.message, text)
        assert.doesNotMatch(failure.message, /countdown|busy/i)
        assert.equal(failure.code, error)
        assert.equal(failure.retryAfter, undefined)
        assert.equal(failure.reference, 'limit-ref')
        assert.match(failure.details, new RegExp(`HTTP ${status}`))
      }
      assert.match(
        failureFromResponse(new Response('', { status: 429 }), {
          error: 'daily_limit_caller',
        }).message,
        /midnight UTC/,
      )
    })
  })

  it('returns an empty body for unreadable error responses', async () => {
    respond('<html>Bad gateway</html>', 502)
    const { response, data } = await requestJson(
      '/api/config',
      {},
      new AbortController().signal,
    )
    assert.equal(response.status, 502)
    assert.deepEqual(data, {})
  })

  it('marks an HTML 403 as a web firewall block, and only that', async () => {
    respond('<html><body>The request is blocked.</body></html>', 403)
    const { data } = await requestJson(
      '/api/benchmark-suites',
      { method: 'POST' },
      new AbortController().signal,
    )
    assert.equal(isFirewallBlock(data), true)
    assert.deepEqual(data, {})
    assert.deepEqual(errorBody(data), { error: 'firewall_blocked' })
    const failure = failureFromResponse(new Response('', { status: 403 }), data)
    assert.equal(failure.message, FIREWALL_BLOCKED_MESSAGE)
    for (const [body, status] of [
      ['<html>Bad gateway</html>', 502],
      ['{"error":"forbidden"}', 403],
      ['', 403],
    ] as const) {
      const read = await readJson(new Response(body, { status }))
      assert.equal(isFirewallBlock(read), false, `${status} ${body}`)
    }
  })

  it('returns an empty body for opaqueredirect responses without rejecting', async () => {
    const opaqueRedirect = {
      type: 'opaqueredirect',
      status: 0,
      ok: false,
      text: async () => '',
    } as unknown as Response
    globalThis.fetch = async () => opaqueRedirect
    const { response, data } = await requestJson(
      '/api/health/dependencies',
      { redirect: 'manual' },
      new AbortController().signal,
    )
    assert.equal(response.type, 'opaqueredirect')
    assert.deepEqual(data, {})
  })

  it('says sign-in expired when the API redirects to sign-in', async () => {
    let received: RequestInit | undefined
    globalThis.fetch = async (_url, options) => {
      received = options
      return { type: 'opaqueredirect', status: 0, ok: false } as Response
    }
    await assert.rejects(
      requestJson('/api/comparisons/runs', {}, new AbortController().signal),
      { message: 'Your sign-in expired. Refresh the page to sign in again.' },
    )
    assert.equal(received?.redirect, 'manual')
  })

  it('recognizes an empty 401 but lets the health monitor handle it directly', async () => {
    respond('', 401)
    const signal = new AbortController().signal
    await assert.rejects(requestJson('/api/evaluate/status', {}, signal), {
      message: 'Your sign-in expired. Refresh the page to sign in again.',
    })
    const { response } = await requestJson(
      '/api/health/dependencies',
      { redirect: 'manual' },
      signal,
    )
    assert.equal(response.status, 401)
  })

  it('rejects unreadable successful responses', async () => {
    respond('')
    await assert.rejects(
      requestJson('/api/config', {}, new AbortController().signal),
      { message: 'The server returned an unreadable response.' },
    )
  })

  it('does not send a request after cancellation', async () => {
    let called = false
    globalThis.fetch = async () => {
      called = true
      return new Response('{}')
    }
    const abort = new AbortController()
    abort.abort()
    await assert.rejects(requestJson('/api/config', {}, abort.signal), {
      name: 'AbortError',
    })
    assert.equal(called, false)
  })

  it('stops waiting when cancelled, even if fetch ignores the signal', async () => {
    globalThis.fetch = () => new Promise<Response>(() => {})
    const abort = new AbortController()
    const pending = requestJson('/api/config', {}, abort.signal)
    abort.abort()
    await assert.rejects(pending, { name: 'AbortError' })
  })

  it('propagates cancellation to the underlying fetch', async () => {
    let aborted = false
    const unrelated = new AbortController()
    globalThis.fetch = (_url, options) =>
      new Promise<Response>((_resolve, reject) => {
        options?.signal?.addEventListener(
          'abort',
          () => {
            aborted = true
            reject(new DOMException('Aborted', 'AbortError'))
          },
          { once: true },
        )
      })
    const abort = new AbortController()
    const pending = requestJson(
      '/api/config',
      { signal: unrelated.signal },
      abort.signal,
    )
    abort.abort()
    await assert.rejects(pending, { name: 'AbortError' })
    assert.equal(aborted, true)
    assert.equal(unrelated.signal.aborted, false)
  })

  it('stops waiting while the response body is still streaming', async () => {
    let reading = () => {}
    const started = new Promise<void>((resolve) => {
      reading = resolve
    })
    globalThis.fetch = async () => {
      const response = new Response('{}')
      response.text = () => {
        reading()
        return new Promise<string>(() => {})
      }
      return response
    }
    const abort = new AbortController()
    const pending = requestJson('/api/config', {}, abort.signal)
    await started
    abort.abort()
    await assert.rejects(pending, { name: 'AbortError' })
  })
})
