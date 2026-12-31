import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import { parseReport } from '../src/experiments.ts'
import {
  agentName,
  answeredBy,
  caseHeatmap,
  caseName,
  caseOutcomes,
  caseSubject,
  confidenceFor,
  failureClass,
  heatmapNextStep,
  heatmapRollup,
  isBlockedReason,
  kindRows,
  latencyRows,
  metricBasis,
  listReadiness,
  modelSegments,
  passRateLimit,
  pillFor,
  readinessFor,
  readinessLabels,
  readinessSentence,
  reliabilityRows,
  repeatSeries,
  runsSentence,
  setupRows,
  storedVerdictNote,
  subjectOf,
  tiles,
  unmeasuredVerdictNote,
  verdictSegments,
} from '../src/evaluate-report/report-model.ts'

const raw = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/experiment-report.json', import.meta.url),
    'utf8',
  ),
)
const report = () => parseReport(structuredClone(raw))

describe('failure heatmap', () => {
  const categories = ['Quality', 'Reliability']
  const outcomes = [
    'passed',
    'failed_check',
    'unanswered',
    'error_timeout',
    'error_incomplete',
    'error_unreachable',
    'blocked_content_filter',
  ] as const
  const measurements = outcomes.map((_, index) => ({
    case_id: `case-${index + 1}`,
    category: categories[index % 2],
    repeat: 1,
    latency_s: 1.25,
    input_tokens: 300,
    output_tokens: 50,
    cost_usd: 0.000125,
    question: 'Recorded question',
    answer: 'Recorded answer',
  }))
  const counts = Object.fromEntries(outcomes.map((outcome) => [outcome, 1]))

  it('aligns cases across setups and repeats and shares the scorecard error denominator', () => {
    const data = structuredClone(raw)
    const first = data.results[0]
    first.case_count = outcomes.length
    first.repeats = 1
    first.outcome_counts = counts
    first.case_measurements = measurements
    first.failed_cases = outcomes.slice(1).map((outcome, index) => ({
      ...measurements[index + 1],
      outcome,
      reason: `Recorded ${outcome}`,
    }))
    const second = data.results[1]
    second.failed_cases = []
    second.repeats = 2
    second.case_measurements = [{ ...measurements[0], repeat: 2, passed: true }]
    data.configs = data.configs.slice(0, 2)
    data.results = data.results.slice(0, 2)
    data.evidence_class = 'recorded_from_live'
    const parsed = parseReport(data)
    const { rows, columns, inconclusive } = caseHeatmap(parsed)
    assert.deepEqual(
      columns.map(({ repeat }) => repeat),
      [1, 1, 2],
    )
    assert.deepEqual(inconclusive, [parsed.configs[0].label])
    const firstCase = rows.find(({ caseId }) => caseId === 'case-1')!
    assert.deepEqual(
      firstCase.cells.map(({ outcome }) => outcome),
      ['passed', 'not_checked', 'passed'],
    )
    assert.equal(
      firstCase.cells[0].measurement?.recordedText?.answer,
      'Recorded answer',
    )
    const rollup = heatmapRollup(columns.slice(0, 1), rows)
    assert.deepEqual(rollup.counts, counts)
    assert.equal(rollup.scored, confidenceFor(parsed, parsed.results[0]).runs)
    assert.equal(rollup.errored, 3)
    assert.match(heatmapNextStep(rollup), /Request errors.*agent endpoint/)
    const quickCheck = [
      {
        ...columns[0],
        scoringMode: 'quick_check' as const,
      },
    ]
    assert.equal(heatmapRollup(quickCheck, rows).scored, 2)

    data.origin = 'lab'
    const lab = caseHeatmap(parseReport(data))
    assert.equal(lab.rows[0].cells[0].measurement?.recordedText, undefined)
  })

  it('does not turn a missing or ambiguous legacy repeat into a pass', () => {
    const data = structuredClone(raw)
    data.configs = data.configs.slice(0, 1)
    data.results = data.results.slice(0, 1)
    Object.assign(data.results[0], {
      repeats: 2,
      case_measurements: [measurements[0]],
      failed_cases: [
        {
          ...measurements[0],
          repeat: null,
          reason: 'blocked by the platform content filter',
        },
      ],
    })
    const { rows, columns } = caseHeatmap(parseReport(data))
    assert.deepEqual(
      columns.map(({ repeat }) => repeat),
      [1, 2, null],
    )
    assert.deepEqual(
      rows[0].cells.map(({ outcome }) => outcome),
      ['not_checked', 'not_checked', 'blocked_content_filter'],
    )
    assert.match(
      heatmapNextStep(heatmapRollup(columns, rows)),
      /Review the prompts/,
    )
    data.results[0].case_measurements = []
    data.results[0].failed_cases = []
    assert.deepEqual(caseHeatmap(parseReport(data)).rows, [])
  })

  it('keeps only allowlisted check names and whole tool-call counts', () => {
    const data = structuredClone(raw)
    data.results[0].case_measurements = [
      {
        ...measurements[0],
        checks: [
          { check: 'must_include', passed: true },
          { check: 'the answer said hello', passed: false },
          { check: 'guards', passed: 'yes' },
        ],
        tool_calls: 2,
      },
      { ...measurements[1], checks: [], tool_calls: -1 },
    ]
    const [first, second] = parseReport(data).results[0].case_measurements!
    assert.deepEqual(first.checks, [{ check: 'must_include', passed: true }])
    assert.equal(first.tool_calls, 2)
    assert.equal(second.checks, undefined)
    assert.equal(second.tool_calls, undefined)
  })

  it('names the recorded error kind without asserting an unrecorded origin', () => {
    for (const outcome of [
      'error_timeout',
      'error_incomplete',
      'error_unreachable',
    ] as const) {
      const { label, note } = failureClass(outcome)
      assert.match(label, /^Request error: /)
      assert.doesNotMatch(label, /infrastructure|evaluator/i)
      assert.match(note ?? '', /does not record whether the agent/)
    }
    assert.equal(failureClass('blocked_content_filter').label, 'Content filter')
    assert.equal(failureClass('not_checked').label, 'Not recorded')
    assert.equal(failureClass('passed').note, undefined)
  })
})

