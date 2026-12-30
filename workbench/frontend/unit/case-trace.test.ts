import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  allPassedTotal,
  runBreakdown,
} from '../src/evaluate-report/case-summary.ts'
import {
  buildAttemptTrace,
  buildCaseTrace,
  caseTraceContext,
} from '../src/evaluate-report/case-trace.ts'
import type { CaseOutcome } from '../src/evaluate-report/report-model.ts'
import type { ExperimentConfig, ExperimentResult } from '../src/experiments.ts'

const BLOCKED =
  'Blocked by the platform content filter before the agent answered.'

const config = { id: 'a', model: 'gpt-test' } as ExperimentConfig

const result = (overrides: Partial<ExperimentResult> = {}): ExperimentResult =>
  ({
    config_id: 'a',
    repeats: 1,
    case_count: 5,
    latency_s: { p50: 2, p95: 6, first_reply_p50: null },
    tokens: { input_mean: 100.4, output_mean: 50.2 },
    cost_per_100_conversations_usd: 10,
    failed_cases: [
      { case_id: 'c1', category: 'k', repeat: 1, reason: 'Missed a fact.' },
      { case_id: 'c2', category: 'k', repeat: 1, reason: BLOCKED },
    ],
    ...overrides,
  }) as ExperimentResult

const outcome = (overrides: Partial<CaseOutcome> = {}): CaseOutcome => ({
  caseId: 'c1',
  category: 'k',
  status: 'failed',
  failedCount: 1,
  blockedCount: 0,
  reasons: ['Missed a fact.'],
  ...overrides,
})

describe('case trace', () => {
  const measurement = {
    case_id: 'c1',
    category: 'k',
    repeat: 1,
    latency_s: 0.325,
    input_tokens: 22,
    output_tokens: 3,
    cost_usd: 0.002,
  }

  it('uses the failed repeat, never a passing repeat, blocked attempt or another category', () => {
    const report = result({
      repeats: 3,
      failed_cases: [
        { case_id: 'c1', category: 'k', repeat: 2, reason: BLOCKED },
        { case_id: 'c1', category: 'k', repeat: 3, reason: 'Missed a fact.' },
      ],
      case_measurements: [
        { ...measurement, latency_s: 1 },
        { ...measurement, repeat: 2, latency_s: null },
        { ...measurement, repeat: 3, category: 'other', latency_s: 6 },
        { ...measurement, repeat: 3 },
      ],
    })
    const trace = buildCaseTrace(
      outcome({ status: 'both', blockedCount: 1 }),
      caseTraceContext(config, report, 'Facts'),
    )
    assert.equal(trace.scope, 'case')
    assert.equal(trace.totalMs, 325)
    assert.equal(trace.steps[2].durationBasis, 'measured')
    assert.equal(trace.steps[0].usage?.input_tokens, 22)
    assert.equal(trace.steps[0].usage?.output_tokens, 3)
    assert.equal(trace.tokens, 25)
    assert.equal(trace.costUsd, 0.002)
    assert.match(trace.notes[0], /repeat 3/)
  })

  it('preserves zero and never fills missing case values from other answers', () => {
    const report = result({
      case_measurements: [
        {
          ...measurement,
          latency_s: 0,
          input_tokens: 0,
          output_tokens: null,
          cost_usd: null,
        },
      ],
    })
    const trace = buildCaseTrace(
      outcome(),
      caseTraceContext(config, report, 'Facts'),
    )
    assert.equal(trace.steps[0].durationMs, 0)
    assert.equal(trace.steps[0].usage?.input_tokens, 0)
    assert.equal(trace.tokens, null)
    assert.equal(trace.costUsd, null)
  })

  it('traces a failed case with the run averages and says they are averages', () => {
    const trace = buildCaseTrace(
      outcome(),
      caseTraceContext(config, result(), 'Facts'),
    )
    assert.deepEqual(
      trace.steps.map((step) => step.id),
      ['turn', 'question', 'agent', 'check'],
    )
    assert.equal(trace.scope, 'average')
    assert.equal(trace.totalMs, 2000)
    assert.equal(trace.tokens, 151)
    assert.equal(trace.costUsd, 0.1)
    const agent = trace.steps[2]
    assert.equal(agent.model, 'gpt-test')
    assert.equal(agent.durationBasis, 'average')
    const check = trace.steps[3]
    assert.equal(check.status, 'error')
    assert.equal(check.statusLabel, 'Did not pass')
    assert.match(
      check.detail ?? '',
      /Failed in 1 of 1 repeat\. Missed a fact\./,
    )
    assert.ok(trace.notes.some((note) => /averages/.test(note)))
  })

  it('shows a blocked case with no answer, time, tokens or cost', () => {
    const trace = buildCaseTrace(
      outcome({
        status: 'blocked',
        failedCount: 0,
        blockedCount: 1,
        reasons: [BLOCKED],
      }),
      caseTraceContext(config, result(), 'Safety'),
    )
    assert.equal(trace.totalMs, 0)
    assert.equal(trace.tokens, null)
    assert.equal(trace.costUsd, null)
    assert.equal(trace.steps[2].name, 'No answer returned')
    assert.equal(trace.steps[2].status, 'blocked')
    assert.equal(trace.steps[3].statusLabel, 'Blocked by content filter')
  })

  it('leaves out what the report does not hold', () => {
    const context = caseTraceContext(
      { id: 'a', model: 'unknown' } as ExperimentConfig,
      result({
        latency_s: null,
        tokens: null,
        cost_per_100_conversations_usd: null,
      }),
      'Facts',
    )
    assert.equal(context.model, null)
    const trace = buildCaseTrace(outcome(), context)
    assert.equal(trace.totalMs, 0)
    assert.equal(trace.tokens, null)
    assert.equal(trace.costUsd, null)
    assert.equal(trace.steps[2].durationMs, null)
    assert.equal(trace.steps[2].durationBasis, 'none')
  })
})

