import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import { parseReportList } from '../src/experiments.ts'
import { benchmarkAdvice, planUsd } from '../src/benchmarks/run-plan.ts'
import {
  blockedStart,
  caseLabel,
  comparisonSelection,
  estimateFor,
  ownQuestions,
  parseEvaluateAgents,
  parseComparison,
  parseCustomerEndpoints,
  parseFoundryVersions,
  parseRun,
  parseSavedRuns,
  parseStatus,
  parseTestSets,
  percentDone,
  problemCode,
  progressSentence,
  unknownCostNote,
  questionsProblem,
  runTiming,
  sumEstimates,
  usd,
  usdApprox,
  usdAtMost,
  usdOrUnknown,
  type EvaluateStatus,
  type OwnQuestions,
  type TestSet,
} from '../src/evaluate.ts'

const estimate = { calls: 20, callsAtMost: 24, usdLikely: 0.4, usdAtMost: 1 }

const own: OwnQuestions = {
  max: 5,
  maxCharacters: 1000,
  perQuestion: { calls: 2, callsAtMost: 3, usdLikely: 0.02, usdAtMost: 0.1 },
}

const set: TestSet = {
  id: 'standard',
  label: 'Standard',
  description: '',
  caseCount: 10,
  estimate,
  own: null,
}

const custom: TestSet = {
  id: 'custom',
  label: 'Your questions',
  description: '',
  caseCount: 0,
  estimate: { ...estimate, calls: 10, usdLikely: 0.1, usdAtMost: 0.5 },
  own,
}

const open: EvaluateStatus = {
  enabled: true,
  paused: false,
  reason: '',
  perRunCapUsd: null,
  remainingTurns: null,
  foundryProject: '',
  keepText: null,
}

describe('Benchmark preflight', () => {
  const status = parseStatus({
    enabled: true,
    verdictMinimum: { cases: 5, repeats: 3 },
    benchmarkMinRepeats: 3,
    perRunCapUsd: 3,
  })
  const pair = ['one', 'two'].map((id) => ({ id, set: custom }))

  it('uses the unrounded reservation at the exact cap, not likely cost or display precision', () => {
    const [standard] = parseTestSets([
      {
        ...set,
        caseCount: 5,
        perAnswerUsdAtMost: 0.04,
        estimate: { ...estimate, usdAtMost: 0.2 },
      },
    ])
    const both = sumEstimates([
      estimateFor(standard, 0, 3),
      estimateFor(standard, 0, 3),
    ])
    assert.equal(both.usdAtMost, 1.2)
    assert.equal(blockedStart({ ...status, perRunCapUsd: 1.2 }, both, 30), null)
    assert.equal(
      blockedStart({ ...status, perRunCapUsd: 1.199999 }, both, 30)?.problem,
      'over_budget',
    )
    assert.equal(planUsd(15.1234), '$15.1234')
  })

  it('counts distinct cases independently of repeats, with server-supplied minimums', () => {
    const changed = {
      ...status,
      verdictMinimum: { cases: 6, repeats: 4 },
      perRunCapUsd: 5,
    }
    const cases = benchmarkAdvice(changed, pair, 'one', 5, 5, 0)
    assert.match(cases.evidence, /Exploratory only.*6 distinct cases/)
    assert.doesNotMatch(cases.evidence, /set at least/)
    assert.equal(cases.suite?.cases, 6)
    const repeats = benchmarkAdvice(changed, pair, 'one', 6, 3, 0)
    assert.match(repeats.evidence, /set at least 4 repeats/)
    assert.equal(repeats.choice?.repeats, 4)
    const eligible = benchmarkAdvice(changed, pair, 'one', 6, 4, 0)
    assert.match(eligible.evidence, /Eligible.*inconclusive/)
    assert.equal(eligible.choice, undefined)
    const unknown = benchmarkAdvice(open, pair, 'one', 10, 5, 0)
    assert.match(unknown.evidence, /requirements unavailable/)
  })

  it('offers only plans that fit both limits and retain the primary and baseline', () => {
    const three = [...pair, { id: 'base', set: custom }]
    const reduced = benchmarkAdvice(status, three, 'base', 5, 5, 0)
    assert.deepEqual(reduced.choice, {
      targets: ['one', 'base'],
      repeats: 3,
      usd: 3,
    })

    it('prices a smaller saved suite from Standard only if suites are available', () => {
      const targets = pair.map(({ id }) => ({
        id,
        set: { ...set, perAnswerUsdAtMost: 0.1 },
      }))
      const suggestion = benchmarkAdvice(
        { ...status, maxSuiteCases: 50 },
        targets,
        'one',
        10,
        3,
        0,
      )
      assert.equal(suggestion.suite?.usd, 3)
      assert.equal(
        benchmarkAdvice(status, targets, 'one', 10, 3, 0).suite,
        undefined,
      )
    })
    const smaller = benchmarkAdvice(status, pair, 'one', 9, 3, 0)
    assert.equal(smaller.suite?.usd, 3)
    assert.equal(smaller.suite?.cases, 5)
    for (const limits of [{ perRunCapUsd: 2.99 }, { remainingTurns: 29 }]) {
      const none = benchmarkAdvice(
        { ...status, ...limits },
        pair,
        'one',
        9,
        3,
        0,
      )
      assert.match(
        none.unavailable ?? '',
        /No eligible setup.*exploratory only/,
      )
      assert.equal(none.choice, undefined)
      assert.equal(none.suite, undefined)
    }
  })

  it('never proposes a plan with unknown prices or mismatched Standard checks', () => {
    const [unpriced] = parseTestSets([
      {
        ...custom,
        maxQuestions: 5,
        perQuestion: { ...own.perQuestion, usdAtMost: null },
        routerBound: 'full',
      },
    ])
    const unpricedPlan = benchmarkAdvice(
      status,
      [pair[0], { id: 'other', set: unpriced }],
      'one',
      5,
      5,
      0,
    )
    assert.equal(unpricedPlan.choice, undefined)
    assert.equal(unpricedPlan.unavailable, undefined)
    const mismatch = pair.map(({ id }) => ({
      id,
      set: { ...set, fingerprint: id },
    }))
    assert.equal(
      benchmarkAdvice(status, mismatch, 'one', 10, 3, 0).compatible,
      false,
    )
  })
})

