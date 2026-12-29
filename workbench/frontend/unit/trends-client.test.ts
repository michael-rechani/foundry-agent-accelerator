import assert from 'node:assert/strict'
import { afterEach, describe, it } from 'node:test'
import {
  loadTrends,
  trendsUrl,
} from '../src/evaluate-report/trends/trends-client.ts'
import { fixtureTrends } from '../tests/helpers/trends-api.ts'

const realFetch = globalThis.fetch
afterEach(() => {
  globalThis.fetch = realFetch
})

const reply = (status: number, body: unknown) =>
  new Response(typeof body === 'string' ? body : JSON.stringify(body), {
    status,
  })

describe('loadTrends', () => {
  it('asks for the whole window with the Workbench header', async () => {
    let seen: { url: string; header: string | null } | null = null
    globalThis.fetch = (async (url: string, init: RequestInit) => {
      seen = {
        url,
        header: new Headers(init.headers).get('X-Workbench-Request'),
      }
      return reply(200, fixtureTrends())
    }) as typeof fetch
    const result = await loadTrends(new AbortController().signal)
    assert.equal(result.kind, 'ok')
    assert.deepEqual(seen, { url: trendsUrl(), header: '1' })
    assert.match(
      trendsUrl(),
      /^\/api\/evaluate\/trends\?days=\d+&include_partial=true$/,
    )
    assert.equal(
      trendsUrl(30, 'a b'),
      '/api/evaluate/trends?agent=a%20b&days=30&include_partial=true',
    )
  })

  it('treats 404 as not available yet', async () => {
    globalThis.fetch = (async () => reply(404, 'Not found')) as typeof fetch
    const result = await loadTrends(new AbortController().signal)
    assert.deepEqual(result, { kind: 'unavailable' })
  })

  it('treats a network failure as not available yet', async () => {
    globalThis.fetch = (async () => {
      throw new TypeError('Failed to fetch')
    }) as typeof fetch
    const result = await loadTrends(new AbortController().signal)
    assert.deepEqual(result, { kind: 'unavailable' })
  })

  it('throws a plain sentence for other failures', async () => {
    globalThis.fetch = (async () => reply(500, { error: 'x' })) as typeof fetch
    await assert.rejects(
      loadTrends(new AbortController().signal),
      /could not be loaded/,
    )
  })

  it('throws when the body is not a trends response', async () => {
    globalThis.fetch = (async () => reply(200, { hello: 1 })) as typeof fetch
    await assert.rejects(
      loadTrends(new AbortController().signal),
      /cannot read/,
    )
  })

  it('passes a cancellation through', async () => {
    const controller = new AbortController()
    controller.abort()
    globalThis.fetch = (async () => reply(200, fixtureTrends())) as typeof fetch
    await assert.rejects(loadTrends(controller.signal), { name: 'AbortError' })
  })
})