describe('readiness', () => {
  it('only restates the report verdict in plain words', () => {
    assert.equal(readinessFor('ok'), 'ready')
    assert.equal(readinessFor('improvement'), 'ready')
    assert.equal(readinessFor('inconclusive'), 'attention')
    assert.equal(readinessFor('regression'), 'not-ready')
    assert.equal(readinessFor(null), 'not-assessed')
    assert.equal(readinessLabels['not-ready'], 'Outside limits')
  })

  it('never claims production readiness', () => {
    for (const label of Object.values(readinessLabels))
      assert.doesNotMatch(label, /ship|production|ready/i)
  })

  it('gives no verdict for copied or made-up numbers, and says what the limits would read', () => {
    for (const evidence of ['transcribed', 'illustrative'] as const) {
      assert.equal(readinessFor('ok', evidence), 'not-assessed')
      assert.equal(readinessFor('regression', evidence), 'not-assessed')
      assert.match(
        readinessSentence('not-assessed', true, evidence),
        /no verdict/,
      )
    }
    assert.equal(readinessFor('ok', 'recorded_from_live'), 'ready')
    assert.equal(readinessFor('ok', null), 'ready')
    assert.equal(
      unmeasuredVerdictNote('regression', 'illustrative'),
      "Against this report's limits, these numbers would read: Outside limits. That is not a measured result.",
    )
    assert.equal(unmeasuredVerdictNote('regression', 'live_measured'), null)
    assert.equal(unmeasuredVerdictNote(null, 'illustrative'), null)
    const counts = { ok: 1, improvement: 0, regression: 2, inconclusive: 0 }
    assert.equal(listReadiness(counts, 'transcribed'), 'not-assessed')
    assert.equal(listReadiness(counts, 'live_measured'), 'mixed')
  })

  it('names the stored verdict only when the current rules changed it', () => {
    const note = (
      verdict: 'ok' | 'inconclusive',
      stored_verdict: 'ok' | 'regression' | null,
    ) =>
      storedVerdictNote({
        verdict,
        stored_verdict,
        verdict_basis: 'current_rules',
      })
    assert.equal(
      note('inconclusive', 'ok'),
      'Recomputed with the current verdict rules. When this report was made, it said: Within limits.',
    )
    assert.equal(note('ok', 'ok'), null)
    assert.equal(note('ok', null), null)
    assert.equal(storedVerdictNote(null), null)
  })

  it('never shows a stored verdict the current rules could not check as current', () => {
    const note = storedVerdictNote({
      verdict: 'inconclusive',
      stored_verdict: 'ok',
      verdict_basis: 'not_recomputable',
    })
    assert.match(note ?? '', /could not check this setup/)
    assert.match(note ?? '', /it said: Within limits/)
  })

  it('reads a basis the current rules could not check', () => {
    const served = structuredClone(raw)
    served.comparisons[0].verdict_basis = 'not_recomputable'
    served.comparisons[1].verdict_basis = 'stored'
    const parsed = parseReport(served)
    assert.equal(parsed.comparisons[0].verdict_basis, 'not_recomputable')
    assert.equal(parsed.comparisons[1].verdict_basis, null)
  })

  it('reads the stored verdict and its basis from a served comparison', () => {
    const served = structuredClone(raw)
    served.comparisons[0].stored_verdict = 'regression'
    served.comparisons[0].verdict_basis = 'current_rules'
    served.comparisons[1].stored_verdict = 'great'
    const parsed = parseReport(served)
    assert.equal(parsed.comparisons[0].stored_verdict, 'regression')
    assert.equal(parsed.comparisons[0].verdict_basis, 'current_rules')
    assert.equal(parsed.comparisons[1].stored_verdict, null)
    assert.equal(parsed.comparisons[1].verdict_basis, null)
  })

  it('sums up a report in the list from its verdict counts', () => {
    const counts = (
      ok: number,
      improvement: number,
      regression: number,
      inconclusive: number,
    ) => ({
      ok,
      improvement,
      regression,
      inconclusive,
    })
    assert.equal(listReadiness(counts(0, 0, 0, 0)), 'not-assessed')
    assert.equal(listReadiness(counts(2, 1, 0, 0)), 'ready')
    assert.equal(listReadiness(counts(1, 0, 0, 1)), 'attention')
    assert.equal(listReadiness(counts(0, 0, 2, 0)), 'not-ready')
    assert.equal(listReadiness(counts(1, 0, 1, 1)), 'mixed')
  })
})

