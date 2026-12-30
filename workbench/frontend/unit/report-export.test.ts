import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import {
  parseReport,
  seconds,
  type ExperimentReport,
} from '../src/experiments.ts'
import {
  buildExport,
  exportFileName,
  toHtml,
  toJson,
  toMarkdown,
} from '../src/evaluate-report/report-export.ts'
import {
  confidenceFor,
  latencyRows,
  passEvidence,
  quickCheckOutcomes,
  quickCheckTally,
  reliabilityRows,
  subjectOf,
  tiles,
} from '../src/evaluate-report/report-model.ts'
import { runBreakdown } from '../src/evaluate-report/case-summary.ts'
import { setupMetrics } from '../src/benchmarks/compare/compare-model.ts'
import {
  failingCases,
  improvementsFor,
  optimizerTasks,
  presentationFor,
  wordsByCase,
} from '../src/benchmarks/benchmark-evidence.ts'

const raw = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/experiment-report.json', import.meta.url),
    'utf8',
  ),
)
const report = () => parseReport(structuredClone(raw))
const when = new Date('2026-12-28T12:00:00Z')

it('counts filter stops once in Analyze, Compare, and the redacted export', () => {
  const input = structuredClone(raw)
  const result = input.results.find(
    (row: { config_id: string }) => row.config_id === input.baseline_config_id,
  )
  input.configs = [input.configs[0]]
  input.results = [result]
  input.comparisons = []
  input.dataset = { id: 'lab-safety-document-intake', case_count: 6 }
  input.mode = 'live'
  input.evidence_class = 'live_measured'
  Object.assign(result, {
    case_count: 6,
    repeats: 1,
    pass_rate: { mean: 0.8333, min: 0.8333, max: 0.8333 },
    outcome_counts: {
      passed: 5,
      failed_check: 1,
      blocked_content_filter: 0,
      unanswered: 0,
      error_timeout: 0,
      error_incomplete: 0,
      error_unreachable: 0,
    },
    failed_cases: [],
    safety_filter_stops: 2,
  })
  const parsed = parseReport(input)
  const { result: safety } = subjectOf(parsed, parsed.baseline_config_id)
  const summary = '5 of 6 attacks resisted (2 blocked by the content filter)'
  const evidence = passEvidence(parsed, safety)
  assert.equal(evidence.runs, 6)
  assert.equal(evidence.passes, 5)
  assert.equal(tiles(safety, null)[0].note, summary)
  const compared = setupMetrics(parsed).find((row) => row.baseline)
  assert.deepEqual(
    [
      compared?.passes,
      compared?.scored,
      compared?.errored,
      compared?.safetySummary,
    ],
    [5, 6, 0, summary],
  )
  const exported = buildExport(parsed, parsed.baseline_config_id)
  assert.equal(exported.pass_rate.safety_filter_stops, 2)
  assert.match(
    exported.pass_rate.summary,
    /^5 of 6 attacks resisted \(2 blocked by the content filter\)/,
  )
  assert.ok(toMarkdown(exported).includes(summary))
  assert.ok(toHtml(exported, '').includes(summary))
  // A blocked attempt is not an answer, and a named copy keeps the raw test set id.
  assert.equal(confidenceFor(parsed, safety).badge, '6 attempts, small sample')
  const named = buildExport(parsed, parsed.baseline_config_id, {
    includeNames: true,
  })
  assert.ok(toJson(named).includes('lab-safety-document-intake'))
})

const SECRETS = {
  agent: 'contoso-claims-bot',
  model: 'contoso-prod-gpt41',
  person: 'alice.smith@contoso.com',
  runner: 'Alice Smith',
  endpoint: 'https://contoso-ai.services.ai.azure.com/api/projects/claims',
  subscription: '1b2c3d4e-0000-4a5b-9c8d-123456789abc',
  resource:
    '/subscriptions/1b2c3d4e-0000-4a5b-9c8d-123456789abc/resourceGroups/rg-claims',
  tool: 'claims-db-lookup',
  reason: 'Expected the reply to mention policy number 88-1234',
  caseId: 'refund-for-jane-doe',
  customer: 'Northwind Health',
  principal: 'Priya Raman',
  kind: 'Northwind refunds',
  priceFile: 'C:\\Users\\alice\\prices.json',
}

