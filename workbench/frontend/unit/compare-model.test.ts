import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import {
  caseFlips,
  compareNextStep,
  costPerSuccess,
  deltaRows,
  latestTrackedRun,
  parseCompareResponse,
  parseCompareRuns,
  setupMetrics,
  testSetGroups,
  testSetName,
  testSetNamesFrom,
} from '../src/benchmarks/compare/compare-model.ts'
import { confidenceFor } from '../src/evaluate-report/report-model.ts'
import { resultFor } from '../src/experiments.ts'

// Written by workbench/tests/test_experiment_compare.py from the real comparison route.
const fixture = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/comparisons.json', import.meta.url),
    'utf8',
  ),
)
const matched = (name: string) => {
  const parsed = parseCompareResponse(structuredClone(fixture[name]))
  assert.equal(parsed.status, 'matched')
  return parsed
}

describe('compare picker', () => {
  it('skips partial and unknown runs when tracking a baseline', () => {
    const runs = parseCompareRuns(fixture.runs).map((run) =>
      run.id === 'lab-run-support-mini'
        ? { ...run, completion: 'partial' as const }
        : run.id === 'lab-run-support-v3'
          ? { ...run, completion: 'unknown' as const }
          : run,
    )
    const baseline = runs.find((run) => run.id === 'lab-run-support-v1')
    assert.ok(baseline)
    assert.equal(latestTrackedRun(baseline, runs)?.id, 'lab-run-support-v2')
  })

  it('groups runs by test set and fingerprint and keeps unavailable runs out', () => {
    const runs = parseCompareRuns(fixture.runs)
    const groups = testSetGroups(runs)
    assert.deepEqual(
      groups.map((group) => [group.datasetId, group.runs.length]),
      [
        ['lab-library-support-agent', 4],
        ['lab-library-sales-agent', 1],
      ],
    )
    assert.deepEqual(
      groups[0].runs.map((run) => run.id),
      [
        'lab-run-support-mini',
        'lab-run-support-v3',
        'lab-run-support-v2',
        'lab-run-support-v1',
      ],
    )
    const custom = runs.find((run) => run.id === 'lab-run-custom')
    assert.match(custom?.unavailable ?? '', /Custom questions are not stored/)
  })

  it('keeps runs with the same name but another fingerprint apart', () => {
    const runs = parseCompareRuns(fixture.runs)
    const changed = runs.map((run) =>
      run.id === 'lab-run-support-v1' ? { ...run, fingerprint: 'other' } : run,
    )
    assert.equal(
      testSetGroups(changed).filter(
        (group) => group.datasetId === 'lab-library-support-agent',
      ).length,
      2,
    )
  })

  it('refuses a response it cannot read', () => {
    assert.throws(() => parseCompareRuns({}))
    assert.throws(() => parseCompareResponse({ status: 'other' }))
  })

  it('names test sets for people instead of showing raw ids', () => {
    const suite = `suite-${'e2c9c4c0'.repeat(4)}`
    const names = testSetNamesFrom(
      { suites: [{ id: suite, name: 'Document intake sample' }] },
      { templates: [{ id: 'document-intake', label: 'Document Assistant' }] },
    )
    assert.equal(
      testSetName(`${suite}-v1`, names),
      'Document intake sample · version 1',
    )
    assert.equal(
      testSetName('lab-standard-document-intake', names),
      'Standard checks · Document Assistant',
    )
    const unnamed = testSetNamesFrom(null, 'not a catalog')
    assert.equal(
      testSetName(`${suite}-v12`, unnamed),
      'Saved suite e2c9c4c0 · version 12',
    )
    assert.equal(
      testSetName('lab-standard-customer-support', unnamed),
      'Standard checks · Customer support',
    )
    assert.equal(
      testSetName('a-very-long-imported-dataset-identifier', unnamed),
      'a-very-long-imported-dat…',
    )
  })
})