describe('evaluate parsing', () => {
  it('reads preserved cases and freezes elapsed time on interruption', () => {
    const startedAt = '2026-12-20T09:00:00Z'
    const finishedAt = '2026-12-20T09:00:10Z'
    const value = {
      runId: 'run-1',
      agent: 'sample',
      state: 'interrupted',
      startedAt,
      finishedAt,
      progress: { done: 1, total: 3 },
      cases: [{ index: 1, outcome: 'error_timeout', latencyMs: 2000 }],
      inFlight: true,
    }
    const saved = parseRun(value)
    assert.deepEqual(saved.cases, [
      {
        index: 1,
        outcome: 'error_timeout',
        latencyMs: 2000,
        inputTokens: null,
        outputTokens: null,
        estimatedCostUsd: null,
      },
    ])
    assert.equal(saved.inFlight, true)
    assert.deepEqual(runTiming(saved, Date.parse(finishedAt) + 60_000), {
      elapsed: 10,
      remaining: null,
    })
    assert.deepEqual(
      runTiming(
        parseRun({ ...value, state: 'running' }),
        Date.parse(finishedAt),
      ),
      { elapsed: 10, remaining: 20 },
    )
  })

  it('reads agents, test sets and saved runs', () => {
    assert.deepEqual(
      parseEvaluateAgents([
        { id: 'a', label: 'A', kind: 'own', testSetIds: ['quick', 4] },
        { id: 'b', label: 'B', kind: 'other' },
      ]),
      [
        { id: 'a', label: 'A', kind: 'own', testSetIds: ['quick'] },
        { id: 'b', label: 'B', kind: 'library', testSetIds: [] },
      ],
    )
    assert.equal(
      parseTestSets([
        { id: 'standard', label: 'Standard', caseCount: 10, estimate },
      ])[0]?.estimate.calls,
      20,
    )
    assert.equal(
      parseSavedRuns([
        { runId: 'r1', agent: 'a', label: 'A', state: 'done', headline: 'ok' },
      ])[0]?.finishedAt,
      null,
    )
  })

  it('reads the set where people write their own questions, and missing prices', () => {
    const [read] = parseTestSets([
      {
        id: 'custom',
        label: 'Your questions',
        caseCount: 0,
        maxQuestions: 5,
        maxQuestionCharacters: 1000,
        perQuestion: { calls: 2, usdLikely: null, usdAtMost: null },
        estimate: {
          calls: 10,
          callsAtMost: 15,
          usdLikely: null,
          usdAtMost: null,
        },
      },
    ])
    assert.equal(read?.own?.max, 5)
    assert.equal(read?.own?.perQuestion.usdLikely, null)
    assert.equal(read?.estimate.callsAtMost, 15)
  })

  it('keeps Lab runs out of the list of reference reports', () => {
    const base = {
      id: 'r',
      title: 'T',
      created_at: '2026-12-19T09:00:00Z',
      mode: 'live',
      case_count: 1,
      config_count: 1,
    }
    const list = parseReportList({
      reports: [
        { ...base, id: 'lab-run', origin: 'lab' },
        { ...base, origin: 'reference' },
        base,
      ],
    })
    assert.deepEqual(
      list.map((item) => item.id),
      ['r', 'r'],
    )
  })

  it('refuses an answer it cannot read', () => {
    assert.throws(() => parseEvaluateAgents({}), /cannot read/)
    assert.throws(() => parseTestSets([{ id: 'x', label: 'X' }]), /cannot read/)
    assert.throws(
      () => parseRun({ runId: 'r', agent: 'a', state: 'sleeping' }),
      /cannot read/,
    )
  })

  it('reads a run without a report and fills in quiet defaults', () => {
    const run = parseRun({ runId: 'r', agent: 'a', state: 'running' })
    assert.equal(run.report, null)
    assert.deepEqual(run.progress, { done: 0, total: 0 })
    assert.equal(run.spentUsd, null)
    assert.equal(run.unknownCostQuestions, 0)
    assert.equal(run.error, '')
  })

  it('binds a Chat candidate to the exact Foundry name and version', () => {
    const chatCandidate = {
      id: 'linked-0123456789abcdef01234567',
      label: 'claims v2.1',
      canAutoRoute: false,
    }
    const run = {
      runId: 'r',
      agent: 'foundry:claims@2.1',
      state: 'done',
      chatCandidate,
    }
    assert.deepEqual(parseRun(run).chatCandidate, chatCandidate)
    for (const other of [
      'claims@2.1',
      'foundry:claims@2',
      'foundry:claims',
      'foundry:other@2.1',
    ])
      assert.throws(() => parseRun({ ...run, agent: other }), /cannot read/)
    for (const invalid of [{ id: 'claims' }, { canAutoRoute: 'true' }])
      assert.throws(
        () =>
          parseRun({ ...run, chatCandidate: { ...chatCandidate, ...invalid } }),
        /cannot read/,
      )
  })

  it('reads the error and the stop note the Lab sends', () => {
    const run = parseRun({
      runId: 'r',
      agent: 'a',
      state: 'failed',
      error: { code: 'run_failed', message: 'It could not be completed.' },
      message: 'Stopped.',
    })
    assert.equal(run.error, 'It could not be completed.')
    assert.equal(run.stopNote, 'Stopped.')
  })

  it('reads the status and the per-run cap', () => {
    assert.deepEqual(
      parseStatus({
        enabled: false,
        paused: true,
        reason: 'Budget check',
        perRunCapUsd: 1,
        budget: { remainingTurns: 40 },
      }),
      {
        enabled: false,
        paused: true,
        reason: 'Budget check',
        perRunCapUsd: 1,
        remainingTurns: 40,
        foundryProject: '',
        keepText: null,
      },
    )
  })

  it('offers kept text only when the Lab allows it, and says whether the caller is signed in', () => {
    assert.deepEqual(
      parseStatus({
        enabled: true,
        keepText: { ttlHours: 24, signedIn: false },
      }).keepText,
      { ttlHours: 24, signedIn: false },
    )
    assert.equal(parseStatus({ enabled: true }).keepText, null)
    assert.equal(
      parseRun({ runId: 'r', agent: 'a', state: 'done', keepText: true })
        .keepText,
      true,
    )
    assert.equal(
      parseRun({ runId: 'r', agent: 'a', state: 'done', keepText: 'yes' })
        .keepText,
      false,
    )
  })

  it('reads customer endpoints, drops anything it does not know, and rejects bad entries', () => {
    const endpoint = {
      id: 'endpoint:contoso-support',
      label: 'Customer endpoint: Contoso support API',
      kind: 'customer-endpoint',
      protocol: 'responses',
      auth: 'managed-identity',
      priceModel: 'gpt-4.1-mini',
      timeoutSeconds: 60,
      maxOutputTokens: 1000,
      maxCallsPerDay: 50,
      url: 'https://agent.contoso.internal/v1/responses',
      evidence: {
        answers: 'measured',
        latency: 'measured',
        tokens: 'measured when the endpoint reports usage',
        cost: 'estimated at the gpt-4.1-mini list price',
        tools: 'unavailable',
      },
    }
    const [parsed] = parseCustomerEndpoints([endpoint])
    assert.deepEqual(
      parsed.evidence.map((item) => item.status),
      ['available', 'available', 'available', 'estimated', 'unavailable'],
    )
    assert.match(parsed.evidence[3].detail, /gpt-4\.1-mini list price/)
    assert.doesNotMatch(JSON.stringify(parsed), /contoso\.internal/)
    for (const broken of [
      { id: 'contoso-support' },
      { protocol: 'soap' },
      { auth: 'password' },
      { maxCallsPerDay: 0 },
      { priceModel: '' },
    ])
      assert.throws(() => parseCustomerEndpoints([{ ...endpoint, ...broken }]))
  })

  it('reads a Foundry version profile and stays safe with older replies', () => {
    const [profiled, legacyHosted, legacyPrompt] = parseFoundryVersions([
      {
        version: '3',
        kind: 'prompt',
        model: 'gpt-4.1-mini',
        runnable: true,
        blocker: null,
        evidence: [
          { id: 'cost', label: 'Cost', status: 'estimated', detail: 'd' },
          { id: 'odd', label: 'Odd', status: 'perfect', detail: 'd' },
          { status: 'available' },
        ],
      },
      { version: '1', kind: 'hosted', model: null },
      { version: '2', kind: 'prompt', model: 'gpt-4.1' },
    ])
    assert.deepEqual(
      profiled.evidence.map((item) => [item.id, item.status, item.next]),
      [
        ['cost', 'estimated', ''],
        ['odd', 'unavailable', ''],
      ],
    )
    assert.equal(profiled.runnable, true)
    assert.deepEqual(
      [legacyHosted.runnable, legacyHosted.blocker, legacyHosted.evidence],
      [false, null, []],
    )
    assert.equal(legacyPrompt.runnable, true)
  })
})