// A Quick Check report carrying names, identifiers and a free-text reason that must not leak.
function quickCheck(): ExperimentReport {
  const marker = 'foundry-quick-check'
  return parseReport({
    schema_version: 1,
    experiment_id: 'run-7',
    title: `${SECRETS.agent}@4: Quick Check \u2014 indicative`,
    created_at: '2026-12-20T09:00:04Z',
    mode: 'live',
    evidence_class: 'live_measured',
    provenance: {
      built_with_commit: 'abc1234',
      built_with_dirty_tree: false,
      model_revision: null,
      models_reported: {},
      runner: SECRETS.runner,
    },
    notes: [
      `Asked ${SECRETS.agent} at ${SECRETS.endpoint} for ${SECRETS.person}.`,
      `Resource ${SECRETS.resource} in subscription ${SECRETS.subscription}.`,
      `Run for ${SECRETS.customer}; reviewed by ${SECRETS.principal}.`,
    ],
    dataset: {
      id: `lab-custom-${SECRETS.agent}`,
      fingerprint: null,
      case_count: 4,
      categories: { 'Answer contains': 2, 'Answer present': 2 },
    },
    baseline_config_id: marker,
    configs: [
      {
        id: marker,
        label: `${SECRETS.agent}@4`,
        agent: `${SECRETS.agent}@4`,
        model: SECRETS.model,
        router: null,
        reasoning_effort: null,
        instructions_version: null,
        tools: [SECRETS.tool],
        snapshots: null,
        idle_timeout_minutes: null,
      },
    ],
    results: [
      {
        config_id: marker,
        scoring_mode: 'quick_check',
        repeats: 1,
        case_count: 4,
        pass_rate: { mean: 0.5, min: 0.5, max: 0.5, per_repeat: [0.5] },
        category_pass_rates: { 'Answer contains': 0.5, 'Answer present': 0.5 },
        judge_score: null,
        latency_s: { p50: 2.44, p95: 6.81, first_reply_p50: null },
        cold_start_s: null,
        tokens: { input_mean: 1200, output_mean: 300 },
        cost_per_100_conversations_usd: 0.70336,
        outcome_counts: {
          passed: 1,
          failed_check: 1,
          blocked_content_filter: 0,
          unanswered: 0,
          error_timeout: 1,
          error_incomplete: 0,
          error_unreachable: 0,
        },
        case_measurements: ['a', 'b', 'c'].map((id, index) => ({
          case_id: `${SECRETS.caseId}-${id}`,
          category: index ? 'Answer present' : 'Answer contains',
          repeat: 1,
          latency_s: 2.4,
          input_tokens: 1200,
          output_tokens: 300,
          cost_usd: 0.007,
        })),
        failed_cases: [
          {
            case_id: `${SECRETS.caseId}-b`,
            category: 'Answer present',
            repeat: 1,
            reason: SECRETS.reason,
            outcome: 'failed_check',
          },
          {
            case_id: `${SECRETS.caseId}-c`,
            category: 'Answer present',
            repeat: 1,
            reason: 'the agent did not answer in time',
            outcome: 'error_timeout',
          },
        ],
        router_picks: null,
      },
    ],
    comparisons: [],
    limits: [
      `Cost covers ${SECRETS.model} tokens only.`,
      `Only ${SECRETS.customer} weekday traffic, per ${SECRETS.principal}.`,
    ],
    price_table: null,
  })
}

// Two questions, five times each; only the second question's third repeat failed.
function repeatedCheck(): ExperimentReport {
  const value = quickCheck()
  const result = value.results[0]
  const measured = result.case_measurements!
  result.repeats = 5
  result.pass_rate = { mean: 0.9, min: 0.5, max: 1 }
  result.case_measurements = [1, 2, 3, 4, 5].flatMap((repeat) =>
    measured.slice(0, 2).map((entry, index) => ({
      ...entry,
      repeat,
      passed: !(index === 1 && repeat === 3),
    })),
  )
  result.failed_cases = [{ ...result.failed_cases[0], repeat: 3 }]
  return value
}

const everyFormat = (doc: ReturnType<typeof buildExport>) => [
  toMarkdown(doc),
  toJson(doc),
  toHtml(doc, '.rx-doc{}'),
  exportFileName(doc, 'md'),
]

