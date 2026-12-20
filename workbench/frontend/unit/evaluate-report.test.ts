import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import { parseReport, type ReportSummary } from '../src/experiments.ts'
import {
  agentName,
  caseOutcomes,
  confidenceFor,
  isBlockedReason,
  kindRows,
  listReadiness,
  readinessFor,
  readinessLabels,
  runsSentence,
  subjectOf,
  summaryOrigin,
  tiles,
} from '../src/evaluate-report/report-model.ts'

const raw = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/experiment-report.json', import.meta.url),
    'utf8',
  ),
)
const report = () => parseReport(structuredClone(raw))

describe('readiness', () => {
  it('only restates the report verdict in plain words', () => {
    assert.equal(readinessFor('ok'), 'ready')
    assert.equal(readinessFor('improvement'), 'ready')
    assert.equal(readinessFor('inconclusive'), 'attention')
    assert.equal(readinessFor('regression'), 'not-ready')
    assert.equal(readinessFor(null), 'not-assessed')
    assert.equal(readinessLabels['not-ready'], 'Not ready')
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

  it('reads the origin only when the list gives a known one', () => {
    const item = (origin: unknown) =>
      ({ id: 'a', origin }) as unknown as ReportSummary
    assert.equal(summaryOrigin(item('lab')), 'lab')
    assert.equal(summaryOrigin(item('reference')), 'reference')
    assert.equal(summaryOrigin(item('other')), null)
    assert.equal(summaryOrigin(item(undefined)), null)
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
    assert.equal(runsSentence(rows[0], 3), 'Failed in 2 of 3 runs')
    assert.equal(
      runsSentence(rows[1], 3),
      'Failed in 1 of 3 runs; blocked in 1 of 3 runs',
    )
    assert.equal(runsSentence(rows[2], 0), 'Blocked in 1 run')
  })
})

describe('confidence', () => {
  it('counts runs and calls a sample small only below the report minimums', () => {
    const subject = subjectOf(report(), 'large-fixed')
    const enough = confidenceFor(report(), subject.result)
    assert.equal(enough.runs, enough.cases * enough.repeats)
    assert.equal(enough.small, false)
    assert.match(enough.badge, /^[\d,]+ runs$/)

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
})
