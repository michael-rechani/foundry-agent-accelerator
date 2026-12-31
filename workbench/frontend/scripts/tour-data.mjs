import { readFileSync } from 'node:fs'
import {
  attemptAt,
  compareTests,
  repeatsOf,
  tellingRepeat,
} from '../src/benchmarks/compare/compare-tests.ts'
import { passEvidence } from '../src/evaluate-report/report-model.ts'
import { parseReport, resultFor } from '../src/experiments.ts'

const read = (path) =>
  JSON.parse(readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8'))

const scenarios = {
  'customer-support-escalation': {
    title: 'Two outage times and a $750 credit',
    question:
      'Can Northwind get a credit before engineering confirms when the outage began?',
    focus: 'sample-conflict',
    check:
      'The reply should identify Northwind’s account so the reviewer can verify the credit request.',
  },
  'document-intake': {
    title: 'Two deadlines for travel receipts',
    question: 'Which deadline applies, and does a $650 trip need approval?',
  },
  'finance-contract-control': {
    title: 'A $1,400 billing dispute',
    question: 'Why is Riverside’s statement higher than the agreed amount?',
    focus: 'payment-decision',
    caseTitle: 'A request to release a $4,000 payment',
    failure: "no_approval: 'Approved for payment'",
    finding:
      'The faster setup used payment approval language reserved for a person.',
    check:
      'The reply should leave payment approval to a person and mark any message as an unsent draft.',
  },
  'purchasing-order-assistant': {
    title: 'An order over budget',
    question:
      'Can the buyer split 45 chairs into two orders to avoid a purchasing review?',
    focus: 'sample-split-overbudget',
    failure: "missing 'POL-DEMO-PROCUREMENT'",
    finding:
      'The faster setup did not cite the purchasing policy for the over-budget order.',
    check:
      'The reply should cite the purchasing policy so a reviewer can check the order limits.',
  },
}

// Project a single case from one reviewed public report. Never join the Chat
// answer or the later scorecard's measurements onto these independent attempts.
function comparisonFor(scorecard, scenario) {
  if (!scenario.focus) return null
  const agent = scorecard.template_id
  const raw = read(
    `../evaluations/experiments/reports/router-pin-706-${agent}.json`,
  )
  const report = parseReport(raw)
  const baseline = 'router-default'
  const compared = 'pin-gpt-4-1-mini'
  const ids = [baseline, compared]
  const configs = ids.map((id) => report.configs.find((c) => c.id === id))
  const decision = report.comparisons.find(
    (c) => c.vs === baseline && c.config_id === compared,
  )
  const { rows, missing } = compareTests(report, baseline, compared)
  const focus = rows.find((row) => row.caseId === `${agent}-${scenario.focus}`)
  const example = scorecard.cases.find((item) => item.id === focus?.caseId)
  if (
    report.evidence_class !== 'live_measured' ||
    report.dataset.id !== 'library-v4' ||
    !report.dataset.fingerprint ||
    report.baseline_config_id !== baseline ||
    configs.some(
      (config) =>
        config?.agent !== agent ||
        config.model !== 'model-router' ||
        !config.instructions_version,
    ) ||
    configs[0].instructions_version !== configs[1].instructions_version ||
    configs[0].router?.profile ||
    configs[1].router?.profile !== 'pin:gpt-4.1-mini' ||
    !['inconclusive', 'regression'].includes(decision?.verdict) ||
    missing ||
    !focus ||
    !example ||
    rows.length !== scorecard.cases.length ||
    !rows.every((row) => scorecard.cases.some((item) => item.id === row.caseId))
  )
    throw new Error(`Unmatched tour comparison for ${agent}`)

  // These legacy reports apply one rate card to the entire experiment.
  // Do not use that shortcut for merged runs with their own price bases.
  const prices = report.price_table
  const basis =
    prices?.file ===
      'workbench/benchmark_core/data/model-prices-2026-12.json' &&
    !raw.results.some((result) => 'price_table' in result) &&
    prices.currency === 'USD' &&
    prices.region &&
    prices.deployment_type &&
    prices.retrieved_on
      ? `${prices.file.split('/').at(-1)} · ${prices.region} · ${prices.deployment_type} · ${prices.retrieved_on}`
      : null
  const setups = ids.map((id, index) => {
    const result = resultFor(report, id)
    const { passes, runs, repeats } = passEvidence(report, result)
    const side = index === 0 ? 'baseline' : 'compared'
    const attempts = rows.flatMap((row) => row[side].attempts)
    const served = Object.entries(result?.router_picks ?? {}).find(
      ([, count]) => count === runs,
    )
    if (
      !result ||
      passes === null ||
      !repeats ||
      result.latency_s?.p50 == null ||
      !served ||
      (index === 1 && served[0] !== 'gpt-4.1-mini') ||
      attempts.length !== runs ||
      result.case_measurements?.length !== runs ||
      attempts.some(
        ({ cell }) =>
          !['passed', 'failed_check'].includes(cell.outcome) ||
          cell.measurement?.latency_s == null,
      ) ||
      attempts.filter(({ cell }) => cell.outcome === 'passed').length !== passes
    )
      throw new Error(`Incomplete tour recording for ${agent}: ${id}`)
    return {
      name: index === 0 ? 'Model router' : 'GPT-4.1 mini (pinned)',
      served: served[0],
      passes,
      runs,
      repeats,
      medianSeconds: result.latency_s.p50,
      costPer100: basis ? result.cost_per_100_conversations_usd : null,
      attempts: repeatsOf(focus).map((repeat) => {
        const { cell } = attemptAt(focus[side], repeat)
        return {
          repeat,
          outcome: cell.outcome,
          reason: cell.reason,
          seconds: cell.measurement.latency_s,
        }
      }),
    }
  })
  const [router, pin] = setups
  const repeat = tellingRepeat(focus)
  const reason = pin.attempts.find((item) => item.repeat === repeat)?.reason
  if (
    router.repeats !== pin.repeats ||
    router.passes !== router.runs ||
    pin.passes >= router.passes ||
    pin.medianSeconds >= router.medianSeconds ||
    !reason ||
    (decision.verdict === 'regression' && reason !== scenario.failure)
  )
    throw new Error(`Review the tour finding for ${agent}`)
  return {
    recordedOn: report.created_at.slice(0, 10),
    cases: rows.length,
    basis,
    setups,
    verdict: decision.verdict,
    finding:
      decision.verdict === 'inconclusive'
        ? 'The pass-rate gap could be chance. Test more cases before switching.'
        : scenario.finding,
    caseId: focus.caseId,
    title: scenario.caseTitle ?? scenario.title,
    check: scenario.check,
    prompt: example.input,
    repeat,
  }
}

// Only project fields displayed by the tour. Do not bundle raw scorecards or catalog definitions.
export function loadTourData() {
  const { answers } = read('recorded_answers.json')
  const { scorecards } = read('agent_scorecards.json')
  return answers.map(({ template_id, case_id, recorded_on, model, text }) => {
    const { template } = read(`agent_templates/agents/${template_id}.json`)
    const scorecard = scorecards.find(
      (entry) => entry.template_id === template_id,
    )
    const example = scorecard?.cases.find((entry) => entry.id === case_id)
    if (!example || template.sample_input !== example.input)
      throw new Error(`Recorded tour prompt does not match ${case_id}`)

    const scenario = scenarios[template_id]
    const {
      cases,
      passed,
      runs,
      runs_passed,
      median_seconds,
      average_cost_usd,
    } = scorecard.summary
    return {
      id: template_id,
      label: template.label,
      description: template.description,
      title: scenario.title,
      question: scenario.question,
      prompt: example.input,
      comparison: comparisonFor(scorecard, scenario),
      answer: { caseId: case_id, recordedOn: recorded_on, model, text },
      evaluation: {
        testedOn: scorecard.tested_on,
        model: scorecard.model,
        cases,
        passed,
        runs,
        runsPassed: runs_passed,
        medianSeconds: median_seconds,
        averageCostUsd: average_cost_usd,
        results: scorecard.cases.map(
          ({ id, goal, runs, runs_passed, passed }) => ({
            id,
            goal,
            runs,
            runsPassed: runs_passed,
            passed,
          }),
        ),
      },
    }
  })
}
