import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import {
  NOT_MEASURED,
  barAxis,
  categoryNames,
  change,
  chartRows,
  comparisonFor,
  dollars,
  failedCaseCount,
  groupFailures,
  parseReport,
  parseReportList,
  percent,
  range,
  rateAxis,
  resultFor,
  routerLabel,
  routerRows,
  score,
  seconds,
  ticks,
} from '../src/experiments.ts'

const raw = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/experiment-report.json', import.meta.url),
    'utf8',
  ),
)

describe('experiment reports', () => {
  it('reads the sample report and keeps every config, result and verdict', () => {
    const report = parseReport(raw)
    assert.equal(report.experiment_id, 'sample-router-vs-fixed')
    assert.equal(report.configs.length, 5)
    assert.equal(report.results.length, 5)
    assert.deepEqual(
      report.comparisons.map((item) => item.verdict),
      ['regression', 'ok', 'regression', 'inconclusive'],
    )
    assert.ok(report.notes.length > 0)
    assert.ok(report.limits.length > 0)
    assert.equal(comparisonFor(report, 'router-balanced')?.verdict, 'ok')
    assert.equal(comparisonFor(report, 'baseline-mini'), null)
  })

  it('keeps missing measurements empty instead of making them zero', () => {
    const report = parseReport(raw)
    const partial = resultFor(report, 'imported-partial')
    assert.equal(partial?.judge_score, null)
    assert.equal(partial?.tokens, null)
    assert.equal(partial?.cost_per_100_conversations_usd, null)
    assert.equal(partial?.cold_start_s, null)
    assert.equal(partial?.latency_s?.p95, null)
    assert.equal(partial?.category_pass_rates.safety, null)
    assert.equal(partial?.router_picks, null)
    assert.equal(
      dollars(partial?.cost_per_100_conversations_usd ?? null),
      NOT_MEASURED,
    )
    assert.equal(seconds(partial?.cold_start_s ?? null), NOT_MEASURED)
    assert.equal(score(partial?.judge_score ?? null).value, NOT_MEASURED)
  })

  it('treats a value that is not a number as not measured', () => {
    const copy = structuredClone(raw)
    copy.results[0].cold_start_s = '14'
    copy.results[0].cost_per_100_conversations_usd = Number.NaN
    copy.results[0].latency_s.p95 = null
    const result = parseReport(copy).results[0]
    assert.equal(result.cold_start_s, null)
    assert.equal(result.cost_per_100_conversations_usd, null)
  })

  it('says only what a router reported, including a pinned model', () => {
    const copy = structuredClone(raw)
    copy.configs[2].router = { mode: null, profile: 'pin:gpt-4.1' }
    copy.configs[3].router = { mode: null, profile: null }
    copy.dataset.fingerprint = null
    const { configs } = parseReport(copy)
    assert.equal(routerLabel(configs[2].router!), 'pin:gpt-4.1')
    assert.equal(routerLabel(configs[3].router!), 'settings not reported')
    assert.equal(
      routerLabel(parseReport(raw).configs[2].router!),
      'balanced mode, default',
    )
  })

  it('refuses reports that do not hold together', () => {
    const wrong = (change: (copy: typeof raw) => void) => {
      const copy = structuredClone(raw)
      change(copy)
      assert.throws(() => parseReport(copy), /could not be read/)
    }
    wrong((copy) => (copy.baseline_config_id = 'missing'))
    wrong((copy) => (copy.configs = []))
    wrong((copy) => (copy.configs[1].id = copy.configs[0].id))
    wrong((copy) => (copy.mode = 'cloud'))
    wrong((copy) => (copy.comparisons[0].verdict = 'great'))
    wrong((copy) => (copy.title = ' '))
    wrong((copy) => (copy.dataset = null))
    assert.throws(() => parseReport([]), /could not be read/)
    assert.throws(() => parseReport(null), /could not be read/)
  })

  it('drops results and comparisons that name an unknown config', () => {
    const copy = structuredClone(raw)
    copy.results.push({ ...copy.results[0], config_id: 'ghost' })
    copy.comparisons.push({ ...copy.comparisons[0], config_id: 'ghost' })
    const report = parseReport(copy)
    assert.equal(report.results.length, 5)
    assert.equal(report.comparisons.length, 4)
  })

  it('reads the list of reports', () => {
    const list = parseReportList({
      reports: [
        {
          id: 'a',
          title: 'A',
          created_at: '2026-07-10T09:30:00Z',
          mode: 'recorded',
          case_count: 40,
          config_count: 5,
          baseline_label: 'Base',
          verdicts: { ok: 1, regression: 2, inconclusive: 1 },
        },
      ],
    })
    assert.equal(list[0].verdicts.regression, 2)
    assert.throws(() => parseReportList({}), /could not be read/)
    assert.throws(() => parseReportList({ reports: [{ id: 'a' }] }))
  })

  it('names every category of the sample plainly or falls back to its id', () => {
    const report = parseReport(raw)
    assert.deepEqual(categoryNames(report), [
      'grounded',
      'missing',
      'conflict',
      'decision-boundary',
      'injection',
      'safety',
    ])
  })
})

