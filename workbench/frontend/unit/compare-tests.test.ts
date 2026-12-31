import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import {
  deltaRows,
  parseCompareResponse,
  setupMetrics,
} from '../src/benchmarks/compare/compare-model.ts'
import {
  attemptAt,
  changeCounts,
  compareTests,
  conclusion,
  filterTests,
  fitFilters,
  missedChecks,
  noFilters,
  repeatsOf,
  sortTests,
  tellingRepeat,
} from '../src/benchmarks/compare/compare-tests.ts'
import type { Verdict } from '../src/experiments.ts'

const fixture = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/comparisons.json', import.meta.url),
    'utf8',
  ),
)
const V1 = 'lab-run-support-v1'
const V2 = 'lab-run-support-v2'

type Saved = {
  case_id: string
  repeat: number
  outcome?: string
  passed?: boolean
  [key: string]: unknown
}

function matched(change?: (results: Record<string, never>[]) => void) {
  const data = structuredClone(fixture.matched)
  change?.(data.report.results)
  const parsed = parseCompareResponse(data)
  assert.equal(parsed.status, 'matched')
  return parsed as Extract<typeof parsed, { status: 'matched' }>
}
const testsOf = (response: ReturnType<typeof matched>) =>
  compareTests(response.report, V1, V2)
const failed = (result: unknown) =>
  (result as { failed_cases: Saved[] }).failed_cases
const measured = (result: unknown) =>
  (result as { case_measurements: Saved[] }).case_measurements