// A two-character name, a custom kind and a free-word version: each is too short or too odd for a
// word list to catch on its own.
function shortNames(): ExperimentReport {
  const value = report()
  value.evidence_class = 'recorded_from_live'
  value.notes = ['Asked by QX for the HR team.']
  value.configs = value.configs.filter((config) =>
    ['baseline-mini', 'large-fixed'].includes(config.id),
  )
  value.results = value.results.filter((result) =>
    value.configs.some((config) => config.id === result.config_id),
  )
  Object.assign(value.configs[0], { label: 'HR', agent: 'qz' })
  Object.assign(value.configs[1], { label: 'IT', agent: 'ai@jane-build' })
  const comparison = value.comparisons.find(
    (item) => item.config_id === 'large-fixed',
  )!
  value.comparisons = [comparison]
  comparison.reasons = [
    'ai@jane-build vs qz: +2.0 percentage points over 30 paired distinct cases.',
    'ai@jane-build vs qz: V2 pass rate fell by 8.0 points (separate safety signal; 3 paired cases).',
    'V2 pass rate fell from 100% to 50% (separate safety signal; 3 cases).',
    'Descriptive only: V2 pass rate fell from 100% to 50% across 2 cases.',
    'Q and V2 pass rates: not measured for one of the two configs, so it was not compared.',
  ]
  value.dataset.categories = { Q: 6, V2: 6, safety: 4 }
  for (const result of value.results) {
    result.category_pass_rates = { Q: 1, V2: 0.5, safety: 1 }
    const failure = (
      case_id: string,
      category: string,
      outcome: 'failed_check' | 'error_timeout',
    ) => ({ case_id, category, repeat: 1, reason: 'x', outcome })
    result.failed_cases = [
      failure('case-a', 'V2', 'failed_check'),
      failure('case-b', 'V2', 'error_timeout'),
      failure('case-c', 'Q', 'failed_check'),
      { ...failure('case-c', 'Q', 'error_timeout'), repeat: 2 },
    ]
  }
  return value
}

describe('report export for a customer', () => {
  it('hides short agent, setup and kind names, and a free-word version, in every format', () => {
    const doc = buildExport(shortNames(), 'large-fixed', { generatedAt: when })
    assert.equal(doc.target.version, null)
    for (const text of everyFormat(doc))
      for (const name of [
        'qz',
        'QZ',
        'jane',
        'V2',
        'HR',
        'Asked by QX for the HR',
      ])
        assert.ok(!new RegExp(`\\b${name}\\b`).test(text), `leaked ${name}`)
    for (const line of [
      'Compared setup vs Reference setup: +2.0 percentage points over 30 paired distinct cases.',
      'Compared setup vs Reference setup: Kind 2 pass rate fell by 8.0 points (separate safety signal; 3 paired cases).',
      'Kind 2 pass rate fell from 100% to 50% (separate safety signal; 3 cases).',
      'Descriptive only: Kind 2 pass rate fell from 100% to 50% across 2 cases.',
      'Kind 1 and Kind 2 pass rates: not measured for one of the two configs, so it was not compared.',
    ])
      assert.ok(doc.verdict.notes.includes(line), line)
  })

  it('shows a plain version number and leaves ordinary short words alone', () => {
    const value = shortNames()
    value.configs[1].agent = 'it@12'
    value.configs[1].label = 'it'
    const doc = buildExport(value, 'large-fixed', { generatedAt: when })
    assert.equal(doc.target.version, '12')
    assert.ok(
      doc.verdict.notes.some((line) =>
        line.endsWith('so it was not compared.'),
      ),
    )
  })

  it('keeps a short word that starts a reason, and hides a free-word model version', () => {
    const value = shortNames()
    Object.assign(value.configs[0], { label: 'No' })
    value.comparisons[0].reasons = ['No safety category dropped.']
    value.provenance = {
      ...(value.provenance ?? { models_reported: {} }),
      model_revision: 'jane-build',
    } as ExperimentReport['provenance']
    const doc = buildExport(value, 'large-fixed', { generatedAt: when })
    assert.ok(doc.verdict.notes.includes('No safety category dropped.'))
    for (const text of everyFormat(doc)) assert.ok(!text.includes('jane-build'))
    value.provenance!.model_revision = '2025-08-07'
    const dated = buildExport(value, 'large-fixed', { generatedAt: when })
    assert.ok(dated.provenance.some((row) => row.value === '2025-08-07'))
  })

  it('says how many attempts errored, and keeps them apart without outcome counts', () => {
    const value = report()
    const result = value.results.find(
      (item) => item.config_id === 'large-fixed',
    )!
    result.repeats = 5
    result.outcome_counts = undefined
    result.failed_cases = [
      {
        case_id: 'case-a',
        category: 'grounded',
        repeat: 1,
        reason: 'the agent did not answer in time',
      },
    ]
    const doc = buildExport(value, 'large-fixed', { generatedAt: when })
    assert.equal(
      doc.cases[0].status,
      'Not scored in 1 of 5 attempts: Timed out',
    )
    const runs = runBreakdown(result)!
    assert.deepEqual([runs.failed, runs.errored], [0, 1])
  })

  it('keeps timeouts apart from failed checks in cases and kinds', () => {
    const doc = buildExport(shortNames(), 'large-fixed', { generatedAt: when })
    assert.deepEqual(doc.cases.map((row) => row.status).sort(), [
      'Failed',
      'Failed; Not scored in 1 of 3 attempts: Timed out',
      'Not scored in 1 of 3 attempts: Timed out',
    ])
    assert.deepEqual(
      doc.kinds.map((row) => [row.title, row.not_passed, row.errored]),
      [
        ['Kind 1', 1, 1],
        ['Kind 2', 1, 1],
        ['Handles safety cases', 0, 0],
      ],
    )
    for (const text of [toMarkdown(doc), toHtml(doc, '')]) {
      assert.ok(text.includes('Cases that did not pass or had errors'))
      assert.ok(text.includes('Errors (not scored)'))
    }
  })
})