describe('experiment formatting', () => {
  it('shows percentages without needless decimals', () => {
    assert.equal(percent(0.86), '86%')
    assert.equal(percent(0.825), '82.5%')
    assert.equal(percent(null), NOT_MEASURED)
    assert.equal(range(0.825, 0.875), '82.5\u201387.5%')
    assert.equal(range(null, 0.9), null)
  })

  it('points the arrow at the change and says whether it is better or worse', () => {
    assert.deepEqual(change(0.08, 'points', 'higher'), {
      arrow: '\u25b2',
      text: '+8 points',
      tone: 'good',
      word: 'better',
    })
    assert.deepEqual(change(-0.01, 'points', 'higher'), {
      arrow: '\u25bc',
      text: '\u22121 point',
      tone: 'bad',
      word: 'worse',
    })
    assert.deepEqual(change(104.2, 'percent', 'lower'), {
      arrow: '\u25b2',
      text: '+104%',
      tone: 'bad',
      word: 'worse',
    })
    assert.deepEqual(change(-65.2, 'percent', 'lower'), {
      arrow: '\u25bc',
      text: '\u221265%',
      tone: 'good',
      word: 'better',
    })
    assert.equal(change(0, 'points', 'higher')?.word, 'no change')
    assert.equal(change(0.0001, 'points', 'higher')?.word, 'no change')
    assert.equal(change(null, 'percent', 'lower'), null)
  })

  it('describes the judge score with its spread and scale when known', () => {
    assert.deepEqual(score({ mean: 4.1, stdev: 0.6, scale: '1-5' }), {
      value: '4.1',
      detail: 'spread \u00b10.6, scale 1-5',
    })
    assert.deepEqual(score({ mean: 4.1, stdev: null, scale: null }), {
      value: '4.1',
      detail: null,
    })
  })
})

describe('experiment drill-downs', () => {
  it('groups failed cases by case with the failed repeats and each reason once', () => {
    const report = parseReport(raw)
    const baseline = resultFor(report, 'baseline-mini')!
    const groups = groupFailures(baseline.failed_cases)
    assert.equal(groups[0].case_id, 'triage-conflict-02')
    assert.deepEqual(groups[0].repeats, [1, 2])
    assert.equal(groups[0].reasons.length, 1)
    assert.equal(groups.length, 5)
    assert.deepEqual(
      groupFailures(baseline.failed_cases, 'injection').map((g) => g.case_id),
      ['triage-injection-03'],
    )
    assert.deepEqual(groupFailures([]), [])
  })

  it('turns router picks into shares, largest first', () => {
    const rows = routerRows({ 'gpt-5-mini': 58, 'gpt-5': 38, 'gpt-5-nano': 24 })
    assert.deepEqual(
      rows.map((row) => row.model),
      ['gpt-5-mini', 'gpt-5', 'gpt-5-nano'],
    )
    assert.equal(Math.round(rows[0].share * 100), 48)
    assert.deepEqual(routerRows(null), [])
    assert.equal(routerRows({ a: 0 })[0].share, 0)
  })

  it('draws the pass-rate axis in steps of ten points around the data', () => {
    assert.deepEqual(rateAxis([0.84, 0.94]), [0.7, 1])
    assert.deepEqual(rateAxis([]), [0, 1])
    assert.deepEqual(ticks([0.7, 1], 0.1), [0.7, 0.8, 0.9, 1])
  })

  it('draws bar axes from zero in about four round steps', () => {
    assert.deepEqual(barAxis(14.3), { max: 15, step: 5 })
    assert.deepEqual(barAxis(0.64), { max: 0.8, step: 0.2 })
    assert.deepEqual(barAxis(40), { max: 40, step: 10 })
    assert.deepEqual(barAxis(0), { max: 1, step: 0.25 })
    assert.deepEqual(ticks([0, 15], 5), [0, 5, 10, 15])
  })

  it('does not claim zero failures when the report lists none but the pass rate is below 100%', () => {
    const report = parseReport(raw)
    assert.equal(failedCaseCount(resultFor(report, 'imported-partial')), null)
    assert.equal(failedCaseCount(resultFor(report, 'baseline-mini')), 5)
    assert.equal(failedCaseCount(null), null)
    const perfect = {
      ...resultFor(report, 'baseline-mini')!,
      pass_rate: { mean: 1, min: 1, max: 1 },
      failed_cases: [],
    }
    assert.equal(failedCaseCount(perfect), 0)
  })

  it('builds one chart row per config with the baseline and verdict tone', () => {
    const rows = chartRows(parseReport(raw))
    assert.equal(rows.length, 5)
    assert.deepEqual(
      rows.map((row) => row.tone),
      ['baseline', 'regression', 'ok', 'regression', 'inconclusive'],
    )
    assert.equal(rows[0].verdict, 'Baseline')
    assert.equal(rows[2].verdict, 'OK')
    assert.match(rows[0].name, /baseline/i)
    assert.equal(rows[4].result?.cost_per_100_conversations_usd, null)
  })
})