describe('case summary', () => {
  it('splits the runs into passed, did not pass and blocked', () => {
    assert.deepEqual(runBreakdown(result()), {
      passed: 3,
      failed: 1,
      blocked: 1,
      errored: 0,
      total: 5,
    })
    assert.deepEqual(runBreakdown(result({ repeats: 2 }))?.total, 10)
  })

  it('reads the outcome counts when the report has them and keeps errors apart', () => {
    const summary = runBreakdown(
      result({
        outcome_counts: {
          passed: 3,
          failed_check: 1,
          blocked_content_filter: 1,
          unanswered: 1,
          error_timeout: 1,
          error_incomplete: 0,
          error_unreachable: 1,
        },
      }),
    )
    assert.deepEqual(summary, {
      passed: 3,
      failed: 2,
      blocked: 1,
      errored: 2,
      total: 8,
    })
  })

  it('never reports a negative pass count', () => {
    const summary = runBreakdown(result({ case_count: 1 }))
    assert.equal(summary?.passed, 0)
    assert.equal(summary?.total, 2)
  })
})

describe('every case passed', () => {
  const clean = (overrides: Partial<ExperimentResult> = {}) =>
    result({
      repeats: 2,
      failed_cases: [],
      pass_rate: { mean: 1, min: 1, max: 1, per_repeat: [1, 1] },
      category_pass_rates: { k: 1 },
      ...overrides,
    })

  it('counts the questions when the report shows a complete 100% pass', () => {
    assert.equal(allPassedTotal(clean()), 10)
  })

  it('claims nothing from missing, zero or contradicting evidence', () => {
    assert.equal(allPassedTotal(null), null)
    assert.equal(allPassedTotal(clean({ pass_rate: null })), null)
    assert.equal(
      allPassedTotal(
        clean({
          pass_rate: { mean: null, min: null, max: null, per_repeat: null },
        }),
      ),
      null,
    )
    assert.equal(allPassedTotal(clean({ case_count: 0 })), null)
    assert.equal(allPassedTotal(clean({ repeats: 0 })), null)
    assert.equal(
      allPassedTotal(
        clean({ pass_rate: { mean: 0.9, min: 0.8, max: 1, per_repeat: null } }),
      ),
      null,
    )
    assert.equal(
      allPassedTotal(
        clean({ pass_rate: { mean: 1, min: 1, max: 1, per_repeat: [1, 0.5] } }),
      ),
      null,
    )
    assert.equal(
      allPassedTotal(clean({ category_pass_rates: { k: 0.5 } })),
      null,
    )
    assert.equal(
      allPassedTotal(clean({ category_pass_rates: { k: null } })),
      null,
    )
    assert.equal(allPassedTotal(result()), null)
  })
})

describe('attempt trace', () => {
  const context = {
    caseId: 'case-1',
    kindTitle: 'Grounded answers',
    repeat: 2,
    model: 'gpt-5-mini',
  }

  it('shows one passed attempt with its own figures and its checks as steps', () => {
    const trace = buildAttemptTrace(
      {
        outcome: 'passed',
        measurement: {
          case_id: 'case-1',
          category: 'grounded',
          repeat: 2,
          latency_s: 1.5,
          input_tokens: 100,
          output_tokens: 20,
          cost_usd: 0.002,
          checks: [{ check: 'citations', passed: true }],
        },
      },
      context,
    )
    assert.equal(trace.totalMs, 1500)
    assert.equal(trace.tokens, 120)
    assert.equal(trace.costUsd, 0.002)
    assert.equal(trace.steps[0].name, 'Test case · Repeat 2')
    assert.ok(
      trace.steps.some(
        (step) => step.parentId === 'check' && step.statusLabel === 'Passed',
      ),
    )
  })

  it('leaves missing figures missing', () => {
    const trace = buildAttemptTrace(
      { outcome: 'error_timeout', reason: 'timed out' },
      { ...context, repeat: null },
    )
    assert.equal(trace.steps[0].durationMs, null)
    assert.equal(trace.tokens, null)
    assert.equal(trace.costUsd, null)
    assert.match(trace.steps[0].name, /Repeat not recorded/)
  })
})