describe('compare results', () => {
  it('derives each run’s numbers from the scorecard’s own functions', () => {
    const { report } = matched('matched')
    const rows = setupMetrics(report)
    assert.deepEqual(
      rows.map((row) => [row.id, row.baseline]),
      [
        ['lab-run-support-v1', true],
        ['lab-run-support-v2', false],
      ],
    )
    for (const row of rows) {
      const result = resultFor(report, row.id)
      assert.equal(row.passRate, result?.pass_rate?.mean)
      assert.equal(row.p95, result?.latency_s?.p95)
      const confidence = confidenceFor(report, result)
      assert.equal(row.scored, confidence.runs)
      assert.ok(row.interval)
      assert.ok(
        confidence.lines.some((line) =>
          line.includes(`${row.passes} of ${row.scored} runs passed`),
        ),
      )
    }
  })

  it('leaves request errors out of the pass-rate denominator', () => {
    const data = structuredClone(fixture.matched)
    const result = data.report.results[1]
    result.outcome_counts = {
      ...result.outcome_counts,
      passed: result.outcome_counts.passed - 3,
      error_timeout: 3,
    }
    const { report } = parseCompareResponse(data) as ReturnType<typeof matched>
    const row = setupMetrics(report)[1]
    assert.equal(row.errored, 3)
    assert.equal(row.scored, 15)
  })

  it('works out cost per passed task from answered conversations', () => {
    assert.deepEqual(
      costPerSuccess(0.1, { passed: 3, failed_check: 1, error_timeout: 2 }),
      { value: (0.001 * 4) / 3, noPasses: false },
    )
    assert.deepEqual(costPerSuccess(0.1, { passed: 0, failed_check: 2 }), {
      value: null,
      noPasses: true,
    })
    assert.deepEqual(costPerSuccess(null, { passed: 2 }), {
      value: null,
      noPasses: false,
    })
  })

  it('uses the recorded cost per passed task and rebuilds it only for older reports', () => {
    const data = structuredClone(fixture.matched)
    const [first, second] = data.report.results
    first.cost_per_successful_task_usd = 0.0042
    second.cost_per_successful_task_usd = null
    const { report } = parseCompareResponse(data) as ReturnType<typeof matched>
    const [baseline, candidate] = setupMetrics(report)
    assert.equal(baseline.costPerSuccess, 0.0042)
    assert.equal(candidate.costPerSuccess, null)
    const legacy = structuredClone(fixture.matched)
    delete legacy.report.results[0].cost_per_successful_task_usd
    const old = parseCompareResponse(legacy) as ReturnType<typeof matched>
    const result = legacy.report.results[0]
    const counts = result.outcome_counts
    assert.equal(
      setupMetrics(old.report)[0].costPerSuccess,
      ((result.cost_per_100_conversations_usd / 100) *
        (counts.passed + counts.failed_check)) /
        counts.passed,
    )
  })

  it('takes verdicts from the server and never names a winner', () => {
    const three = matched('three')
    const rows = deltaRows(three.report, three.paired)
    assert.deepEqual(
      rows.map((row) => [row.id, row.verdict]),
      [
        ['lab-run-support-v2', 'ok'],
        ['lab-run-support-v3', 'regression'],
      ],
    )
    assert.equal(rows[0].verdictLabel, 'Within limits')
    assert.equal(rows[0].paired?.adjustedFor, 2)
    assert.match(
      compareNextStep(rows, 'v1'),
      /^Support agent v3 shows a regression/,
    )
    const ok = deltaRows(matched('matched').report, {})
    assert.match(compareNextStep(ok, 'v1'), /not proof that one is better/)
    const unsure = matched('inconclusive')
    assert.match(
      compareNextStep(deltaRows(unsure.report, unsure.paired), 'v1'),
      /^No verdict yet/,
    )
  })

  it('shows unmeasured evidence as inconclusive whatever was stored', () => {
    const { report, paired } = matched('matched')
    const rows = deltaRows(
      { ...report, evidence_class: 'illustrative' },
      paired,
    )
    assert.equal(rows[0].verdict, 'inconclusive')
  })

  it('lists the cases that flipped between the baseline and a run', () => {
    const { report } = matched('matched')
    const { flips, unclear } = caseFlips(
      report,
      'lab-run-support-v1',
      'lab-run-support-v2',
    )
    assert.deepEqual(
      flips.map((flip) => [flip.row.caseId, flip.kind]),
      [
        ['case-1', 'regressed'],
        ['case-5', 'fixed'],
      ],
    )
    assert.equal(unclear, 0)
    const regressed = flips[0]
    assert.equal(
      regressed.row.cells[regressed.baselineColumn].outcome,
      'passed',
    )
    assert.equal(
      regressed.row.cells[regressed.candidateColumn].outcome,
      'failed_check',
    )
  })

  it('shows a scored failure, never an error, as a flip’s evidence', () => {
    const data = structuredClone(fixture.matched)
    const result = data.report.results[1]
    result.failed_cases = result.failed_cases.map(
      (item: { case_id: string; repeat: number; outcome: string }) =>
        item.case_id === 'case-1' && item.repeat === 1
          ? { ...item, outcome: 'error_timeout' }
          : item,
    )
    result.outcome_counts = {
      ...result.outcome_counts,
      failed_check: result.outcome_counts.failed_check - 1,
      error_timeout: 1,
    }
    const { report } = parseCompareResponse(data) as ReturnType<typeof matched>
    const flip = caseFlips(
      report,
      'lab-run-support-v1',
      'lab-run-support-v2',
    ).flips.find((item) => item.row.caseId === 'case-1')
    assert.equal(flip?.kind, 'regressed')
    assert.equal(flip?.row.cells[flip.candidateColumn].outcome, 'failed_check')
  })

  it('counts cases with only errors apart instead of calling them flips', () => {
    const data = structuredClone(fixture.inconclusive)
    const result = data.report.results[1]
    result.failed_cases = result.failed_cases.map(
      (item: { case_id: string; outcome: string }) =>
        item.case_id === 'case-1'
          ? { ...item, outcome: 'error_timeout' }
          : item,
    )
    const { report } = parseCompareResponse(data) as ReturnType<typeof matched>
    const { flips, unclear } = caseFlips(
      report,
      'lab-run-support-v1',
      'lab-run-support-mini',
    )
    assert.equal(unclear, 1)
    assert.ok(!flips.some((flip) => flip.row.caseId === 'case-1'))
  })

  it('reads a mismatch with its reasons and no report', () => {
    const parsed = parseCompareResponse(fixture.mismatch)
    assert.equal(parsed.status, 'mismatch')
    assert.ok(parsed.status === 'mismatch' && parsed.reasons.length === 1)
    assert.match(
      parsed.status === 'mismatch' ? parsed.reasons[0] : '',
      /different test sets/,
    )
  })
})