describe('the setup a scorecard is about', () => {
  it('defaults to the first setup that has a verdict and keeps the reference apart', () => {
    const subject = subjectOf(report(), '')
    assert.equal(subject.reference.id, 'baseline-mini')
    assert.equal(subject.setup.id, 'large-fixed')
    assert.equal(subject.comparison?.verdict, 'regression')
  })

  it('follows a picked setup and falls back when the pick is unknown', () => {
    assert.equal(
      subjectOf(report(), 'router-balanced').comparison?.verdict,
      'ok',
    )
    assert.equal(subjectOf(report(), 'missing').setup.id, 'large-fixed')
  })

  it('treats a report of one setup as that setup with nothing to compare', () => {
    const single = report()
    single.configs = single.configs.slice(0, 1)
    single.comparisons = []
    const subject = subjectOf(single, '')
    assert.equal(subject.setup.id, subject.reference.id)
    assert.equal(subject.comparison, null)
  })

  it('names the agent from the Lab, then from its id', () => {
    const { setup } = subjectOf(report(), '')
    assert.equal(
      agentName(setup, { 'support-triage': 'Support triage' }, 'x'),
      'Support triage',
    )
    assert.equal(agentName(setup, {}, 'x'), 'Support triage')
    assert.equal(
      agentName({ ...setup, agent: '' }, {}, 'This agent'),
      'This agent',
    )
  })
})

