import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { describe, it } from 'node:test'
import {
  buildComparisonExport,
  comparisonFileName,
  comparisonToHtml,
  comparisonToJson,
  comparisonToMarkdown,
} from '../src/benchmarks/compare/comparison-export.ts'
import { parseCompareResponse } from '../src/benchmarks/compare/compare-model.ts'

const fixtures = JSON.parse(
  await readFile(
    new URL('../tests/fixtures/comparisons.json', import.meta.url),
    'utf8',
  ),
)

function copy(includeNames: boolean, raw: unknown = fixtures.three) {
  const response = parseCompareResponse(raw)
  assert.ok(response.status === 'matched')
  const doc = buildComparisonExport(response.report, response.paired, {
    includeNames,
    origin: 'lab',
    generatedAt: new Date('2026-12-28T12:00:00Z'),
  })
  return {
    doc,
    markdown: comparisonToMarkdown(doc),
    html: comparisonToHtml(doc, ''),
    json: comparisonToJson(doc),
  }
}

describe('comparison export', () => {
  it('keeps original prices distinct from the shared list and excludes unverified savings', () => {
    const raw = structuredClone(fixtures.three)
    const [baseline, second, third] = raw.report.results
    const [repriced, missing] = raw.report.comparisons
    second.price_table = {
      ...baseline.price_table,
      file: 'private/customer-prices',
      retrieved_on: '2025-05-02',
    }
    third.price_table = null
    raw.report.price_table = null
    repriced.cost_comparison = {
      status: 'repriced',
      baseline_per_100_usd: 0.7,
      candidate_per_100_usd: 0.7,
      price_table: {
        file: 'model-prices-2026-12.json',
        retrieved_on: '2026-12-08',
      },
    }
    repriced.cost_delta_pct = 0
    missing.cost_comparison = {
      status: 'unavailable',
      reason: 'Cost not compared: the price list is missing.',
    }
    const { doc, markdown, html, json } = copy(false, raw)
    for (const text of [markdown, html, json]) {
      assert.match(text, /2025-05-01/)
      assert.match(text, /2025-05-02/)
      assert.match(text, /model-prices-2026-12.json/)
      assert.match(text, /Repriced per 100 conversations: baseline \$0.700/)
      assert.match(
        text,
        /Repriced: \$0\.700 to \$0\.700; About the same as the baseline/,
      )
      assert.match(text, /Cost not compared/)
      assert.doesNotMatch(text, /customer-prices/)
    }
    const metric = (index: number) =>
      doc.compared[index].metrics.find((item) => item.key === 'cost_per_100')
    assert.equal(metric(0)?.raw, 0.09)
    assert.equal(metric(0)?.value, '$0.090')
    assert.equal(metric(1)?.change, null)
    assert.match(copy(true, raw).markdown, /customer-prices/)
    assert.match(copy(true).markdown, /Same price list/)
  })

  it('keeps every compared run and its verdict in each format', () => {
    const { doc, markdown, html, json } = copy(true)
    for (const [index, label, verdict] of [
      [1, 'Support agent v2', 'Within limits'],
      [2, 'Support agent v3', 'Regression'],
    ] as const) {
      const heading = `Compared run ${index}: ${label}: ${verdict}`
      assert.ok(markdown.includes(`## ${heading}`))
      assert.ok(html.includes(`>${heading}</h2>`))
      const run = JSON.parse(json).compared[index - 1]
      assert.equal(run.label, label)
      assert.equal(run.verdict.label, verdict)
    }
    assert.match(markdown, /Median latency rose 58\.3%/)
    assert.equal(doc.schema, 'foundry-agent-lab/benchmark-comparison-export')
    assert.equal(doc.schema_version, 1)
    assert.equal(doc.baseline.pass_rate.value, '83.3%')
  })

  it('hides names but keeps the runs apart', () => {
    const { doc, markdown, html, json } = copy(false)
    for (const text of [markdown, html, json]) {
      assert.doesNotMatch(
        text,
        /Support agent|lab-run-support|gpt-4\.1|lab-library-support|case-\d/,
      )
      for (const name of ['Baseline run', 'Compared run 1', 'Compared run 2'])
        assert.ok(text.includes(name))
    }
    assert.ok(markdown.includes('| Compared run 2 | Regression | 50% |'))
    assert.equal(
      comparisonFileName(doc, 'md').startsWith('comparison-report-redacted-'),
      true,
    )
  })

  it('gives a hidden case the same number in every run', () => {
    const named = copy(true).doc
    const hidden = copy(false).doc
    const numbers = new Map<string, string>()
    for (const [index, side] of [named.baseline, ...named.compared].entries()) {
      const other = [hidden.baseline, ...hidden.compared][index]
      side.cases.forEach((row, at) => {
        const number = other.cases[at].id
        assert.equal(numbers.get(row.id) ?? number, number)
        numbers.set(row.id, number)
      })
    }
    assert.equal(new Set(numbers.values()).size, numbers.size)
    assert.ok(numbers.size > 1)
  })

  it('hides short agent names and version suffixes that are not numbers', () => {
    const raw = structuredClone(fixtures.three)
    const [base, second, third] = raw.report.configs
    base.agent = 'HR'
    second.agent = 'IT'
    third.agent = 'support@private-name'
    const slice = '+0.0 percentage points over 6 paired distinct cases.'
    const drop =
      'injection pass rate fell by 10.0 points (separate safety signal; 3 repeats).'
    raw.report.comparisons[0].reasons = [
      `Overall: ${slice}`,
      `IT vs HR: ${slice}`,
      `IT vs HR: ${drop}`,
    ]
    // The rules name a run by its id here, and an id can be short too.
    const unanswered =
      '3 of 6 answers got no reply because of an error, too many to judge.'
    base.id = 'v1'
    raw.report.baseline_config_id = 'v1'
    raw.report.results[0].config_id = 'v1'
    for (const item of raw.report.comparisons) item.vs = 'v1'
    raw.report.comparisons[1].reasons = [
      `QA: ${slice}`,
      `HR: ${slice}`,
      `v1: ${unanswered}`,
    ]
    const { doc, markdown, html, json } = copy(false, raw)
    for (const text of [markdown, html, json])
      assert.doesNotMatch(text, /\b(IT|HR|QA|v1)\b|private-name/)
    assert.deepEqual(doc.compared[0].verdict.notes, [
      `Overall: ${slice}`,
      `Compared run 1 vs Baseline run: ${slice}`,
      `Compared run 1 vs Baseline run: ${drop}`,
    ])
    assert.deepEqual(doc.compared[1].verdict.notes, [
      `Agent group 1: ${slice}`,
      `Agent group 2: ${slice}`,
      `Baseline run: ${unanswered}`,
    ])
    assert.equal(doc.compared[1].version, null)
    third.agent = 'support@12'
    assert.equal(copy(false, raw).doc.compared[1].version, '12')
    assert.ok(copy(true, raw).markdown.includes(`IT vs HR: ${slice}`))
  })

  it('keeps errors apart from failed checks', () => {
    const raw = structuredClone(fixtures.three)
    const result = raw.report.results[1]
    result.failed_cases = [1, 2, 3].map((repeat) => ({
      case_id: 'case-1',
      category: 'grounded',
      repeat,
      reason: 'the agent did not answer in time',
      outcome: 'error_timeout',
    }))
    const timedOut = copy(true, raw).doc.compared[0]
    assert.deepEqual(
      timedOut.cases.map((row) => row.status),
      ['Not scored: Timed out'],
    )
    assert.ok(timedOut.kinds.every((kind) => kind.not_passed === 0))

    result.failed_cases[0].outcome = 'failed_check'
    const mixed = copy(true, raw).doc.compared[0]
    assert.equal(
      mixed.cases[0].status,
      'Failed; Not scored in 2 of 3 attempts: Timed out',
    )
    assert.equal(
      mixed.kinds.reduce((sum, kind) => sum + kind.not_passed, 0),
      1,
    )
    assert.match(
      comparisonToMarkdown(copy(true, raw).doc),
      /1 not passed, 1 with errors/,
    )
  })

  it('says whose method it is when runs were asked a different number of times', () => {
    const raw = structuredClone(fixtures.three)
    raw.report.results[2].repeats = 5
    const { doc } = copy(false, raw)
    assert.ok(
      doc.method.some((line) => /^Compared run 2: .*5 times/.test(line)),
    )
    assert.ok(doc.method.some((line) => /^Baseline run: .*3 times/.test(line)))
  })
})