describe('evaluate errors', () => {
  it('reads the code from either error shape', () => {
    assert.equal(problemCode({ error: { code: 'busy', message: 'x' } }), 'busy')
    assert.equal(problemCode({ error: 'paused' }), 'paused')
    assert.equal(problemCode(null), '')
  })
})

describe('own questions', () => {
  it('splits by line and drops blanks and repeats', () => {
    assert.deepEqual(ownQuestions(' One?\r\n\nTwo?\none?\n'), ['One?', 'Two?'])
  })

  it('limits the count and the length from what the Lab allows', () => {
    const many = Array.from({ length: 6 }, (_, i) => `q${i}`)
    assert.match(questionsProblem(many, own), /up to 5/i)
    assert.match(questionsProblem(['x'.repeat(1001)], own), /Question 1/)
    assert.equal(questionsProblem(['ok'], own), '')
    assert.equal(questionsProblem(many, null), '')
  })

  it('prices written questions one by one', () => {
    assert.deepEqual(estimateFor(set, 3), estimate)
    const three = estimateFor(custom, 3)
    assert.equal(three.calls, 6)
    assert.equal(three.callsAtMost, 9)
    assert.ok(Math.abs((three.usdLikely ?? 0) - 0.06) < 1e-9)
    assert.ok(Math.abs((three.usdAtMost ?? 0) - 0.3) < 1e-9)
  })

  it('prices every repeat and names each case by question and repeat', () => {
    // #948: two questions asked three times are six conversations.
    const repeated = estimateFor(custom, 2, 3)
    assert.equal(repeated.calls, 12)
    assert.equal(repeated.callsAtMost, 18)
    assert.ok(Math.abs((repeated.usdAtMost ?? 0) - 0.6) < 1e-9)
    // A listed test set is priced as listed once, and once per repeat for a Benchmark.
    assert.deepEqual(estimateFor(set, 3, 1), estimate)
    const benchmark = estimateFor(set, 0, 3)
    assert.equal(benchmark.calls, 60)
    assert.equal(benchmark.callsAtMost, 72)
    assert.ok(Math.abs((benchmark.usdAtMost ?? 0) - 3) < 1e-9)
    assert.equal(
      estimateFor({ ...set, estimate: { ...estimate, usdAtMost: null } }, 0, 3)
        .usdAtMost,
      null,
    )

    const run = parseRun({
      runId: 'r',
      agent: 'foundry:sample@2',
      state: 'running',
      progress: { done: 3, total: 6 },
      repeats: 3,
    })
    assert.equal(run.repeats, 3)
    assert.deepEqual(
      [1, 2, 3, 6].map((index) => caseLabel(run, index)),
      [
        'Case 1 · Repeat 1',
        'Case 2 · Repeat 1',
        'Case 1 · Repeat 2',
        'Case 2 · Repeat 3',
      ],
    )
    assert.match(
      progressSentence(run),
      /^3 of 6 answers checked \(2 questions, each asked 3 times\)\./,
    )
    for (const repeats of [0, 6, 2.5, '2', null]) {
      const once = parseRun({ ...run, state: 'running', repeats })
      assert.equal(once.repeats, 1)
      assert.equal(caseLabel(once, 4), 'Case 4')
    }
    assert.equal(run.benchmark, false)
    assert.equal(parseRun({ ...run, benchmark: true }).benchmark, true)
    assert.equal(parseRun({ ...run, benchmark: 'yes' }).benchmark, false)
  })

  it('keeps a missing price missing', () => {
    const unpriced: TestSet = {
      ...custom,
      own: {
        ...own,
        perQuestion: {
          calls: 2,
          callsAtMost: 3,
          usdLikely: null,
          usdAtMost: null,
        },
      },
    }
    assert.equal(estimateFor(unpriced, 2).usdAtMost, null)
    assert.equal(usdOrUnknown(null), 'not available')
  })

  it('words a tiny amount as under a cent and larger ones as about', () => {
    assert.equal(usdApprox(0.004), 'under $0.01')
    assert.equal(usdApprox(0.4), `about ${usd(0.4)}`)
  })
})

