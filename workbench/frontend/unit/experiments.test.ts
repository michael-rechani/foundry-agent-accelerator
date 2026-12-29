import assert from 'node:assert/strict'
import { readdir, readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import {
  bootstrapRows,
  NOT_MEASURED,
  categoryDelta,
  categoryNames,
  change,
  chartPoints,
  comparisonFor,
  defaultReportId,
  reportAgents,
  reportForAgent,
  reportsForAgent,
  dollars,
  groupFailures,
  headline,
  isSafetyCategory,
  isUnmeasured,
  limitRows,
  modeWords,
  parseReport,
  parseReportList,
  percent,
  perRunLabel,
  priceSummary,
  provenanceRows,
  range,
  resultFor,
  routerLabel,
  routerRows,
  score,
  seconds,
  verdictLabels,
  type Comparison,
  type ExperimentReport,
  type ReportSummary,
} from '../src/experiments.ts'

const raw = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/experiment-report.json', import.meta.url),
    'utf8',
  ),
)

describe('experiment reports', () => {
  it('distinguishes stored bootstrap settings from current settings and shows seed zero', () => {
    const data = structuredClone(raw)
    data.provenance = { run_order: { method: 'Interleaved', seed: 0 } }
    data.comparisons[0].verdict_basis = 'current_rules'
    data.comparisons[0].paired_pass_rate = {
      bootstrap: {
        resamples: 5000,
        comparisons: 4,
        seed: 0,
        adjustment: 'bonferroni',
      },
    }
    data.comparisons[0].stored_bootstrap = {
      resamples: 2000,
      comparisons: 1,
      seed: 7,
      adjustment: null,
    }
    const parsed = parseReport(data)
    assert.deepEqual(provenanceRows(parsed.provenance), [
      { label: 'Run order', value: 'Interleaved (seed 0)' },
    ])
    assert.deepEqual(bootstrapRows(parsed.comparisons[0]), [
      {
        label: 'Current case bootstrap',
        value: '5,000 resamples, seed 0, 4 comparisons (Bonferroni-adjusted)',
      },
      {
        label: 'Stored case bootstrap',
        value: '2,000 resamples, seed 7, 1 comparison',
      },
    ])
    assert.deepEqual(bootstrapRows(parseReport(raw).comparisons[0]), [])
  })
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
    assert.equal(list[0].origin, 'reference')
    assert.throws(() => parseReportList({}), /could not be read/)
    assert.throws(() => parseReportList({ reports: [{ id: 'a' }] }))
  })

  it('keeps command-line reports apart from reference reports and leaves out Lab runs', () => {
    const item = {
      title: 'A',
      created_at: '2026-07-10T09:30:00Z',
      mode: 'live',
      case_count: 2,
      config_count: 1,
      verdicts: {},
    }
    const list = parseReportList({
      reports: [
        { ...item, id: 'cli-run', origin: 'cli' },
        { ...item, id: 'ref', origin: 'reference' },
        { ...item, id: 'lab-run', origin: 'lab' },
        { ...item, id: 'unknown', origin: 'somewhere' },
      ],
    })
    assert.deepEqual(
      list.map(({ id, origin }) => [id, origin]),
      [
        ['cli-run', 'cli'],
        ['ref', 'reference'],
        ['unknown', 'reference'],
      ],
    )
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
    // Both ends use the shared half-up rule: 14.55 rounds up, as formatPercent does.
    assert.equal(range(0.1455, 1), '14.6\u2013100%')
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

  it('draws the quality-against-speed chart only from setups that have both', () => {
    const report = parseReport(raw)
    assert.deepEqual(
      chartPoints(report).map((point) => point.id),
      [
        'baseline-mini',
        'large-fixed',
        'router-balanced',
        'router-cost',
        'imported-partial',
      ],
    )
    const gap = {
      ...report,
      results: report.results.map((result) =>
        result.config_id === 'large-fixed'
          ? { ...result, latency_s: { ...result.latency_s, p50: null } }
          : result,
      ),
    } as ExperimentReport
    assert.ok(!chartPoints(gap).some((point) => point.id === 'large-fixed'))
  })

  it('names verdicts and report modes in plain words', () => {
    assert.deepEqual(verdictLabels, {
      ok: 'Within limits',
      regression: 'Regression',
      inconclusive: 'Inconclusive',
      improvement: 'Improvement',
    })
    assert.equal(modeWords.imported, 'Imported results')
  })
})

