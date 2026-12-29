import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  firstRunSteps,
  latestFinished,
  type FirstRunInput,
} from '../src/benchmarks/first-run.ts'
import type { SavedRun } from '../src/evaluate.ts'

const fresh: FirstRunInput = {
  status: {
    value: { enabled: true, reason: '', foundryProject: 'contoso-agents' },
    error: '',
  },
  agents: {
    value: [{ name: 'support-agent', kind: 'prompt', latestVersion: '3' }],
    error: '',
  },
  draft: { agent: '', version: '' },
  pinRunnable: true,
  runs: { value: [], error: '' },
}

const saved = (overrides: Partial<SavedRun>): SavedRun => ({
  runId: 'run-1',
  agent: 'foundry:support-agent@3',
  label: 'support-agent@3',
  state: 'done',
  finishedAt: '2026-12-20T09:00:00Z',
  headline: '',
  ...overrides,
})

const states = (input: FirstRunInput) =>
  firstRunSteps(input).map(({ id, state }) => `${id}:${state}`)

describe('first-run checklist', () => {
  it('marks only what the Lab reported, and points at the first open step', () => {
    assert.deepEqual(states(fresh), [
      'running:done',
      'agents:done',
      'choose:next',
      'run:later',
    ])
    const steps = firstRunSteps(fresh)
    assert.equal(steps[1].detail, '1 agent found in contoso-agents.')
  })

  it('never claims a step while its answer is still loading', () => {
    const loading = firstRunSteps({
      ...fresh,
      status: { value: null, error: '' },
      agents: { value: null, error: '' },
      runs: { value: null, error: '' },
    })
    assert.deepEqual(
      loading.map(({ state }) => state),
      ['checking', 'checking', 'later', 'checking'],
    )
  })

  it('passes the Lab’s own reason through when running or discovery is blocked', () => {
    const blocked = firstRunSteps({
      ...fresh,
      status: {
        value: {
          enabled: false,
          reason: 'Paused by an admin.',
          foundryProject: '',
        },
        error: '',
      },
      agents: {
        value: null,
        error: 'Give the Lab’s managed identity the Foundry User role.',
      },
    })
    assert.equal(blocked[0].state, 'attention')
    assert.equal(blocked[0].detail, 'Paused by an admin.')
    assert.equal(blocked[1].state, 'attention')
    assert.match(blocked[1].detail, /Foundry User role/)
  })

  it('names the role to check when the project lists no agents', () => {
    const [, agents] = firstRunSteps({
      ...fresh,
      agents: { value: [], error: '' },
    })
    assert.equal(agents.state, 'attention')
    assert.match(agents.detail, /contoso-agents project/)
    assert.match(agents.detail, /Foundry User role/)
  })

  it('counts a pinned choice, and only a finished run as a first result', () => {
    const chosen = {
      ...fresh,
      draft: { agent: 'foundry:support-agent', version: '3' },
    }
    assert.deepEqual(states(chosen), [
      'running:done',
      'agents:done',
      'choose:done',
      'run:next',
    ])
    assert.equal(
      firstRunSteps(chosen)[2].detail,
      'Chosen: support-agent · version 3.',
    )
    // A choice without a version is not a pin.
    assert.equal(
      firstRunSteps({
        ...fresh,
        draft: { agent: 'foundry:support-agent', version: '' },
      })[2].state,
      'next',
    )
    for (const state of ['running', 'failed', 'interrupted'] as const) {
      const [, , choose, run] = firstRunSteps({
        ...fresh,
        runs: { value: [saved({ state, finishedAt: null })], error: '' },
      })
      assert.equal(choose.state, 'done')
      assert.equal(run.state, 'next')
    }
    const done = firstRunSteps({
      ...fresh,
      runs: { value: [saved({})], error: '' },
    })
    assert.equal(done[3].state, 'done')
    assert.equal(done[3].detail, '1 run has finished with results.')
  })

  it('never counts a pin Quick Check cannot run, or one it has not checked yet', () => {
    const pinned = {
      ...fresh,
      draft: { agent: 'foundry:support-agent', version: '2' },
    }
    const blocked = firstRunSteps({ ...pinned, pinRunnable: false })[2]
    assert.equal(blocked.state, 'next')
    assert.equal(
      blocked.detail,
      'Quick Check can’t run support-agent · version 2. Choose another version.',
    )
    // An earlier run doesn't make an unusable pin count.
    assert.equal(
      firstRunSteps({
        ...pinned,
        pinRunnable: false,
        runs: { value: [saved({ state: 'failed' })], error: '' },
      })[2].state,
      'next',
    )
    assert.equal(
      firstRunSteps({ ...pinned, pinRunnable: null })[2].state,
      'checking',
    )
    const unread = firstRunSteps({
      ...pinned,
      pinRunnable: 'Foundry versions did not load. Try again.',
    })[2]
    assert.equal(unread.state, 'attention')
    assert.equal(unread.detail, 'Foundry versions did not load. Try again.')
  })

  it('opens the latest finished run, not a newer unfinished one', () => {
    const latest = latestFinished([
      saved({ runId: 'old', finishedAt: '2026-12-01T00:00:00Z' }),
      saved({ runId: 'new', finishedAt: '2026-12-21T00:00:00Z' }),
      saved({
        runId: 'stopped',
        state: 'stopped',
        finishedAt: '2026-12-22T00:00:00Z',
      }),
    ])
    assert.equal(latest?.runId, 'new')
    assert.equal(latestFinished([]), undefined)
  })
})
