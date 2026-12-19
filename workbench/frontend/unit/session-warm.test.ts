import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { warmKey, warmTarget } from '../src/session-warm.ts'
import type { Agent, Config } from '../src/workspace-config.ts'

const THREAD = '3f1c2a52-6d3b-4e0e-9a54-8d1f0a7e6b11'

const agent = (id: string, kind?: 'hosted' | 'prompt') =>
  ({ id, agent_kind: kind }) as Agent

const config = (overrides: Partial<Config> = {}) =>
  ({
    mode: 'private',
    session_warm: true,
    agents: [agent('customer-support'), agent('document-intake', 'prompt')],
    ...overrides,
  }) as Config

describe('warmTarget', () => {
  it('warms a hosted agent on a fresh thread', () => {
    const target = warmTarget(config(), agent('customer-support'), THREAD, 0)
    assert.deepEqual(target, { agentId: 'customer-support', thread: THREAD })
    assert.equal(warmKey(target!), `customer-support:${THREAD}`)
  })

  it('does nothing when the Lab turns it off or is in preview', () => {
    const chosen = agent('customer-support')
    assert.equal(
      warmTarget(config({ session_warm: false }), chosen, THREAD, 0),
      undefined,
    )
    assert.equal(
      warmTarget(config({ session_warm: undefined }), chosen, THREAD, 0),
      undefined,
    )
    assert.equal(
      warmTarget(config({ mode: 'preview' }), chosen, THREAD, 0),
      undefined,
    )
    assert.equal(warmTarget(undefined, chosen, THREAD, 0), undefined)
  })

  it('skips prompt agents and agents the Lab did not list', () => {
    assert.equal(
      warmTarget(config(), agent('document-intake', 'prompt'), THREAD, 0),
      undefined,
    )
    assert.equal(
      warmTarget(config(), agent('created-agent'), THREAD, 0),
      undefined,
    )
    assert.equal(warmTarget(config(), undefined, THREAD, 0), undefined)
  })

  it('skips a thread that has no id or already has turns', () => {
    const chosen = agent('customer-support')
    assert.equal(warmTarget(config(), chosen, undefined, 0), undefined)
    assert.equal(warmTarget(config(), chosen, THREAD, 2), undefined)
  })
})