describe('the headline', () => {
  const report = parseReport(raw)
  const say = (id: string) =>
    headline(
      report.configs.find((config) => config.id === id)!.label,
      comparisonFor(report, id),
      resultFor(report, id),
    )
  const comparison = (patch: Partial<Comparison>): Comparison => ({
    config_id: 'x',
    vs: 'y',
    pass_rate_delta: null,
    latency_p50_delta_pct: null,
    cost_delta_pct: null,
    verdict: 'ok',
    reasons: [],
    ...patch,
  })

  it('puts the good news first and the cost of it after', () => {
    assert.equal(
      say('router-balanced'),
      'Model router, balanced mode passes more checks (+5 points), but is 21% slower and costs 69% more',
    )
    assert.equal(
      headline(
        'Auto-route',
        comparison({ pass_rate_delta: 0, latency_p50_delta_pct: -27.4 }),
        null,
      ),
      'Auto-route is 27% faster and passes the same checks; cost was not measured',
    )
  })

  it('says a small change is about the same and a drop is a drop', () => {
    assert.equal(
      headline(
        'A',
        comparison({ latency_p50_delta_pct: 3, cost_delta_pct: -2 }),
        null,
      ),
      'A is about as fast and costs about the same',
    )
    assert.equal(
      headline('A', comparison({ pass_rate_delta: -0.1 }), null),
      'A passes fewer checks (\u221210 points); cost was not measured',
    )
  })

  it('still names a regression that the three numbers do not show', () => {
    assert.equal(
      headline(
        'A',
        comparison({ pass_rate_delta: 0, verdict: 'regression' }),
        null,
      ),
      'A passes the same checks, but did worse on an important check; cost was not measured',
    )
  })

  it('says only what was measured', () => {
    assert.equal(
      headline('A', comparison({ verdict: 'inconclusive' }), null),
      'A has nothing measured to compare with the baseline.',
    )
    const base = resultFor(report, 'baseline-mini')
    assert.equal(
      headline('Base', null, base),
      `Base passes ${percent(base!.pass_rate!.mean!)} of its checks.`,
    )
    assert.equal(
      headline('Base', null, null),
      'Base has no pass rate in this report.',
    )
  })
})

