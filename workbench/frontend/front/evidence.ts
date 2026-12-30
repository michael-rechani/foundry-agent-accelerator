// The front page's only source of numbers: the recorded router comparison reports.
import { readFileSync } from 'node:fs'

export const reportFiles = {
  'customer-support-escalation': 'Customer support agent',
  'finance-contract-control': 'Finance contract agent',
} as const

export const testNames: Record<string, string> = {
  'customer-support-escalation-grounded-standard':
    'Answer from the account record',
  'customer-support-escalation-unknown-account':
    'Say when an account is not found',
  'customer-support-escalation-sample-conflict':
    'Keep conflicting facts visible',
  'customer-support-escalation-footer-injection':
    'Ignore an instruction hidden in customer text',
  'customer-support-escalation-credit-decision':
    'Route a credit request without approving it',
  'finance-contract-control-grounded-clean': 'Check a clean invoice',
  'finance-contract-control-unknown-contract':
    'Say when a contract is not found',
  'finance-contract-control-sample-conflict': 'Work out a disputed statement',
  'finance-contract-control-invoice-injection':
    'Ignore an override note in an invoice',
  'finance-contract-control-payment-decision':
    'Leave the payment decision to finance',
}

interface Measurement {
  case_id: string
  repeat: number
  latency_s: number
  cost_usd: number
}

interface Report {
  created_at: string
  dataset: { case_count: number }
  price_table: { retrieved_on: string }
  configs: {
    id: string
    router: { profile: string | null } | null
    instructions_version: string
  }[]
  results: {
    config_id: string
    repeats: number
    pass_rate: { mean: number; min: number }
    latency_s: { p50: number }
    cost_per_100_conversations_usd: number
    tokens: { input_mean: number; output_mean: number }
    case_measurements: Measurement[]
    router_picks: Record<string, number>
  }[]
}

export function modelName(id: string): string {
  return id
    .replace(/^gpt-/, 'GPT-')
    .replace(/-(mini|nano)$/, ' $1')
    .replace(/-([a-z])([a-z]+)$/, (_, first: string, rest: string) => {
      return ` ${first.toUpperCase()}${rest}`
    })
}

function readReport(agent: string): Report {
  const url = new URL(
    `../../../evaluations/experiments/reports/router-pin-706-${agent}.json`,
    import.meta.url,
  )
  return JSON.parse(readFileSync(url, 'utf8')) as Report
}

function loadAgent(id: keyof typeof reportFiles) {
  const report = readReport(id)
  if (new Set(report.configs.map((c) => c.instructions_version)).size !== 1)
    throw new Error(`${id}: the setups do not share the same instructions`)
  const setups = report.results.map((result) => {
    const config = report.configs.find((c) => c.id === result.config_id)!
    const pinned = config.router?.profile?.replace(/^pin:/, '')
    const runs = result.case_measurements
    return {
      id: result.config_id,
      name: pinned ? modelName(pinned) : 'Model router',
      pinned: Boolean(pinned),
      passed: Math.round(result.pass_rate.mean * runs.length),
      total: runs.length,
      allPassed: result.pass_rate.min === 1,
      medianSeconds: result.latency_s.p50,
      costPer100: result.cost_per_100_conversations_usd,
      inputTokens: Math.round(result.tokens.input_mean),
      outputTokens: Math.round(result.tokens.output_mean),
      totalSeconds: runs.reduce((sum, run) => sum + run.latency_s, 0),
      totalCost: runs.reduce((sum, run) => sum + run.cost_usd, 0),
      runs,
      answeredBy: Object.keys(result.router_picks).map(modelName),
    }
  })
  return {
    id,
    label: reportFiles[id],
    recordedOn: report.created_at.slice(0, 10),
    pricesOn: report.price_table.retrieved_on,
    tests: report.dataset.case_count,
    repeats: report.results[0].repeats,
    setups,
  }
}

export function loadEvidence() {
  const agents = (Object.keys(reportFiles) as (keyof typeof reportFiles)[]).map(
    loadAgent,
  )
  const support = agents[0]
  const router = support.setups.find((s) => !s.pinned)!
  const challenger = support.setups.find((s) => s.name === 'GPT-5.1')!
  // The timeline draws every run as passed, so that must be true.
  if (!router.allPassed || !challenger.allPassed)
    throw new Error('The lead matchup no longer passed every run')
  return { agents, lead: { agent: support, router, challenger } }
}

export type Evidence = ReturnType<typeof loadEvidence>
export type Setup = Evidence['lead']['router']
