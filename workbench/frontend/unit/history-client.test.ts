import assert from 'node:assert/strict'
import { afterEach, beforeEach, describe, it } from 'node:test'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { useHistoryClient } from '../src/history-client.ts'

const originalFetch = globalThis.fetch
const hadWindow = 'window' in globalThis

beforeEach(() => {
  if (!hadWindow) Object.assign(globalThis, { window: globalThis })
})

afterEach(() => {
  globalThis.fetch = originalFetch
  if (!hadWindow) Reflect.deleteProperty(globalThis, 'window')
})

function respond(body: string, status: number) {
  globalThis.fetch = async () => new Response(body, { status })
}

// Hooks only run inside a component, so render a probe to get the request function.
function historyRequest(timeoutMs: number | undefined, ownerScoped = false) {
  const captured: ReturnType<typeof useHistoryClient>[] = []
  const Probe = () => {
    captured.push(useHistoryClient(timeoutMs, ownerScoped))
    return null
  }
  renderToString(createElement(Probe))
  return captured[0]
}

const serverUnavailable =
  'Couldn’t reach saved history right now. Wait a moment and try again, or export a local copy — your current chat is still here.'

describe('useHistoryClient', () => {
  it('returns the parsed body of a successful response', async () => {
    respond('{"turns":[]}', 200)
    assert.deepEqual(await historyRequest(5000)(''), { turns: [] })
  })

  it('maps known error codes to their messages', async () => {
    respond('{"error":"conversation_not_found"}', 404)
    await assert.rejects(historyRequest(5000)('/abc'), {
      message:
        'This shared chat was deleted or expired. Your current chat is still here.',
    })
  })

  it('maps Entra sign-in and owner-scoped error codes cleanly', async () => {
    respond('{"error":"entra_signin_required"}', 403)
    await assert.rejects(historyRequest(5000, true)(''), {
      message:
        'Sign in with Microsoft Entra ID to use saved history. Your current chat is still here.',
    })
    respond('{"error":"conversation_not_found"}', 404)
    await assert.rejects(historyRequest(5000, true)('/abc'), {
      message:
        'This saved chat was deleted or expired. Your current chat is still here.',
    })
  })

  it('explains HTTP 403 security filter blocks cleanly without misleading offline wording', async () => {
    respond('<html>Blocked by WAF</html>', 403)
    await assert.rejects(historyRequest(5000, true)('/abc'), {
      message: /security filter or your sign-in/,
    })
  })

  it('uses the server-unavailable message for an unknown 5xx error code', async () => {
    respond('{"error":"something_new"}', 500)
    await assert.rejects(historyRequest(5000)('/abc'), {
      message: serverUnavailable,
    })
  })

  it('uses the server-unavailable message for a non-JSON 502 error body', async () => {
    respond('<html><body>502 Bad Gateway</body></html>', 502)
    await assert.rejects(historyRequest(5000)('/abc'), {
      message: serverUnavailable,
    })
  })

  it('uses the server-unavailable message for an empty 504 error body', async () => {
    respond('', 504)
    await assert.rejects(historyRequest(5000)('/abc'), {
      message: serverUnavailable,
    })
  })

  it('uses the server-unavailable message for unexpected JSON error shapes', async () => {
    for (const value of [null, [], 'unavailable', 503, true, { error: [] }]) {
      respond(JSON.stringify(value), 503)
      await assert.rejects(historyRequest(5000)('/abc'), {
        message: serverUnavailable,
      })
    }
  })

  it('rejects an unreadable successful response with a plain message', async () => {
    respond('<html>Welcome</html>', 200)
    await assert.rejects(historyRequest(5000)('/abc'), {
      message: 'The server returned an unreadable response.',
    })
    respond('', 200)
    await assert.rejects(historyRequest(5000)('/abc'), {
      message: 'The server returned an unreadable response.',
    })
  })

  it('refuses to send a request without workspace configuration', async () => {
    await assert.rejects(historyRequest(undefined)('/abc'), {
      message: 'Workspace configuration is unavailable.',
    })
  })
})