describe('start gating', () => {
  it('lets a run start when running is on and the budget covers it', () => {
    assert.equal(blockedStart(open, set.estimate, set.caseCount), null)
    assert.equal(blockedStart(null, set.estimate, set.caseCount), null)
  })

  it('budgets questions rather than the model calls their tools can make', () => {
    assert.equal(
      blockedStart(
        { ...open, remainingTurns: 10 },
        set.estimate,
        set.caseCount,
      ),
      null,
    )
    assert.equal(
      blockedStart({ ...open, remainingTurns: 1 }, estimateFor(custom, 1), 1),
      null,
    )
    assert.equal(
      blockedStart({ ...open, remainingTurns: 1 }, estimateFor(custom, 2), 2)
        ?.problem,
      'over_budget',
    )
  })

  it('explains each reason in plain words', () => {
    assert.equal(
      blockedStart({ ...open, enabled: false }, set.estimate, set.caseCount)
        ?.problem,
      'not_enabled',
    )
    assert.match(
      blockedStart({ ...open, enabled: false }, set.estimate, set.caseCount)
        ?.text ?? '',
      /Lab admin enables running/,
    )
    assert.equal(
      blockedStart({ ...open, remainingTurns: 5 }, set.estimate, set.caseCount)
        ?.problem,
      'over_budget',
    )
    assert.equal(
      blockedStart({ ...open, perRunCapUsd: 0.5 }, set.estimate, set.caseCount)
        ?.problem,
      'over_budget',
    )
    assert.equal(
      blockedStart(
        { ...open, perRunCapUsd: 0.5 },
        { ...estimate, usdAtMost: null },
        set.caseCount,
      )?.problem,
      'no_list_price',
    )
  })

  it('shows paused even though the Lab also reports it as not enabled', () => {
    const paused = blockedStart(
      { ...open, enabled: false, paused: true, reason: 'Budget check' },
      set.estimate,
      set.caseCount,
    )
    assert.equal(paused?.problem, 'paused')
    assert.match(paused?.text ?? '', /Budget check/)
  })
})