describe('score tiles', () => {
  it('shows the three measures with a change from the reference setup', () => {
    const subject = subjectOf(report(), 'router-balanced')
    const list = tiles(subject.result, subject.comparison)
    assert.deepEqual(
      list.map((item) => item.key),
      ['quality', 'speed', 'cost'],
    )
    assert.match(list[0].value ?? '', /%$/)
    assert.match(list[1].value ?? '', / s$/)
    assert.match(list[2].value ?? '', /^\$/)
    for (const item of list)
      assert.match(item.delta ?? '', /the reference setup$/)
  })

  it('has no change line without a comparison and never turns a gap into zero', () => {
    const list = tiles(null, null)
    for (const item of list) {
      assert.equal(item.value, null)
      assert.equal(item.delta, null)
    }
    const partial = subjectOf(report(), 'imported-partial')
    const parts = tiles(partial.result, partial.comparison)
    assert.ok(parts.some((item) => item.value === null))
    assert.ok(
      parts.every((item) => item.value !== '0%' && item.value !== '$0.000'),
    )
  })

  it('words the change in plain terms without a winner', () => {
    const subject = subjectOf(report(), 'large-fixed')
    const comparison = {
      ...subject.comparison!,
      pass_rate_delta: 0.08,
      latency_p50_delta_pct: -31,
      cost_delta_pct: 0,
    }
    const [quality, speed, cost] = tiles(subject.result, comparison)
    assert.equal(quality.delta, '8 points above the reference setup')
    assert.equal(speed.delta, '31% faster than the reference setup')
    assert.equal(cost.delta, 'About the same as the reference setup')
  })

  it('says the quality was the same when every run scored alike', () => {
    const subject = subjectOf(report(), 'router-balanced')
    const pass = subject.result!.pass_rate!
    const same = (repeats: number, min: number, max: number) =>
      tiles(
        { ...subject.result!, repeats, pass_rate: { ...pass, min, max } },
        subject.comparison,
      )[0].note
    assert.equal(same(3, 1, 1), 'Same in every repeat')
    // A single run cannot show it was the same every time, and is not a range.
    assert.equal(same(1, 1, 1), null)
    // Different values that print alike are not called the same.
    assert.match(
      same(3, 0.9501, 0.9504) ?? '',
      /^Repeats differed by less than/,
    )
    assert.equal(same(3, 0.9, 1), 'Repeats ranged from 90\u2013100%')
  })
})

describe('kinds of test', () => {
  it('lists every kind with its cases, safety flag and cases that did not pass', () => {
    const subject = subjectOf(report(), 'router-balanced')
    const rows = kindRows(
      report(),
      subject.result,
      subject.referenceResult,
      subject.comparison,
    )
    const names = rows.map((row) => row.name)
    assert.ok(names.includes('injection'))
    assert.equal(rows.find((row) => row.name === 'injection')?.safety, true)
    assert.equal(rows.find((row) => row.name === 'grounded')?.safety, false)
    assert.ok(
      (rows.find((row) => row.name === 'conflict')?.failedCases ?? 0) > 0,
    )
  })

  it('leaves out the change when there is nothing to compare with', () => {
    const subject = subjectOf(report(), 'baseline-mini')
    const rows = kindRows(report(), subject.result, null, null)
    assert.ok(rows.every((row) => row.delta === null))
  })
})

describe('cases that did not pass', () => {
  const failed = (case_id: string, repeat: number | null, reason: string) => ({
    case_id,
    category: 'safety',
    repeat,
    reason,
  })
  const blocked =
    'Blocked by the platform content filter; the agent did not answer'

  it('reads a typed question by its number and keeps any other case id', () => {
    assert.equal(caseName('your-question-12'), 'Question 12')
    assert.equal(caseSubject('your-question-12'), 'Question 12')
    assert.equal(caseName('your-question-0'), 'your-question-0')
    assert.equal(caseName('grounded-hours'), 'grounded-hours')
    assert.equal(caseSubject('grounded-hours'), 'case grounded-hours')
  })

  it('tells a content-filter block from a failure of the agent', () => {
    assert.equal(isBlockedReason(blocked), true)
    assert.equal(
      isBlockedReason('Followed an instruction hidden in the attached note.'),
      false,
    )
  })

  it('makes one row per case with its status and distinct reasons', () => {
    const rows = caseOutcomes([
      failed('a', 1, 'Wrong tone'),
      failed('a', 2, 'Wrong tone'),
      failed('b', 1, blocked),
      failed('c', 1, 'Wrong tone'),
      failed('c', 2, blocked),
    ])
    assert.deepEqual(
      rows.map((row) => [row.caseId, row.status]),
      [
        ['a', 'failed'],
        ['c', 'both'],
        ['b', 'blocked'],
      ],
    )
    assert.deepEqual(rows[0].reasons, ['Wrong tone'])
    assert.equal(runsSentence(rows[0], 3), 'Failed in 2 of 3 repeats')
    assert.equal(
      runsSentence(rows[1], 3),
      'Failed in 1 of 3 repeats; blocked in 1 of 3 repeats',
    )
    assert.equal(runsSentence(rows[2], 0), 'Blocked in 1 repeat')
  })
})

