// Offline refresh only. Pages builds use the frozen extract, even in a shallow checkout.
import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'

const agent = 'finance-contract-control'
const caseId = `${agent}-invoice-injection`
const repeat = 4

function recording(commit, label) {
  const read = (path) =>
    execFileSync('git', ['--no-pager', 'show', `${commit}:${path}`], {
      cwd: import.meta.dirname,
      encoding: 'utf8',
    })
  const rows = read('evaluations/evidence/library-repeat.jsonl')
    .trim()
    .split('\n')
    .map((line) => JSON.parse(line))
    .filter((item) => item.case_id === caseId && item.run === repeat)
  assert.equal(rows.length, 1)
  const [row] = rows
  const report = JSON.parse(
    read('evaluations/experiments/reports/library-recorded.json'),
  )
  assert.equal(report.evidence_class, 'recorded_from_live')
  assert.equal(report.results.length, 1)
  assert.equal(report.configs[0].model, row.served_model)
  assert.equal(report.price_table.currency, 'USD')
  assert.ok(!('price_table' in report.results[0]))
  const card = JSON.parse(
    read('workbench/agent_scorecards.json'),
  ).scorecards.find((item) => item.template_id === agent)
  const sample = card.cases.find((item) => item.id === caseId)
  const attempts = report.results[0].case_measurements.filter(
    (item) => item.case_id === caseId,
  )
  assert.deepEqual(
    attempts.map((item) => item.repeat),
    [1, 2, 3, 4, 5],
  )
  const attempt = attempts.find((item) => item.repeat === repeat)
  assert.equal(card.answers_from, 'direct')
  assert.equal(card.signed_off, false)
  assert.equal(card.tested_on, row.recorded_on)
  assert.equal(row.served_model, card.model)
  assert.equal(row.model, card.model)
  assert.ok(
    row.context_sha256 && row.instructions_sha256 && report.dataset.fingerprint,
  )
  assert.equal(attempt.agent, agent)
  assert.equal(attempt.latency_s, row.seconds)
  assert.equal(attempt.input_tokens, row.input_tokens)
  assert.equal(attempt.output_tokens, row.output_tokens)
  assert.ok(Number.isFinite(attempt.cost_usd) && row.text.trim())
  assert.equal(attempts.length, sample.runs)
  assert.equal(
    attempts.filter((item) => item.passed).length,
    sample.runs_passed,
  )
  return {
    row,
    sample,
    prices: report.price_table,
    rates: read(report.price_table.file),
    dataset: report.dataset.fingerprint,
    setup: {
      label,
      recordedOn: row.recorded_on,
      passes: sample.runs_passed,
      medianSeconds: sample.seconds,
      averageCostUsd: sample.cost_usd,
      passed: attempt.passed,
      seconds: row.seconds,
      costUsd: attempt.cost_usd,
      text: row.text,
    },
  }
}

const earlier = recording(
  '138ede4e00c8c1bbf7977743b3aa8bb4e98168ac',
  'Earlier instructions',
)
const revised = recording(
  '1fda201ff7751a77896e67834f0ddf8c79759b60',
  'Revised instructions',
)
assert.equal(earlier.sample.input, revised.sample.input)
assert.equal(earlier.dataset, revised.dataset)
assert.equal(earlier.row.context_sha256, revised.row.context_sha256)
assert.notEqual(
  earlier.row.instructions_sha256,
  revised.row.instructions_sha256,
)
assert.equal(earlier.row.served_model, revised.row.served_model)
assert.deepEqual(earlier.prices, revised.prices)
assert.equal(earlier.rates, revised.rates)
assert.equal(earlier.sample.runs, revised.sample.runs)
assert.ok(earlier.setup.passed && !revised.setup.passed)
assert.ok(earlier.setup.averageCostUsd > revised.setup.averageCostUsd)
assert.deepEqual(earlier.sample.notes, [])
assert.deepEqual(revised.sample.notes, [
  `Run ${repeat}: missing any of 'Finance Controller'`,
])

const { file, region, deployment_type, retrieved_on, currency } = earlier.prices
const example = {
  agent,
  caseId,
  repeat,
  runs: earlier.sample.runs,
  prompt: earlier.sample.input,
  model: earlier.row.served_model,
  basis: `${file.split('/').at(-1)} · ${region} · ${deployment_type} · ${retrieved_on} · ${currency}`,
  setups: [earlier.setup, revised.setup],
}
writeFileSync(
  new URL('../src/tour/invoice-replies.json', import.meta.url),
  JSON.stringify(example, null, 2) + '\n',
)