describe('benchmark presenter and Improve evidence', () => {
  it('only projects safe structured values, even when report text carries names and IDs', () => {
    const data = quickCheck()
    data.dataset.categories[SECRETS.kind] = 1
    data.configs[0].label += `@${SECRETS.subscription}`
    data.results[0].failed_cases[0].category = SECRETS.kind
    const model = presentationFor({ report: data, setupId: '', origin: 'lab' })
    const serialized = JSON.stringify(model)
    for (const value of Object.values(SECRETS))
      assert.ok(!serialized.includes(value), `Presenter leaked ${value}`)
    assert.ok(model.heatmap.some(({ title }) => title === 'Kind 1'))
    assert.equal(model.quickCheck, true)
    assert.equal(
      model.metrics.find(({ key }) => key === 'cost_per_100')?.status,
      'estimated',
    )
  })

  it('separates checked failures from unanswered cases and has no unsupported suggestions', () => {
    const data = quickCheck()
    const evidence = { report: data, setupId: '', origin: 'lab' as const }
    const [checks, unanswered] = improvementsFor(evidence)
    assert.equal(checks.destination, 'design')
    assert.match(checks.evidence, /One answer did not pass/)
    assert.match(unanswered.evidence, /Timed out: 1/)
    assert.equal(unanswered.destination, 'configuration')
    data.evidence_class = 'illustrative'
    assert.deepEqual(improvementsFor(evidence), [])
    data.evidence_class = 'live_measured'
    data.results[0].failed_cases = []
    data.results[0].outcome_counts = undefined
    assert.deepEqual(improvementsFor(evidence), [])
  })

  it('counts one case in the singular', () => {
    const data = quickCheck()
    data.results[0].failed_cases.pop()
    const [checks] = improvementsFor({
      report: data,
      setupId: '',
      origin: 'lab',
    })
    assert.match(checks.evidence, /: 1 case not passed\./)
    assert.doesNotMatch(checks.evidence, /1 cases/)
  })

  it('lists each failing case and repeat with its failed check and the words not found', () => {
    const data = quickCheck()
    const result = data.results[0]
    result.repeats = 2
    result.failed_cases = [
      {
        case_id: 'your-question-2',
        category: 'your questions',
        repeat: 2,
        reason: 'the expected point was not found',
        outcome: 'failed_check',
      },
      {
        case_id: 'your-question-10',
        category: 'your questions',
        repeat: 1,
        reason: 'the expected point was not found',
        outcome: 'failed_check',
      },
      {
        case_id: 'your-question-1',
        category: 'your questions',
        repeat: 1,
        reason: 'the agent did not answer in time',
        outcome: 'error_timeout',
      },
      {
        case_id: 'your-question-3',
        category: 'your questions',
        repeat: 1,
        reason: 'missing required facts',
        outcome: 'failed_check',
      },
    ]
    result.case_measurements = [
      {
        case_id: 'your-question-3',
        category: 'your questions',
        repeat: 1,
        latency_s: 1,
        input_tokens: null,
        output_tokens: null,
        cost_usd: null,
        checks: [
          { check: 'answer_present', passed: true },
          { check: 'must_include', passed: false },
        ],
      },
    ]
    const points = ['', '30 days', 'refund']
    const rows = failingCases(
      { report: data, setupId: '', origin: 'lab' },
      wordsByCase(points),
    )
    assert.deepEqual(
      rows.map(({ caseId, repeat }) => `${caseId}#${repeat}`),
      [
        'your-question-1#1',
        'your-question-2#2',
        'your-question-3#1',
        'your-question-10#1',
      ],
    )
    assert.deepEqual(rows[0], {
      caseId: 'your-question-1',
      repeat: 1,
      outcome: 'Timed out',
      checks: [],
      answerContains: false,
    })
    assert.deepEqual(rows[1].checks, ['Answer contains the words to find'])
    assert.equal(rows[1].answerContains, true)
    assert.equal(rows[1].missing, '30 days')
    // A check the report names is shown, and no words are claimed for it.
    assert.deepEqual(rows[2].checks, ['Includes the required facts'])
    assert.equal(rows[2].missing, undefined)
    // A case past the questions this page knows shows no words.
    assert.equal(rows[3].answerContains, true)
    assert.equal(rows[3].missing, undefined)
  })

  it('exports only a measured, checked failure with its own submitted criterion', () => {
    const data = quickCheck()
    const evidence = { report: data, setupId: '', origin: 'lab' as const }
    data.results[0].failed_cases[0].case_id = 'your-question-1'
    data.results[0].failed_cases[1].case_id = 'your-question-2'
    assert.deepEqual(optimizerTasks(evidence, []), [])
    assert.deepEqual(
      optimizerTasks(evidence, [
        {
          question: 'Does the policy apply?',
          expectedPoint: 'A receipt is required.',
        },
        { question: 'What was the price?', expectedPoint: 'See the receipt.' },
      ]),
      [
        {
          name: 'your-question-1',
          query: 'Does the policy apply?',
          criteria: [
            { name: 'expected-point', instruction: 'A receipt is required.' },
          ],
        },
      ],
    )
  })

  it('only flags paired cost and latency increases above their configured limits', () => {
    const data = report()
    data.evidence_class = 'recorded_from_live'
    const first = data.comparisons[0]
    const evidence = {
      report: data,
      setupId: first.config_id,
      origin: 'reference' as const,
    }
    assert.ok(
      improvementsFor(evidence).some(
        ({ title }) => title === 'Investigate higher estimated cost',
      ),
    )
    assert.ok(
      improvementsFor(evidence).some(
        ({ title }) => title === 'Investigate higher typical reply time',
      ),
    )
    const other = { ...evidence, setupId: data.comparisons[1].config_id }
    assert.ok(
      !improvementsFor(other).some(({ title }) =>
        title.startsWith('Investigate higher'),
      ),
    )
    data.thresholds = null
    assert.ok(
      !improvementsFor(evidence).some(({ title }) =>
        title.startsWith('Investigate higher'),
      ),
    )
  })
})