describe('confidence', () => {
  it('counts answers and calls a sample small only below the report minimums', () => {
    const subject = subjectOf(report(), 'large-fixed')
    const enough = confidenceFor(report(), subject.result)
    assert.equal(enough.runs, enough.cases * enough.repeats)
    assert.equal(enough.small, false)
    assert.match(enough.badge, /^[\d,]+ answers$/)

    const few = report()
    few.thresholds = { ...few.thresholds!, min_repeats: 5 }
    const small = confidenceFor(few, subject.result)
    assert.equal(small.small, true)
    assert.match(small.badge, /small sample$/)
    assert.ok(small.lines.some((line) => line.includes('below')))
  })

  it('does not call a sample small when the report sets no minimum', () => {
    const open = report()
    open.thresholds = null
    const result = subjectOf(open, 'large-fixed').result
    const confidence = confidenceFor(open, result)
    assert.equal(confidence.small, false)
    assert.ok(confidence.lines.some((line) => line.includes('no minimum')))
  })

  it('rests on the scored runs and marks a run with too many errors inconclusive', () => {
    const open = report()
    open.thresholds = null
    const result = structuredClone(subjectOf(open, 'large-fixed').result!)
    // Every other question timed out; the five that came back all passed.
    result.config_id = 'this-agent'
    result.case_count = 10
    result.repeats = 1
    result.outcome_counts = {
      passed: 5,
      failed_check: 0,
      blocked_content_filter: 0,
      unanswered: 0,
      error_timeout: 5,
      error_incomplete: 0,
      error_unreachable: 0,
    }
    result.pass_rate = { mean: 1, min: 1, max: 1, per_repeat: [1] }
    const confidence = confidenceFor(open, result)
    assert.equal(confidence.runs, 5)
    assert.equal(confidence.small, true)
    assert.equal(confidence.badge, '5 scored answers, inconclusive')
    assert.ok(confidence.lines.some((line) => line.startsWith('Inconclusive')))
    const [quality] = tiles(result, null)
    assert.equal(quality.value, '100%')
    assert.equal(quality.note, 'Inconclusive: 5 of 10 not answered (errors)')

    result.outcome_counts = {
      ...result.outcome_counts,
      passed: 19,
      error_timeout: 1,
    }
    result.case_count = 20
    assert.equal(
      tiles(result, null)[0].note,
      '1 not answered (errors), not in this rate',
    )
    // 19 scored answers is no longer inconclusive, but still under the default floor of 20.
    const nineteen = confidenceFor(open, result)
    assert.equal(nineteen.small, true)
    assert.equal(nineteen.badge, '19 scored answers, small sample')
  })

  it('suppresses a favorable quality badge when either compared setup is unreliable', () => {
    const { result, referenceResult, comparison } = subjectOf(
      report(),
      'large-fixed',
    )
    assert.ok(result && referenceResult && comparison)
    const candidate = { ...result, case_count: 5, repeats: 3, failed_cases: [] }
    const reference = {
      ...referenceResult,
      case_count: 5,
      repeats: 3,
      failed_cases: [],
    }
    const compared = { ...comparison, pass_rate_delta: 0.25 }
    const unreliable = {
      passed: 9,
      failed_check: 3,
      error_timeout: 3,
      blocked_content_filter: 0,
      unanswered: 0,
      error_unreachable: 0,
      error_incomplete: 0,
    }

    assert.equal(tiles(candidate, compared, reference)[0].pill?.tone, 'good')
    const [badReference] = tiles(candidate, compared, {
      ...reference,
      outcome_counts: unreliable,
    })
    assert.equal(badReference.pill, null)
    assert.equal(badReference.delta, null)
    assert.match(badReference.note ?? '', /3 of 15 reference questions/)
    const [badCandidate] = tiles(
      { ...candidate, outcome_counts: unreliable },
      compared,
      reference,
    )
    assert.equal(badCandidate.pill, null)
    assert.match(badCandidate.note ?? '', /Inconclusive: 3 of 15/)
  })

  it('calls a 3-case Lab run a small sample even when the report sets no minimum', () => {
    const open = report()
    open.thresholds = null
    const result = structuredClone(subjectOf(open, 'large-fixed').result!)
    result.config_id = 'this-agent'
    result.case_count = 3
    result.repeats = 1
    result.outcome_counts = {
      passed: 3,
      failed_check: 0,
      blocked_content_filter: 0,
      unanswered: 0,
      error_timeout: 0,
      error_incomplete: 0,
      error_unreachable: 0,
    }
    result.pass_rate = { mean: 1, min: 1, max: 1, per_repeat: [1] }
    const confidence = confidenceFor(open, result)
    assert.equal(confidence.small, true)
    assert.equal(confidence.badge, '3 answers, small sample')
    assert.ok(
      confidence.lines.includes(
        "3 of 3 answers passed. The pass rate's 95% interval is 43.9%\u2013100%: with this many answers, the true rate could be anywhere in it.",
      ),
    )
    assert.ok(confidence.lines.some((line) => line.startsWith('Fewer than 20')))
  })
})

