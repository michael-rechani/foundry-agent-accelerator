import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import {
  compareNextStep,
  completionNotes,
  otherRegressions,
  costPerSuccess,
  deltaRows,
  distinctRunNames,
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
  it('tells runs with one label apart by their recorded models and instructions', () => {
    const [base] = parseCompareRuns(fixture.runs)
    const runs = [
      { ...base, id: 'a', label: 'Support', model: 'gpt-4.1-mini' },
      { ...base, id: 'b', label: 'Support', model: 'gpt-4.1' },
      { ...base, id: 'c', label: 'Sales', model: 'gpt-4.1' },
    ]
    assert.deepEqual(
      [...distinctRunNames(runs).values()],
      ['Support · gpt-4.1-mini', 'Support · gpt-4.1', 'Sales'],
    )
    assert.deepEqual(
      [
        ...distinctRunNames([
          runs[0],
          { ...runs[1], model: 'unknown' },
        ]).values(),
      ],
      ['Support', 'Support'],
    )
    const sameModel = [
      { ...runs[0], instructionsVersion: 'sha256:12345678abcdef' },
      {
        ...runs[1],
        model: runs[0].model,
        instructionsVersion: 'sha256:abcdef12',
      },
      { ...runs[0], id: 'older', instructionsVersion: null },
    ]
    assert.deepEqual(
      [...distinctRunNames(sameModel).values()],
      [
        'Support · instructions 12345678',
        'Support · instructions abcdef12',
        'Support',
      ],
    )
  })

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

  it('keeps runs of the same test set apart when their mode or evidence differs', () => {
    const baseline = parseCompareRuns(fixture.runs).find(
      (run) => run.id === 'lab-run-support-v1',
    )
    assert.ok(baseline)
    const groups = testSetGroups([
      baseline,
      { ...baseline, id: 'imported', mode: 'imported' },
      {
        ...baseline,
        id: 'recorded-evidence',
        evidenceClass: 'recorded_from_live',
      },
    ])
    assert.equal(groups.length, 3)
  })

  it('names test sets for people instead of showing raw ids', () => {
    const suite = `suite-${'e2c9c4c0'.repeat(4)}`
    const names = testSetNamesFrom(
      { suites: [{ id: suite, name: 'Document intake sample' }] },
      { templates: [{ id: 'document-intake', label: 'Document Assistant' }] },
    )
    assert.equal(
      testSetName(`${suite}-v1`, names),
      'Document Assistant sample · version 1',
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
      testSetName('lab-safety-customer-support', unnamed),
      'Safety checks · Customer support',
    )
    assert.equal(
      testSetName('lab-safety-document-intake', names),
      'Safety checks · Document Assistant',
    )
    assert.equal(
      testSetName('lab-samples-document-intake', names),
      'Agent examples · Document Assistant',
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
          line.includes(`${row.passes} of ${row.scored} answers passed`),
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
    // The next step is about the run on screen; another run's regression is named apart from it.
    assert.match(
      compareNextStep(rows[0], 'v1'),
      /not proof that one is better.*v1 to Support agent v2/,
    )
    assert.doesNotMatch(compareNextStep(rows[0], 'v1'), /v3/)
    assert.match(
      otherRegressions(rows, rows[0].id)!,
      /Support agent v3 shows a regression/,
    )
    assert.match(compareNextStep(rows[1], 'v1'), /^Keep v1 for now/)
    assert.equal(otherRegressions(rows, rows[1].id), null)
    const unsure = matched('inconclusive')
    assert.match(
      compareNextStep(deltaRows(unsure.report, unsure.paired)[0], 'v1'),
      /^Rerun the same test set/,
    )
  })

  it('names the runs that stopped early, or that may have', () => {
    const { runs } = matched('three')
    assert.deepEqual(completionNotes(runs), [])
    const notes = completionNotes([
      runs[0],
      { ...runs[1], completion: 'partial' },
      { ...runs[2], completion: 'unknown' },
    ]).map(({ note }) => note)
    assert.match(notes[0], /v2 stopped before it finished/)
    assert.match(notes[1], /doesn’t say whether Support agent v3 finished/)
  })

  it('shows unmeasured evidence as inconclusive whatever was stored', () => {
    const { report, paired } = matched('matched')
    const rows = deltaRows(
      { ...report, evidence_class: 'illustrative' },
      paired,
    )
    assert.equal(rows[0].verdict, 'inconclusive')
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
