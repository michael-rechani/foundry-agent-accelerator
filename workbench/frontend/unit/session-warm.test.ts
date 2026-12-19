import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  MAX_WARMS_PER_WINDOW,
  WARM_WINDOW_MS,
  claimWarmSlot,
  warmKey,
  warmTarget,
} from '../src/session-warm.ts'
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

  it('warms Auto-route only when the Lab reports it as enabled', () => {
    const auto = agent('auto')
    const enabled = config({
      auto_route: {
        enabled: true,
        id: 'auto',
        label: 'Auto-route',
        targets: [],
      },
    })
    assert.deepEqual(warmTarget(enabled, auto, THREAD, 0), {
      agentId: 'auto',
      thread: THREAD,
    })
    assert.equal(warmTarget(enabled, auto, THREAD, 1), undefined)
    assert.equal(warmTarget(config(), auto, THREAD, 0), undefined)
    const disabled = config({
      auto_route: {
        enabled: false,
        id: 'auto',
        label: 'Auto-route',
        targets: [],
      },
    })
    assert.equal(warmTarget(disabled, auto, THREAD, 0), undefined)
    assert.equal(
      warmTarget({ ...enabled, session_warm: false }, auto, THREAD, 0),
      undefined,
    )
    assert.equal(
      warmTarget({ ...enabled, mode: 'preview' }, auto, THREAD, 0),
      undefined,
    )
  })
})

describe('claimWarmSlot', () => {
  const minute = 60 * 1000

  it('allows up to the cap inside one window, then refuses', () => {
    const starts: number[] = []
    const results = Array.from({ length: 8 }, (_, index) =>
      claimWarmSlot(starts, index * minute, 3, 25 * minute),
    )
    assert.deepEqual(results, [
      true,
      true,
      true,
      false,
      false,
      false,
      false,
      false,
    ])
    assert.equal(starts.length, 3)
  })

  it('frees a slot once the oldest warm-up leaves the window', () => {
    const starts: number[] = []
    for (const at of [0, 5 * minute, 10 * minute]) {
      assert.equal(claimWarmSlot(starts, at, 3, 25 * minute), true)
    }
    assert.equal(claimWarmSlot(starts, 24 * minute, 3, 25 * minute), false)
    assert.equal(claimWarmSlot(starts, 25 * minute, 3, 25 * minute), true)
    assert.equal(claimWarmSlot(starts, 26 * minute, 3, 25 * minute), false)
  })

  it('defaults to a small cap per 25-minute window', () => {
    assert.equal(WARM_WINDOW_MS, 25 * minute)
    const starts: number[] = []
    const granted = Array.from({ length: MAX_WARMS_PER_WINDOW + 4 }, () =>
      claimWarmSlot(starts, 0),
    ).filter(Boolean)
    assert.equal(granted.length, MAX_WARMS_PER_WINDOW)
    assert.ok(MAX_WARMS_PER_WINDOW <= 8)
  })
})
