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