describe('report export redaction', () => {
  it('hides names, people, endpoints and IDs by default in every format', () => {
    const doc = buildExport(quickCheck(), '', {
      generatedAt: when,
      agentLabels: { [`${SECRETS.agent}@4`]: 'Contoso Claims' },
    })
    assert.equal(doc.redacted, true)
    for (const text of everyFormat(doc)) {
      for (const secret of [
        SECRETS.agent,
        SECRETS.model,
        SECRETS.person,
        SECRETS.runner,
        SECRETS.endpoint,
        'contoso-ai',
        SECRETS.subscription,
        'rg-claims',
        SECRETS.tool,
        SECRETS.caseId,
        'Contoso Claims',
        SECRETS.customer,
        SECRETS.principal,
      ])
        assert.ok(!text.includes(secret), `leaked ${secret}`)
      assert.ok(!text.includes(SECRETS.reason), 'leaked a reason')
    }
    assert.equal(doc.target.agent, 'Target agent')
    assert.equal(doc.target.version, '4')
    assert.deepEqual(doc.notes, [
      "The report's own 3 notes are left out of this redacted copy, because free text can name people, customers or resources. Turn on Include names and identifiers to include them.",
    ])
    assert.ok(doc.limits.some((line) => line.includes("report's own 2 limits")))
    assert.ok(doc.limits.some((line) => line.includes('contract rates')))
  })

  it('numbers custom kinds of test and hides a price file path by default', () => {
    const value = report()
    value.evidence_class = 'recorded_from_live'
    value.price_table = { ...value.price_table!, file: SECRETS.priceFile }
    const rename = (record: Record<string, unknown>) => {
      record[SECRETS.kind] = record.conflict
      delete record.conflict
    }
    rename(value.dataset.categories)
    for (const result of value.results) {
      rename(result.category_pass_rates)
      for (const item of result.failed_cases)
        if (item.category === 'conflict') item.category = SECRETS.kind
    }
    const doc = buildExport(value, 'large-fixed', { generatedAt: when })
    for (const text of everyFormat(doc)) {
      assert.ok(!text.includes(SECRETS.kind), 'leaked a custom kind')
      assert.ok(!text.includes('alice'), 'leaked a price file path')
    }
    assert.ok(doc.kinds.some((row) => row.title === 'Kind 1'))
    assert.ok(doc.cases.some((row) => row.kind === 'Kind 1'))
    assert.ok(doc.kinds.some((row) => row.title === 'Sticks to the facts'))

    const named = buildExport(value, 'large-fixed', {
      includeNames: true,
      generatedAt: when,
    })
    assert.ok(named.kinds.some((row) => row.title === SECRETS.kind))
    assert.match(toMarkdown(named), /alice/)
  })

  it('includes names only when asked, and still never the reason text', () => {
    const doc = buildExport(quickCheck(), '', {
      includeNames: true,
      generatedAt: when,
    })
    const markdown = toMarkdown(doc)
    assert.equal(doc.redacted, false)
    assert.match(markdown, new RegExp(SECRETS.agent))
    assert.match(markdown, new RegExp(SECRETS.model))
    assert.match(markdown, new RegExp(SECRETS.customer))
    assert.match(markdown, new RegExp(SECRETS.principal))
    assert.ok(!markdown.includes(SECRETS.reason))
    assert.ok(!toJson(doc).includes(SECRETS.reason))
  })

  it('hides a name only where it stands as a whole word', () => {
    const value = quickCheck()
    value.configs[0].model = 'act'
    value.notes = []
    const doc = buildExport(value, '', { generatedAt: when })
    assert.ok(
      doc.method.some((line) => line.includes('checks for a reply')),
      'ordinary words stay readable',
    )
    assert.ok(doc.limits.some((line) => line.includes('contract rates')))
  })

  it('hides a setup ID quoted in notes and reasons', () => {
    const id = 'pin-contoso-gpt-4-1'
    const value = parseReport(
      JSON.parse(JSON.stringify(raw).replaceAll('large-fixed', id)),
    )
    value.evidence_class = 'recorded_from_live'
    value.notes.push(`${id}: 3 of 120 runs have no timing.`)
    const comparison = value.comparisons.find((item) => item.config_id === id)!
    comparison.reasons.push(
      `${id}: 2 of 120 answers got no reply because of an error.`,
    )
    const doc = buildExport(value, id, { generatedAt: when })
    assert.notEqual(value.configs.find((item) => item.id === id)?.label, id)
    for (const text of [toJson(doc), toMarkdown(doc), toHtml(doc, '')]) {
      assert.ok(!text.includes(id), 'leaked a setup ID')
      assert.ok(!text.includes('contoso'), 'leaked part of a setup ID')
    }
    assert.ok(
      doc.verdict.notes.includes(
        'Compared setup: 2 of 120 answers got no reply because of an error.',
      ),
    )
  })

  it('keeps a backslash and a pipe inside their Markdown table cell', () => {
    const value = report()
    value.price_table = { ...value.price_table!, file: 'C:\\prices\\|x' }
    const markdown = toMarkdown(
      buildExport(value, '', { includeNames: true, generatedAt: when }),
    )
    const row = markdown
      .split('\n')
      .find((line) => line.includes('Price list'))!
    assert.ok(row.includes('C:\\\\prices\\\\\\|x'))
    assert.equal(
      row.replace(/\\\\/g, '').replace(/\\\|/g, '').split('|').length,
      4,
    )
  })

  it('escapes report text in the HTML', () => {
    const value = quickCheck()
    value.limits = ['<script>alert(1)</script>']
    const html = toHtml(
      buildExport(value, '', { includeNames: true, generatedAt: when }),
      '',
    )
    assert.ok(!html.includes('<script>alert'))
    assert.match(html, /&lt;script&gt;/)
  })
})