describe('run wording', () => {
  it('formats money and progress', () => {
    assert.equal(usd(0), '$0.00')
    assert.equal(usd(0.004), 'less than $0.01')
    assert.equal(usd(0.4), '$0.40')
    assert.equal(usd(12.4), '$12')
    const run = parseRun({
      runId: 'r',
      agent: 'a',
      state: 'running',
      progress: { done: 3, total: 12 },
      spentUsd: 0.2,
      capUsd: 1,
    })
    assert.equal(
      progressSentence(run),
      '3 of 12 test cases checked. Spent $0.20 of $1.00.',
    )
    assert.equal(percentDone(run), 25)
    assert.equal(
      progressSentence({ ...run, unknownCostQuestions: 1 }),
      '3 of 12 test cases checked. Spent at least $0.20 of $1.00.',
    )
    assert.equal(
      progressSentence({ ...run, spentUsd: null, unknownCostQuestions: 3 }),
      '3 of 12 test cases checked. Spend is unknown. The cap is $1.00.',
    )
    // #985: when every unknown cost had a ceiling, the spend is an upper bound, not a guess.
    const bounded = parseRun({
      runId: 'r',
      agent: 'a',
      state: 'running',
      progress: { done: 3, total: 12 },
      spentUsd: null,
      unknownCostQuestions: 3,
      unknownCostEstimateUsd: 0.07,
      costAtMostUsd: 0.07,
      capUsd: 1,
    })
    assert.equal(bounded.costAtMostUsd, 0.07)
    assert.equal(
      progressSentence(bounded),
      '3 of 12 test cases checked. Spent at most $0.07 of $1.00.',
    )
    assert.match(unknownCostNote(bounded), /at the most its reported tokens/)
    // #990: an upper bound is rounded up at the shown precision, never to the nearest.
    assert.equal(
      progressSentence({ ...bounded, costAtMostUsd: 0.0721 }),
      '3 of 12 test cases checked. Spent at most $0.08 of $1.00.',
    )
    assert.equal(usdAtMost(0.07), '$0.07')
    assert.equal(usdAtMost(0.004), '$0.01')
    assert.equal(usdAtMost(0), '$0.00')
    assert.equal(usdAtMost(9.991), '$10')
    assert.equal(usdAtMost(12.1), '$13')
    assert.equal(usd(12.1), '$12')
    assert.match(
      unknownCostNote({ ...bounded, costAtMostUsd: undefined }),
      /worst-case estimate/,
    )
  })
})