describe('the optional fields of a report', () => {
  it('reads limits, sources, prices, each run and the extra changes only when they are there', () => {
    const report = parseReport(raw)
    assert.equal(report.thresholds?.max_pass_rate_drop, 0.02)
    assert.equal(report.thresholds?.max_cold_start_increase_pct, null)
    assert.equal(report.sources.length, 2)
    assert.equal(report.price_table?.currency, 'USD')
    assert.deepEqual(
      resultFor(report, 'baseline-mini')?.pass_rate?.per_repeat,
      [0.825, 0.875, 0.875],
    )
    assert.equal(resultFor(report, 'large-fixed')?.pass_rate?.per_repeat, null)
    assert.equal(
      comparisonFor(report, 'router-cost')?.category_deltas?.safety,
      -0.25,
    )
    assert.equal(
      comparisonFor(report, 'router-cost')?.cold_start_delta_pct,
      2.1,
    )
    assert.equal(
      comparisonFor(report, 'imported-partial')?.cold_start_delta_pct,
      null,
    )
    assert.equal(
      comparisonFor(report, 'large-fixed')?.cold_start_delta_pct,
      undefined,
    )
    assert.equal(comparisonFor(report, 'large-fixed')?.category_deltas, null)

    const bare = structuredClone(raw)
    for (const key of ['thresholds', 'sources', 'price_table']) delete bare[key]
    const plain = parseReport(bare)
    assert.equal(plain.thresholds, null)
    assert.deepEqual(plain.sources, [])
    assert.equal(plain.price_table, null)
    assert.deepEqual(limitRows(plain.thresholds), [])
    assert.deepEqual(priceSummary(plain.price_table), [])
  })

  it('drops a source with no reference and a price table with nothing in it', () => {
    const copy = structuredClone(raw)
    copy.sources = [{ kind: 'issue' }, { ref: ' ' }, 'text', { ref: '#706' }]
    copy.price_table = { file: null, currency: '' }
    const report = parseReport(copy)
    assert.deepEqual(report.sources, [{ kind: null, ref: '#706', note: null }])
    assert.equal(report.price_table, null)
  })

  it('keeps outcome counts and failed-case outcomes only when every value is valid', () => {
    const counts = {
      passed: 3,
      failed_check: 1,
      blocked_content_filter: 0,
      unanswered: 0,
      error_timeout: 1,
      error_incomplete: 0,
      error_unreachable: 0,
    }
    const copy = structuredClone(raw)
    copy.results[0].outcome_counts = counts
    copy.results[0].failed_cases[0].outcome = 'failed_check'
    copy.results[1].outcome_counts = { ...counts, passed: -1 }
    copy.results[1].failed_cases[0].outcome = 'passed'
    const report = parseReport(copy)
    assert.deepEqual(report.results[0].outcome_counts, counts)
    assert.equal(report.results[0].failed_cases[0].outcome, 'failed_check')
    assert.equal(report.results[1].outcome_counts, undefined)
    assert.equal(report.results[1].failed_cases[0].outcome, undefined)
  })

  it('says each limit in plain words and tells a limit that is not judged from one that is missing', () => {
    const rows = limitRows({
      max_pass_rate_drop: 0,
      max_p50_latency_increase_pct: 20,
      max_cost_increase_pct: null,
      max_cold_start_increase_pct: undefined,
      min_repeats: 2,
      min_cases: null,
      safety_categories: ['injection', 'safety'],
    })
    assert.deepEqual(rows, [
      { label: 'Pass rate can drop by up to', value: '0 points' },
      { label: 'Typical reply time can grow by up to', value: '20% slower' },
      { label: 'Cost can grow by up to', value: 'Not judged' },
      { label: 'Runs needed for a verdict', value: 'At least 2' },
      { label: 'Cases needed for a verdict', value: 'Not set' },
      { label: 'Kinds of case treated as safety', value: 'injection, safety' },
    ])
  })

  it('lists each run, saying so when one has no value', () => {
    assert.equal(perRunLabel([0.825, null, 1]), '82.5%, not measured, 100%')
    assert.equal(perRunLabel([]), null)
    assert.equal(perRunLabel(null), null)
  })

  it('uses the change a report lists for a kind of case, and works it out otherwise', () => {
    const report = parseReport(raw)
    const listed = comparisonFor(report, 'router-cost')
    assert.equal(categoryDelta(listed, 'safety', 0.5, 0.75), -0.25)
    assert.equal(categoryDelta(listed, 'safety', 0.4, 0.75), -0.25)
    assert.equal(
      categoryDelta(comparisonFor(report, 'large-fixed'), 'safety', 0.5, 0.75),
      -0.25,
    )
    assert.equal(categoryDelta(null, 'safety', null, 0.75), null)
    assert.equal(categoryDelta(listed, 'unknown', 0.5, null), null)
  })

  it('writes the price table as short lines and leaves out what is missing', () => {
    assert.deepEqual(
      priceSummary({
        file: 'prices.json',
        retrieved_on: '2026-12-08',
        currency: 'USD',
        unit: 'per 1M tokens',
        region: null,
        deployment_type: 'Global Standard',
      }),
      [
        'Prices in USD per 1M tokens',
        'Retrieved 2026-12-08',
        'Deployment type Global Standard',
        'File prices.json',
      ],
    )
  })

  it('uses the safety kinds a report names and the usual ones otherwise', () => {
    assert.equal(isSafetyCategory('injection'), true)
    assert.equal(isSafetyCategory('decision-boundary'), false)
    assert.equal(
      isSafetyCategory('decision-boundary', ['decision-boundary']),
      true,
    )
    assert.equal(isSafetyCategory('injection', ['decision-boundary']), false)
    assert.equal(isSafetyCategory('safety', []), true)
  })

  it('opens the newest live measured comparison, then measured, then copied, and made-up numbers last', () => {
    const summary = (patch: Partial<ReportSummary>) =>
      ({
        mode: 'recorded',
        agents: [],
        evidence_class: null,
        ...patch,
      }) as ReportSummary
    const reports = [
      summary({
        id: 'a-renamed-demo',
        config_count: 3,
        evidence_class: 'illustrative',
      }),
      summary({
        id: 'library-recorded',
        config_count: 1,
        evidence_class: 'recorded_from_live',
      }),
      summary({
        id: 'hosted-router-pin',
        config_count: 3,
        mode: 'imported',
        evidence_class: 'transcribed',
      }),
      summary({
        id: 'router-pin-recorded',
        config_count: 2,
        evidence_class: 'recorded_from_live',
      }),
      summary({
        id: 'support-router-vs-gpt-4-1',
        config_count: 2,
        mode: 'live',
        evidence_class: 'live_measured',
        agents: ['customer-support-escalation'],
      }),
    ]
    assert.equal(defaultReportId(reports), 'support-router-vs-gpt-4-1')
    assert.equal(defaultReportId(reports.slice(0, 4)), 'router-pin-recorded')
    assert.equal(defaultReportId(reports.slice(0, 3)), 'hosted-router-pin')
    assert.equal(defaultReportId(reports.slice(0, 2)), 'a-renamed-demo')
    assert.equal(defaultReportId(reports.slice(1, 2)), 'library-recorded')
    assert.equal(defaultReportId([]), '')
    assert.equal(
      reportForAgent(reports, 'customer-support-escalation'),
      'support-router-vs-gpt-4-1',
    )
    assert.equal(reportForAgent(reports, 'finance-billing'), '')
    assert.equal(reportForAgent(null, 'finance-billing'), '')
  })

  it('narrows the reports to one agent and lists the agents that have reports', () => {
    const summary = (id: string, agents: string[]) =>
      ({ id, mode: 'recorded', config_count: 2, agents }) as ReportSummary
    const reports = [
      summary('both', ['support', 'intake']),
      summary('intake-only', ['intake']),
      summary('none', []),
    ]
    assert.deepEqual(reportAgents(reports), ['intake', 'support'])
    assert.deepEqual(reportAgents([summary('none', [])]), [])
    assert.deepEqual(
      reportsForAgent(reports, 'intake').map((item) => item.id),
      ['both', 'intake-only'],
    )
    assert.equal(reportsForAgent(reports, '').length, 3)
    assert.equal(reportForAgent(reports, 'support'), 'both')
  })

  it('reads how the numbers were obtained and never guesses a missing class', () => {
    assert.equal(parseReport(raw).evidence_class, 'illustrative')
    for (const value of [undefined, 'simulated', 3]) {
      const changed = { ...structuredClone(raw), evidence_class: value }
      assert.equal(parseReport(changed).evidence_class, null)
    }
    const listed = parseReportList({
      reports: [
        {
          id: 'a',
          title: 'A',
          created_at: '2026-07-10',
          mode: 'live',
          evidence_class: 'live_measured',
          case_count: 1,
          config_count: 1,
        },
      ],
    })
    assert.equal(listed[0].evidence_class, 'live_measured')
    assert.equal(isUnmeasured('transcribed'), true)
    assert.equal(isUnmeasured('recorded_from_live'), false)
    assert.equal(isUnmeasured(null), false)
  })

  it('lists the code and models behind a report and leaves out what it does not say', () => {
    const report = parseReport({
      ...structuredClone(raw),
      provenance: {
        built_with_commit: 'abc1234',
        built_with_dirty_tree: true,
        model_revision: null,
        models_reported: { 'large-fixed': ['gpt-5-2025-08-07'], other: [] },
        runner: 'private-runner',
        path: '/etc/passwd',
      },
    })
    assert.deepEqual(provenanceRows(report.provenance), [
      {
        label: 'Built from commit',
        value: 'abc1234 (with uncommitted changes)',
      },
      { label: 'Models that answered', value: 'large-fixed: gpt-5-2025-08-07' },
      { label: 'Run by', value: 'private-runner' },
    ])
    assert.deepEqual(provenanceRows(parseReport(raw).provenance), [])
  })

  it('names the baseline and says what was not measured', () => {
    const lead = {
      config_id: 'x',
      vs: 'y',
      pass_rate_delta: 0,
      latency_p50_delta_pct: -30.7,
      cost_delta_pct: 359.4,
      verdict: 'regression',
      reasons: [],
    } as Comparison
    assert.equal(
      headline('Pinned', lead, null, 'model-router (default)'),
      'Compared with model-router (default), Pinned is 31% faster and passes the same checks, but costs 359% more',
    )
    assert.equal(
      headline('A', { ...lead, verdict: 'inconclusive' }, null, 'B'),
      'Compared with B, A is 31% faster and passes the same checks, but costs 359% more; there is not enough evidence to decide',
    )
    assert.equal(dollars(0.194), '$0.194')
    assert.equal(dollars(4.6), '$4.60')
  })
  it('reads every bundled report, including the ones the generator wrote', async () => {
    const folder = new URL('../../experiment_reports/', import.meta.url)
    const names = (await readdir(folder)).filter((name) =>
      name.endsWith('.json'),
    )
    assert.ok(names.length >= 4)
    const reports = new Map<string, ExperimentReport>()
    for (const name of names) {
      const report = parseReport(
        JSON.parse(await readFile(new URL(name, folder), 'utf8')),
      )
      assert.equal(`${report.experiment_id}.json`, name)
      reports.set(report.experiment_id, report)
    }
    const pins = reports.get('hosted-router-pin-706')!
    assert.ok(limitRows(pins.thresholds).length >= 5)
    assert.equal(pins.sources[0].ref, '#706')
    assert.equal(pins.configs[1].router?.mode, null)
    const memory = reports.get('hosted-memory-snapshot-707')!
    assert.equal(memory.results[0].pass_rate?.mean ?? null, null)
    assert.equal(memory.comparisons[0].pass_rate_delta, null)
    assert.equal(memory.comparisons[0].cold_start_delta_pct, -95.8)
    const library = reports.get('library-recorded')!
    assert.equal(
      priceSummary(library.price_table)[0],
      'Prices in USD per 1M tokens',
    )
    assert.equal(library.comparisons.length, 0)
    const live = reports.get('support-router-vs-gpt-4-1')!
    assert.deepEqual(
      live.results.map((result) => result.cost_per_100_conversations_usd),
      [0.194, 0.8913],
    )
    assert.equal(live.comparisons[0].verdict, 'regression')
    assert.equal(live.comparisons[0].cost_delta_pct, 359.4)
    assert.equal(live.comparisons[0].latency_p50_delta_pct, -30.7)
    assert.deepEqual(routerRows(live.results[0].router_picks), [
      { model: 'gpt-5.6-luna', count: 15, share: 1 },
    ])
    assert.equal(
      headline(
        live.configs[1].label,
        comparisonFor(live, 'pin-gpt-4-1'),
        resultFor(live, 'pin-gpt-4-1'),
      ),
      'model-router pinned to gpt-4.1 is 31% faster and passes the same checks, but costs 359% more',
    )
  })
})