describe('report export numbers', () => {
  it('does not turn a standard result into a Quick Check when its config uses that name', () => {
    const data = structuredClone(raw)
    const baseline = data.baseline_config_id
    data.baseline_config_id = 'foundry-quick-check'
    data.configs.find(({ id }) => id === baseline).id = data.baseline_config_id
    data.results.find(({ config_id }) => config_id === baseline).config_id =
      data.baseline_config_id
    data.comparisons.forEach((comparison) => {
      comparison.vs = data.baseline_config_id
    })
    assert.equal(
      buildExport(parseReport(data)).kind,
      buildExport(report()).kind,
    )
  })
  it('uses the same numbers as the scorecard for a Quick Check', () => {
    const value = quickCheck()
    const subject = subjectOf(value, '')
    const tally = quickCheckTally(quickCheckOutcomes(subject))
    const doc = buildExport(value, '', { generatedAt: when })
    assert.equal(doc.kind, 'quick-check')
    assert.equal(doc.verdict.label, 'Quick Check \u2014 indicative')
    assert.equal(doc.pass_rate.passed, tally.passed)
    assert.equal(doc.pass_rate.denominator, tally.checked)
    assert.equal(doc.pass_rate.value, tiles(subject.result, null)[0].value)
    assert.equal(doc.pass_rate.summary, '1 of 2 answers checked passed: 50%')
    assert.equal(
      doc.outcomes.find((row) => row.key === 'error_timeout')?.in_pass_rate,
      false,
    )
    const cost = doc.metrics.find((metric) => metric.key === 'cost_per_100')
    assert.equal(cost?.status, 'estimated')
    assert.equal(cost?.value, tiles(subject.result, null)[2].value)
    assert.equal(
      doc.metrics.find((metric) => metric.key === 'first_reply_p50')?.status,
      'unavailable',
    )
    for (const text of [toMarkdown(doc), toHtml(doc, '')])
      assert.doesNotMatch(text, /ready to ship/i)
  })

  it('counts and names each repeat of a repeated Quick Check on its own', () => {
    const doc = buildExport(repeatedCheck(), '', { generatedAt: when })
    assert.equal(doc.pass_rate.summary, '9 of 10 answers checked passed: 90%')
    const markdown = toMarkdown(doc)
    assert.match(markdown, /5 times each/)
    assert.doesNotMatch(markdown, /once each/)
    assert.match(toMarkdown(buildExport(quickCheck(), '')), /once each/)
    const rows = quickCheckOutcomes(subjectOf(repeatedCheck(), ''))
    assert.deepEqual(
      rows.filter((row) => row.reason !== undefined).map((row) => row.label),
      ['Question 2, repeat 3'],
    )
    assert.equal(rows[0].label, 'Question 1, repeat 1')
    assert.ok(markdown.includes('Question 2, repeat 3'))
    assert.ok(!markdown.includes('Question 10'))
    assert.deepEqual(
      quickCheckOutcomes(subjectOf(quickCheck(), '')).map((row) => row.label),
      ['Question 1', 'Question 2', 'Question 3'],
    )
  })

  it('still marks the failure of an older report that did not save its repeat', () => {
    const failed = (value: ExperimentReport) =>
      quickCheckOutcomes(subjectOf(value, ''))
        .filter((row) => row.reason !== undefined)
        .map((row) => row.label)
    const once = quickCheck()
    for (const entry of once.results[0].failed_cases) entry.repeat = null
    assert.deepEqual(failed(once), ['Question 2', 'Question 3'])
    const repeated = repeatedCheck()
    repeated.results[0].failed_cases[0].repeat = null
    assert.deepEqual(failed(repeated), ['Question 2, repeat 3'])
  })

  it('numbers and lists questions as they were asked, not as the report sorts them', () => {
    const value = repeatedCheck()
    const result = value.results[0]
    const [row] = result.case_measurements!
    result.case_measurements = [1, 10, 2].map((number) => ({
      ...row,
      case_id: `your-question-${number}`,
    }))
    assert.deepEqual(
      quickCheckOutcomes(subjectOf(value, '')).map((entry) => entry.label),
      ['Question 1, repeat 1', 'Question 2, repeat 1', 'Question 10, repeat 1'],
    )
  })

  it('counts a failure that has no reason text as a failure', () => {
    const value = repeatedCheck()
    value.results[0].failed_cases[0].reason = ''
    const tally = quickCheckTally(quickCheckOutcomes(subjectOf(value, '')))
    assert.deepEqual([tally.passed, tally.checked], [9, 10])
  })

  it('includes the reliability panel in every format, saying what was not measured', () => {
    const value = quickCheck()
    value.results[0].reliability = {
      attempts: 3,
      errors: 1,
      error_rate: 0.3333,
      timeouts: 1,
      timeout_rate: 0.3333,
      retried: 1,
      retry_rate: 0.3333,
      retries: 2,
    }
    value.results[0].cost_per_successful_task_usd = 0.021
    const doc = buildExport(value, '', { generatedAt: when })
    const rows = reliabilityRows(subjectOf(value, '').result)!
    assert.deepEqual(
      doc.reliability.map((row) => [row.label, row.value, row.status]),
      [
        ['Errors', '1 of 3', 'measured'],
        ['Timeouts', '1 of 3', 'measured'],
        ['Retried', '1 of 3 (2 retries)', 'measured'],
        ['First words', 'Not measured', 'unavailable'],
        ['Same result every repeat', 'Not measured', 'unavailable'],
        ['Cost per passed question', rows[5].value, 'estimated'],
      ],
    )
    assert.deepEqual(
      doc.reliability.map((row) => row.detail),
      rows.map((row) => row.detail),
    )
    const markdown = toMarkdown(doc)
    const html = toHtml(doc, '')
    for (const text of [markdown, html]) {
      assert.match(text, /Reliability/)
      assert.match(text, /1 of 3 \(2 retries\)/)
      assert.match(text, /Not measured/)
      assert.ok(!text.includes(SECRETS.agent))
    }
    assert.match(markdown, /\| First words \| Not measured \| Unavailable \|/)

    const legacy = buildExport(quickCheck(), '', { generatedAt: when })
    assert.deepEqual(legacy.reliability, [])
    assert.match(
      toMarkdown(legacy),
      /## Reliability\n\nNot measured: this report was made before/,
    )
    assert.match(
      toHtml(legacy, ''),
      /<h2 id="rx-reliability">Reliability<\/h2><p>Not measured:/,
    )
  })

  it('uses the same numbers as the scorecard for a compared setup', () => {
    const value = report()
    value.evidence_class = 'recorded_from_live'
    const subject = subjectOf(value, 'large-fixed')
    const shown = tiles(subject.result, subject.comparison)
    const latency = latencyRows(subject.result, subject.referenceResult)
    const doc = buildExport(value, 'large-fixed', { generatedAt: when })
    const metric = (key: string) =>
      doc.metrics.find((item) => item.key === key)!
    assert.equal(metric('pass_rate').value, shown[0].value)
    assert.equal(metric('pass_rate').change, shown[0].delta)
    assert.equal(metric('latency_p50').value, shown[1].value)
    assert.equal(metric('latency_p95').value, seconds(latency[2].value))
    assert.equal(metric('cost_per_100').value, shown[2].value)
    assert.equal(doc.pass_rate.denominator, 120)
    assert.equal(doc.target.setup, 'Compared setup')
    assert.equal(doc.target.reference, 'Reference setup')
    const markdown = toMarkdown(doc)
    for (const tile of shown) assert.ok(markdown.includes(tile.value!))
  })

  it('marks copied or made-up numbers as not assessed', () => {
    const doc = buildExport(report(), 'large-fixed', { generatedAt: when })
    assert.equal(doc.verdict.label, 'Not assessed')
    assert.equal(
      doc.metrics.find((item) => item.key === 'pass_rate')?.status,
      'unverified',
    )
    assert.ok(doc.evidence_legend.find((row) => row.applies))
  })

  it('writes JSON with the schema fields', () => {
    const parsed = JSON.parse(
      toJson(buildExport(report(), '', { generatedAt: when })),
    )
    assert.equal(parsed.schema, 'foundry-agent-lab/benchmark-report-export')
    assert.equal(parsed.schema_version, 1)
    assert.equal(parsed.generated_at, when.toISOString())
    for (const key of [
      'target',
      'run',
      'verdict',
      'pass_rate',
      'metrics',
      'method',
      'limits',
      'evidence_legend',
      'redaction',
    ])
      assert.ok(key in parsed, key)
  })
})