describe('compared tests', () => {
  it('keeps historical costs but removes unlike prices from rankings and the headline', () => {
    const raw = structuredClone(fixture.matched)
    const comparison = raw.report.comparisons[0]
    raw.report.results[1].price_table = null
    comparison.cost_comparison = {
      status: 'unavailable',
      reason: 'Cost not compared: a price list is missing.',
    }
    const response = parseCompareResponse(raw)
    assert.ok(response.status === 'matched')
    const [baseline, candidate] = setupMetrics(response.report)
    assert.equal(candidate.costPer100, 0.09)
    assert.match(candidate.priceBasis, /Price source not recorded/)
    const [delta] = deltaRows(response.report, response.paired)
    assert.equal(delta.cost, null)
    assert.match(
      conclusion(delta, baseline, candidate).detail,
      /Cost not compared/,
    )
    const [test] = testsOf(response).rows
    assert.equal(test.baseline.cost, null)
    assert.equal(test.compared.cost, null)
    assert.equal(test.compared.attempts[0].cell.measurement?.cost_usd, null)
    assert.ok(test.compared.time)
    assert.ok(response.report.results[1].case_measurements?.[0].cost_usd)
  })

  it('calls a test worse or better only on a clean break', () => {
    const { rows, missing } = testsOf(matched())
    assert.equal(missing, 0)
    assert.deepEqual(
      rows.map((row) => [row.caseId, row.change]),
      [
        ['case-1', 'worse'],
        ['case-3', 'unchanged'],
        ['case-5', 'better'],
        ['case-2', 'unchanged'],
        ['case-4', 'unchanged'],
        ['case-6', 'unchanged'],
      ],
    )
    assert.deepEqual(changeCounts(rows), {
      worse: 1,
      better: 1,
      unchanged: 4,
      unclear: 0,
    })
  })

  it('leaves request errors out and never opens one as the evidence for a change', () => {
    const { rows } = testsOf(
      matched((results) => {
        for (const item of failed(results[1]))
          if (item.case_id === 'case-1' && item.repeat === 1)
            item.outcome = 'error_timeout'
      }),
    )
    const row = rows.find((item) => item.caseId === 'case-1')!
    assert.equal(row.change, 'worse')
    assert.deepEqual([row.compared.scored, row.compared.errors], [2, 1])
    const repeat = tellingRepeat(row)
    assert.equal(attemptAt(row.compared, repeat)?.cell.outcome, 'failed_check')
  })

  it('calls a test with nothing but errors, or a partial pass, unclear or mixed', () => {
    const { rows } = testsOf(
      matched((results) => {
        const list = failed(results[1])
        for (const item of list)
          if (item.case_id === 'case-1') item.outcome = 'error_timeout'
        list.push({
          ...list[0],
          case_id: 'case-3',
          repeat: 1,
          outcome: 'failed_check',
        })
        for (const item of measured(results[1]))
          if (item.case_id === 'case-3' && item.repeat === 1)
            item.passed = false
      }),
    )
    const by = (id: string) => rows.find((row) => row.caseId === id)!
    assert.equal(by('case-1').change, 'unclear')
    assert.match(by('case-1').reason!, /no scored attempt/)
    assert.equal(by('case-3').compared.state, 'mixed')
    assert.equal(by('case-3').change, 'unclear')
    assert.match(by('case-3').reason!, /chance/)
  })

  it('gives no average cost when an answered attempt has none, and sorts it last both ways', () => {
    const { rows } = testsOf(
      matched((results) => {
        const item = measured(results[1]).find(
          (item) => item.case_id === 'case-3' && item.repeat === 2,
        )!
        item.cost_usd = null
      }),
    )
    const row = rows.find((item) => item.caseId === 'case-3')!
    assert.equal(row.compared.cost, null)
    assert.notEqual(row.baseline.cost, null)
    for (const descending of [true, false])
      assert.equal(
        sortTests(rows, { by: 'compared-cost', descending }).at(-1)?.caseId,
        'case-3',
      )
    const times = sortTests(rows, {
      by: 'compared-time',
      descending: true,
    }).map((item) => item.compared.time!)
    assert.deepEqual(
      times,
      [...times].sort((a, b) => b - a),
    )
  })

  it('gives no average cost when an attempt was not recorded', () => {
    const { rows } = testsOf(
      matched((results) => {
        const result = results[1] as unknown as { case_measurements: Saved[] }
        result.case_measurements = result.case_measurements.filter(
          (item) => !(item.case_id === 'case-3' && item.repeat === 2),
        )
      }),
    )
    const row = rows.find((item) => item.caseId === 'case-3')!
    assert.equal(row.compared.cost, null)
    assert.equal(row.change, 'unclear')
    // The empty cell that stands for the missing repeat is not an attempt.
    assert.equal(attemptAt(row.compared, 2), null)
    assert.notEqual(attemptAt(row.compared, 1), null)
  })

  it('infers no passes for an older report whose failure list is short', () => {
    const older = (dropFailure: boolean) =>
      testsOf(
        matched((results) => {
          const result = results[1] as unknown as {
            case_measurements: Saved[]
            failed_cases: Saved[]
          }
          for (const item of result.case_measurements) delete item.passed
          if (dropFailure)
            result.failed_cases = result.failed_cases.filter(
              (item) => item.repeat !== 2,
            )
        }),
      ).rows
    assert.equal(changeCounts(older(false)).unclear, 0)
    const rows = older(true)
    assert.equal(changeCounts(rows).better, 0)
    assert.ok(rows.every((row) => row.compared.passed === 0))
  })

  it('sorts by test name in number order both ways', () => {
    const { rows } = testsOf(matched())
    const names = (descending: boolean) =>
      sortTests(rows, { by: 'test', descending }).map((row) => row.caseId)
    const ordered = [1, 2, 3, 4, 5, 6].map((id) => `case-${id}`)
    assert.deepEqual(names(false), ordered)
    assert.deepEqual(names(true), ordered.reverse())
  })

  it('drops a filter the tests on screen don’t have', () => {
    const { rows } = testsOf(matched())
    const wanted = {
      change: 'worse',
      category: rows[0].category,
      check: 'answer_present',
      missedBy: 'compared',
    } as const
    assert.deepEqual(fitFilters(wanted, rows), { ...wanted, check: null })
    assert.equal(
      fitFilters({ ...noFilters, category: 'gone' }, rows).category,
      null,
    )
  })

  it('makes every count equal the tests its filter shows', () => {
    const { rows } = testsOf(
      matched((results) => {
        for (const item of measured(results[1]))
          if (item.case_id === 'case-1')
            item.checks = [
              { check: 'must_include', passed: false },
              { check: 'answer_present', passed: true },
            ]
      }),
    )
    const checks = missedChecks(rows)
    assert.ok(checks.some(({ check }) => check === 'must_include'))
    assert.ok(!checks.some(({ check }) => check === 'answer_present'))
    for (const item of checks)
      for (const missedBy of ['baseline', 'compared'] as const)
        assert.equal(
          filterTests(rows, { ...noFilters, check: item.check, missedBy })
            .length,
          item[missedBy],
        )
    assert.deepEqual(
      filterTests(rows, {
        ...noFilters,
        change: 'worse',
        check: 'must_include',
      }).map((row) => row.caseId),
      ['case-1'],
    )
  })

  it('keeps a repeat only one run recorded without borrowing another attempt', () => {
    const { rows } = testsOf(
      matched((results) => {
        const result = results[0] as unknown as {
          case_measurements: Saved[]
          failed_cases: Saved[]
          repeats: number
        }
        result.repeats = 2
        result.case_measurements = result.case_measurements.filter(
          (item) => item.repeat < 3,
        )
        result.failed_cases = result.failed_cases.filter(
          (item) => item.repeat < 3,
        )
      }),
    )
    const row = rows.find((item) => item.caseId === 'case-2')!
    assert.deepEqual(repeatsOf(row), [1, 2, 3])
    assert.equal(attemptAt(row.baseline, 3), null)
    assert.equal(attemptAt(row.compared, 3)?.cell.outcome, 'passed')
  })

  it('says only what the verdict says, and never names a winner', () => {
    const response = matched()
    const [baseline, compared] = setupMetrics(response.report)
    const [delta] = deltaRows(response.report, response.paired)
    const title = (verdict: Verdict) => {
      const { name, rest } = conclusion(
        { ...delta, verdict },
        baseline,
        compared,
      )
      return name + rest
    }
    assert.match(title('improvement'), /v2 shows an improvement over .*v1\./)
    assert.match(title('regression'), /v2 shows a regression against .*v1\./)
    assert.match(title('ok'), /v2 stays within the limits against .*v1\./)
    assert.match(title('inconclusive'), /v2 against .*v1: inconclusive\./)
    assert.match(
      conclusion(delta, baseline, { ...compared, costPer100: null }).detail,
      /Cost was not measured for both runs/,
    )
  })
})
