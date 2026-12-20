import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import type { Result } from '../src/conversation-types.ts'
import {
  buildTrace,
  formatTraceDuration,
  traceTicks,
  type Trace,
} from '../src/chat/trace/trace-model.ts'

const usage = (input: number, output: number) => ({
  input_tokens: input,
  output_tokens: output,
  total_tokens: input + output,
  cached_tokens: 0,
  reasoning_tokens: 0,
})

const result = (overrides: Partial<Result> = {}): Result => ({
  request_id: 'request',
  agent: 'finance-control-1a2b',
  text: 'Answer',
  receipts: [],
  elapsed_ms: 4000,
  ...overrides,
})

const ids = (trace: Trace) => trace.steps.map((step) => step.id)
const step = (trace: Trace, id: string) => {
  const found = trace.steps.find((item) => item.id === id)
  assert.ok(found, `missing step ${id}`)
  return found
}

describe('trace model', () => {
  it('traces a direct answer with no timings as one untimed-start agent run', () => {
    const trace = buildTrace({ result: result() })
    assert.deepEqual(ids(trace), ['turn', 'agent', 'answer'])
    assert.equal(step(trace, 'agent').depth, 1)
    assert.equal(step(trace, 'agent').durationMs, 4000)
    assert.equal(step(trace, 'agent').durationBasis, 'derived')
    assert.equal(step(trace, 'answer').startMs, 4000)
    assert.equal(trace.totalMs, 4000)
    assert.equal(trace.slowestId, 'agent')
  })

  it('orders routing, specialists, their tools and the answer with offsets', () => {
    const trace = buildTrace({
      result: result({
        elapsed_ms: 9000,
        routing: {
          mode: 'auto',
          action: 'multi',
          target_agent_id: 'a',
          target_label: 'Support and Billing',
          fallback: false,
          triage_ms: 400,
        },
        timings: {
          total_ms: 9000,
          triage_ms: 400,
          specialist_ms: 8200,
          specialists: [
            {
              id: 'support',
              label: 'Support',
              elapsed_ms: 3000,
              status: 'completed',
            },
            {
              id: 'billing',
              label: 'Billing',
              elapsed_ms: 8200,
              status: 'completed',
            },
          ],
        },
        receipts: [
          {
            tool: 'lookup_invoice',
            call_id: 'c1',
            verified: true,
            agent: 'billing-agent',
            output: null,
          },
          {
            tool: 'lookup_ticket',
            call_id: 'c2',
            verified: true,
            agent: 'support-agent',
            output: null,
          },
          {
            tool: 'lookup_other',
            call_id: 'c3',
            verified: true,
            agent: 'other-agent',
            output: null,
          },
        ],
      }),
    })
    assert.deepEqual(ids(trace), [
      'turn',
      'routing',
      'specialist-0',
      'tool-1',
      'specialist-1',
      'tool-0',
      'tool-2',
      'answer',
    ])
    assert.equal(step(trace, 'tool-1').parentId, 'specialist-0')
    assert.equal(step(trace, 'tool-0').parentId, 'specialist-1')
    assert.equal(step(trace, 'tool-2').parentId, 'turn')
    const billing = step(trace, 'specialist-1')
    assert.equal(billing.startMs, 400)
    assert.equal(billing.startBasis, 'derived')
    assert.equal(billing.durationBasis, 'measured')
    assert.equal(trace.totalMs, 9000)
    assert.equal(trace.slowestId, 'specialist-1')
    assert.equal(billing.status, 'slow')
    assert.equal(step(trace, 'specialist-0').status, 'ok')
    assert.equal(step(trace, 'tool-0').startMs, null)
    assert.equal(step(trace, 'tool-0').durationBasis, 'none')
  })

  it('extends the axis when a branch runs past the reported total', () => {
    const trace = buildTrace({
      result: result({
        elapsed_ms: 2000,
        timings: {
          total_ms: 2000,
          triage_ms: 500,
          specialists: [
            { id: 'a', label: 'A', elapsed_ms: 2500, status: 'completed' },
          ],
        },
      }),
    })
    assert.equal(trace.totalMs, 3000)
  })

  it('does not invent a routing step or bars when data is missing', () => {
    const trace = buildTrace({
      result: result({
        elapsed_ms: 800,
        receipts: [
          {
            tool: 'lookup_vendor',
            call_id: null,
            verified: true,
            agent: null,
            output: null,
          },
        ],
      }),
    })
    assert.ok(!ids(trace).includes('routing'))
    assert.equal(trace.modelCalls, null)
    assert.equal(trace.tokens, null)
    assert.equal(trace.costUsd, null)
    const tool = step(trace, 'tool-0')
    assert.equal(tool.parentId, 'agent')
    assert.equal(tool.startMs, null)
    assert.equal(tool.durationMs, null)
  })

  it('skips the agent step when routing only asked a clarifying question', () => {
    const trace = buildTrace({
      result: result({
        routing: {
          mode: 'auto',
          action: 'clarify',
          target_agent_id: 'a',
          target_label: 'Support',
          fallback: false,
          triage_ms: 300,
        },
      }),
    })
    assert.deepEqual(ids(trace), ['turn', 'routing', 'answer'])
  })

  it('marks failed and incomplete specialists as errors', () => {
    const trace = buildTrace({
      result: result({
        timings: {
          total_ms: 4000,
          specialists: [
            { id: 'a', label: 'A', elapsed_ms: 1000, status: 'failed' },
            { id: 'b', label: 'B', elapsed_ms: 1000, status: 'incomplete' },
          ],
        },
      }),
    })
    assert.equal(step(trace, 'specialist-0').status, 'error')
    assert.equal(step(trace, 'specialist-1').statusLabel, 'Incomplete')
  })

  it('marks unverified receipts and saved receipts without calling them errors', () => {
    const receipts = [
      {
        tool: 'lookup_a',
        call_id: 'c',
        verified: false,
        agent: null,
        output: null,
      },
    ]
    const live = buildTrace({ result: result({ receipts }) })
    assert.equal(step(live, 'tool-0').status, 'unverified')
    const saved = buildTrace({ result: result({ receipts }), stored: true })
    assert.equal(step(saved, 'tool-0').status, 'ok')
    assert.equal(step(saved, 'tool-0').statusLabel, 'Saved earlier')
    assert.equal(step(saved, 'tool-0').receipt?.state, 'stored')
  })

  it('marks a blocked turn on the run and in place of the answer', () => {
    const trace = buildTrace({ result: result() }, { outcome: 'blocked' })
    for (const id of ['turn', 'agent', 'answer']) {
      assert.equal(step(trace, id).status, 'blocked')
    }
    assert.equal(step(trace, 'answer').name, 'No answer returned')
    assert.equal(step(trace, 'answer').statusLabel, 'Blocked by content filter')
    const failed = buildTrace({ result: result() }, { outcome: 'error' })
    assert.equal(step(failed, 'answer').status, 'error')
  })

  it('lists reported model calls with tokens and list-price cost', () => {
    const trace = buildTrace({
      result: result({
        usage: usage(3000, 1000),
        model_observation: {
          deployment: 'chat-main',
          calls: [
            {
              reported_model: 'gpt-5-mini',
              model_status: 'reported',
              usage: usage(1000, 200),
            },
            {
              reported_model: null,
              model_status: 'not_reported',
              usage: usage(2000, 800),
            },
          ],
        },
      }),
    })
    assert.equal(trace.modelCalls, 2)
    assert.equal(trace.tokens, 4000)
    const first = step(trace, 'model-0')
    assert.equal(first.parentId, 'agent')
    assert.equal(first.model, 'gpt-5-mini')
    // 1000 in at 0.25 and 200 out at 2.0 per million.
    assert.ok(Math.abs((first.costUsd ?? 0) - 0.00065) < 1e-9)
    const second = step(trace, 'model-1')
    assert.equal(second.model, 'chat-main')
    assert.equal(second.costUsd, null)
    assert.equal(trace.costUsd, first.costUsd)
    assert.equal(trace.costPartial, true)
  })

  it('sums tokens from calls when the turn reported none, and nulls on a gap', () => {
    const call = (total: number | null) => ({
      reported_model: 'gpt-5-mini',
      model_status: 'reported' as const,
      usage: total === null ? null : usage(total, 0),
    })
    const summed = buildTrace({
      result: result({
        model_observation: { deployment: 'd', calls: [call(10), call(20)] },
      }),
    })
    assert.equal(summed.tokens, 30)
    const gap = buildTrace({
      result: result({
        model_observation: { deployment: 'd', calls: [call(10), call(null)] },
      }),
    })
    assert.equal(gap.tokens, null)
  })

  it('formats durations and axis ticks', () => {
    assert.equal(formatTraceDuration(240), '240 ms')
    assert.equal(formatTraceDuration(1500), '1.50 s')
    assert.equal(formatTraceDuration(12400), '12.4 s')
    assert.deepEqual(
      traceTicks(4000).map((tick) => tick.ms),
      [0, 1000, 2000, 3000, 4000],
    )
    assert.equal(traceTicks(0).length, 1)
  })
})