describe('a comparison of several targets', () => {
  const body = {
    comparisonId: 'lab-compare-20260101000000-abcdef',
    state: 'done',
    baseline: 'twin',
    repeats: 3,
    capUsd: 2,
    spentUsd: 0.5,
    testSetLabel: 'Standard checks',
    targets: [
      { agent: 'intake', label: 'Intake', runId: 'lab-run-1', state: 'done' },
      { agent: 'twin', label: 'Twin', runId: 'lab-run-2', state: 'done' },
      { agent: 'third', label: 'Third', runId: null, state: null },
    ],
  }

  it('reads the comparison and its targets', () => {
    const comparison = parseComparison(body)
    assert.equal(comparison.repeats, 3)
    assert.equal(comparison.targets[2].runId, null)
    assert.equal(comparison.targets[2].state, null)
    assert.throws(() => parseComparison({ ...body, targets: 'x' }))
  })

  it('opens only finished targets, with the chosen baseline', () => {
    assert.deepEqual(comparisonSelection(parseComparison(body)), {
      picked: ['lab-run-1', 'lab-run-2'],
      baseline: 'lab-run-2',
    })
    const stopped = parseComparison({
      ...body,
      baseline: 'third',
      targets: [body.targets[0], { ...body.targets[1], state: 'stopped' }],
    })
    assert.equal(comparisonSelection(stopped), null)
    const fallback = parseComparison({ ...body, baseline: 'third' })
    assert.equal(comparisonSelection(fallback)?.baseline, 'lab-run-1')
  })

  it('adds the estimates, and an unknown price leaves the total unknown', () => {
    const total = sumEstimates([estimate, estimate])
    assert.equal(total.calls, 40)
    assert.equal(total.callsAtMost, 48)
    assert.equal(total.usdAtMost, 2)
    const unknown = sumEstimates([estimate, { ...estimate, usdAtMost: null }])
    assert.equal(unknown.usdAtMost, null)
    assert.equal(unknown.usdLikely, 0.8)
  })
})