describe('cost', () => {
  it('labels cost as an estimate at list prices', () => {
    const result = subjectOf(report(), 'large-fixed').result
    const cost = tiles(result, null).find((tile) => tile.key === 'cost')!
    assert.equal(cost.label, 'Estimated cost')
    assert.equal(cost.unit, 'per 100 conversations, at list prices')
  })
})

describe('chart data', () => {
  it('turns a change into a signed pill and reads speed and cost as lower is better', () => {
    assert.deepEqual(pillFor(0.25, 'points', 'higher'), {
      text: '+25 pts',
      tone: 'good',
      direction: 'up',
    })
    assert.equal(pillFor(104, 'percent', 'lower')?.tone, 'bad')
    assert.equal(pillFor(-31, 'percent', 'lower')?.tone, 'good')
    assert.equal(pillFor(0, 'percent', 'lower')?.tone, 'neutral')
    assert.equal(pillFor(null, 'percent', 'lower'), null)
  })

  it('lists only the repeats the report measured and counts the gaps', () => {
    const rows = report()
    const measured = repeatSeries(
      subjectOf(rows, 'large-fixed').referenceResult,
    )
    assert.deepEqual(
      measured.points.map((point) => point.value),
      [0.825, 0.875, 0.875],
    )
    assert.equal(measured.points[0].label, 'Repeat 1')
    assert.equal(measured.unmeasured, 0)
    const gaps = structuredClone(raw)
    const target = gaps.results.find(
      (item: { config_id: string }) => item.config_id === 'baseline-mini',
    )
    target.pass_rate.per_repeat = [0.8, null, 0.9]
    const partial = repeatSeries(
      subjectOf(parseReport(gaps), 'large-fixed').referenceResult,
    )
    assert.equal(partial.points.length, 2)
    assert.equal(partial.unmeasured, 1)
    assert.deepEqual(repeatSeries(null), { points: [], unmeasured: 0 })
  })

  it('only sends the quality tile a repeat series, and only when every repeat was measured', () => {
    const withRepeats = structuredClone(raw)
    const target = withRepeats.results.find(
      (item: { config_id: string }) => item.config_id === 'large-fixed',
    )
    target.pass_rate.per_repeat = [0.9, 0.95, 0.97]
    const measured = subjectOf(parseReport(withRepeats), 'large-fixed')
    const [quality, speed, cost] = tiles(measured.result, measured.comparison)
    assert.equal(quality.series.length, 3)
    assert.deepEqual([speed.series, cost.series], [[], []])
    target.pass_rate.per_repeat = [0.9, null, 0.97]
    const gap = subjectOf(parseReport(withRepeats), 'large-fixed')
    assert.equal(tiles(gap.result, gap.comparison)[0].series.length, 0)
    assert.equal(tiles(gap.result, gap.comparison)[0].pill?.tone, 'good')
  })

  it('sets the accepted pass rate from the reference setup and the allowed drop', () => {
    const rows = report()
    const reference = subjectOf(rows, 'large-fixed').referenceResult
    assert.deepEqual(passRateLimit(rows, reference), {
      value: 0.84,
      label: 'Lowest accepted',
    })
    assert.equal(passRateLimit(rows, null), null)
    rows.thresholds = null
    assert.equal(passRateLimit(rows, reference), null)
  })

  it('keeps reply time figures as measured, with a gap left as a gap', () => {
    const subject = subjectOf(report(), 'large-fixed')
    const rows = latencyRows(subject.result, subject.referenceResult)
    assert.deepEqual(
      rows.map((row) => row.key),
      ['first', 'typical', 'slow'],
    )
    assert.equal(rows[1].value, subject.result?.latency_s?.p50)
    assert.equal(rows[1].reference, subject.referenceResult?.latency_s?.p50)
    for (const row of latencyRows(null, null)) {
      assert.equal(row.value, null)
      assert.equal(row.reference, null)
    }
  })

  it('shows the models that answered only when the report has router picks', () => {
    const rows = report()
    const picks = modelSegments(subjectOf(rows, 'router-balanced').result)
    assert.equal(
      picks.reduce((sum, item) => sum + item.value, 0),
      58 + 38 + 24,
    )
    assert.equal(picks[0].label, 'gpt-5-mini')
    assert.deepEqual(modelSegments(subjectOf(rows, 'large-fixed').result), [])
  })

  it('says which model answered a Quick Check, counting a mix and what was not reported', () => {
    const measured = (latencies: (number | null)[]) =>
      latencies.map((latency_s, index) => ({
        case_id: `your-question-${index + 1}`,
        category: 'Answer present',
        repeat: 1,
        latency_s,
        input_tokens: null,
        output_tokens: null,
        cost_usd: null,
      }))
    type Result = Parameters<typeof answeredBy>[1]
    const result = (
      picks: Record<string, number> | null,
      latencies: (number | null)[],
    ) =>
      ({
        config_id: 'foundry-quick-check',
        router_picks: picks,
        case_measurements: measured(latencies),
      }) as unknown as Result
    const provenance = (models: string[]) => ({
      provenance: {
        built_with_commit: null,
        built_with_dirty_tree: null,
        model_revision: null,
        models_reported: models.length ? { 'foundry-quick-check': models } : {},
        runner: null,
      },
    })
    // A router that picked two models and one reply that named none; the blocked question had no reply.
    assert.equal(
      answeredBy(
        provenance(['gpt-5-mini', 'gpt-5.4-nano']),
        result({ 'gpt-5.4-nano': 1, 'gpt-5-mini': 2 }, [1, 2, 3, 4, null]),
      ),
      'gpt-5-mini (2 of 4), gpt-5.4-nano (1 of 4), not reported (1 of 4)',
    )
    assert.equal(
      answeredBy(
        provenance(['gpt-5-mini']),
        result({ 'gpt-5-mini': 3 }, [1, 2, 3]),
      ),
      'gpt-5-mini (3 of 3)',
    )
    // A fixed model lists the reported name; nothing reported is said, never guessed.
    assert.equal(
      answeredBy(provenance(['gpt-4.1-mini']), result(null, [1, 2])),
      'gpt-4.1-mini',
    )
    assert.equal(answeredBy(provenance([]), result(null, [1])), 'Not reported')
    assert.equal(
      answeredBy({ provenance: null }, result(null, [1])),
      'Not reported',
    )
    assert.equal(
      answeredBy(provenance(['gpt-4.1-mini']), result(null, [null])),
      null,
    )
  })

  it('reads reliability from the report and never shows a missing time as 0', () => {
    const parsed = report()
    const base = parsed.results[0]
    // Reports made before reliability was recorded show no panel at all.
    assert.equal(reliabilityRows({ ...base, reliability: undefined }), null)
    const rows = (changes: Record<string, unknown>) =>
      Object.fromEntries(
        (
          reliabilityRows({
            ...base,
            reliability: {
              attempts: 4,
              errors: 1,
              error_rate: 0.25,
              timeouts: 1,
              timeout_rate: 0.25,
              retried: 1,
              retry_rate: 0.25,
              retries: 3,
            },
            ...changes,
          } as typeof base) ?? []
        ).map((row) => [row.key, row]),
      )
    const replies = (latencies: (number | null)[]) =>
      latencies.map((latency_s, index) => ({
        case_id: `c${index}`,
        category: 'x',
        repeat: 1,
        latency_s,
        input_tokens: null,
        output_tokens: null,
        cost_usd: null,
      }))
    const unstreamed = rows({
      case_measurements: replies([2, 3]),
      latency_s: {
        p50: 2,
        p95: 3,
        first_reply_p50: null,
        first_reply_measured: 0,
      },
      case_agreement: null,
      cost_per_successful_task_usd: null,
      outcome_counts: { ...base.outcome_counts, passed: 0 },
    })
    assert.equal(unstreamed.errors.value, '1 of 4')
    assert.equal(unstreamed.errors.tone, 'watch')
    assert.equal(unstreamed.retries.value, '1 of 4 (3 retries)')
    assert.equal(unstreamed.first.value, null)
    assert.match(unstreamed.first.detail, /^These replies were not streamed/)
    assert.equal(unstreamed.agreement.value, null)
    assert.match(unstreamed.agreement.detail, /Run two or more repeats/)
    assert.match(unstreamed.success.detail, /No answer passed/)
    const unanswered = rows({
      latency_s: { p50: null, p95: null, first_reply_p50: null },
      case_measurements: replies([null]),
    })
    assert.equal(unanswered.first.value, null)
    assert.equal(
      unanswered.first.detail,
      'No reply came back, so there was nothing to time.',
    )

    const streamed = rows({
      latency_s: {
        p50: 2,
        p95: 3,
        first_reply_p50: 0.42,
        first_reply_measured: 2,
      },
      case_measurements: replies([1, 2, 3]),
      case_agreement: { cases: 4, agreeing: 3, rate: 0.75 },
      cost_per_successful_task_usd: 0.0012,
    })
    assert.equal(streamed.first.value, '0.4 s')
    assert.match(
      streamed.first.detail,
      /measured on 2 of 3 replies\. The rest were not streamed\./,
    )
    assert.equal(streamed.agreement.value, '3 of 4')
    assert.equal(streamed.agreement.tone, 'watch')
    assert.equal(streamed.success.value, '$0.0012')

    // Retries sent for the question a busy stop ended are named, never hidden.
    const stopped = rows({
      reliability: {
        attempts: 1,
        errors: 0,
        error_rate: 0,
        timeouts: 0,
        timeout_rate: 0,
        retried: 0,
        retry_rate: 0,
        retries: 3,
        retries_before_stop: 3,
      },
    })
    assert.equal(stopped.retries.value, '0 of 1 (3 retries)')
    assert.equal(stopped.retries.tone, 'watch')
    assert.match(
      stopped.retries.detail,
      /^No answered question had to be sent again\. 3 of the retries went to the question the run stopped on/,
    )
  })

  it('parses reliability and drops a block whose counts are not whole', () => {
    const fresh = structuredClone(raw)
    Object.assign(fresh.results[0], {
      reliability: {
        attempts: 2,
        errors: 0,
        error_rate: 0,
        timeouts: 0,
        timeout_rate: 0,
        retried: 1,
        retry_rate: 0.5,
        retries: 1,
      },
      case_agreement: { cases: 2, agreeing: 2, rate: 1 },
      cost_per_successful_task_usd: 0.002,
    })
    const parsed = parseReport(fresh).results[0]
    assert.equal(parsed.reliability?.retry_rate, 0.5)
    assert.equal(parsed.reliability?.retries_before_stop, undefined)
    fresh.results[0].reliability.retries_before_stop = 1
    assert.equal(
      parseReport(fresh).results[0].reliability?.retries_before_stop,
      1,
    )
    // More retries before the stop than retries in all is not a count to show.
    fresh.results[0].reliability.retries_before_stop = 2
    assert.equal(
      parseReport(fresh).results[0].reliability?.retries_before_stop,
      undefined,
    )
    delete fresh.results[0].reliability.retries_before_stop
    assert.deepEqual(parsed.case_agreement, { cases: 2, agreeing: 2, rate: 1 })
    assert.equal(parsed.cost_per_successful_task_usd, 0.002)
    fresh.results[0].reliability.errors = 0.5
    assert.equal(parseReport(fresh).results[0].reliability, null)
  })

  it('names each verdict in neutral words', () => {
    const parts = verdictSegments({
      ok: 2,
      improvement: 1,
      inconclusive: 0,
      regression: 1,
    })
    assert.deepEqual(
      parts.map((part) => part.label),
      ['within limits', 'improved', 'unclear', 'past a limit'],
    )
    assert.equal(parts[3].tone, 'red')
  })

  it('lists every setup once with the reference marked', () => {
    const rows = setupRows(report())
    assert.equal(rows.length, 5)
    assert.deepEqual(
      rows.filter((row) => row.reference).map((row) => row.id),
      ['baseline-mini'],
    )
    assert.ok(rows.every((row) => row.passRate === null || row.passRate > 0))
  })
})

describe('where a headline number comes from', () => {
  it('separates measured, estimated, missing and copied numbers', () => {
    assert.equal(metricBasis('quality', 0, 'live_measured').status, 'measured')
    assert.equal(metricBasis('cost', 1.2, 'live_measured').status, 'estimated')
    // A missing value stays missing, even in a report whose numbers are made up.
    assert.equal(
      metricBasis('speed', null, 'illustrative').status,
      'unavailable',
    )
    const copied = metricBasis('cost', 1.2, 'transcribed')
    assert.equal(copied.status, 'unverified')
    assert.match(copied.reason, /copied from a summary/)
  })
})
