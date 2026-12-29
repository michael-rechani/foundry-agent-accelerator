// Reference Azure Retail Prices snapshot (westus3, Global Standard, 2026-12-08).
// Kept in lockstep with workbench/benchmark_core/data/model-prices-2026-12.json via unit/model-prices.test.ts.
// Uses erasable TypeScript only so `node --test` can import it directly.

import type { Measurement } from './performance-stats.ts'
import { estimateCost, type Rates, type Usage } from './token-usage.ts'

export type ReferenceModelPrice = {
  model: string
  version: string
  lifecycle: 'GenerallyAvailable' | 'Legacy' | 'Deprecating'
  deprecationDate: string | null
  routedByDefault: boolean
  input: number
  cachedInput: number | null
  output: number
}

export type VoiceLiveReferencePrice = {
  model: string
  version: string | null
  apiVersion: string
  lifecycle: 'GenerallyAvailable'
  deprecationDate: string | null
  textInput: number | null
  textCachedInput: number | null
  textOutput: number | null
  audioInput: number | null
  audioCachedInput: number | null
  audioOutput: number | null
  audioPerHourUsd: number | null
}

export type ReferenceCostRow = {
  model: string
  deployment: string
  calls: number
  inputTokens: number
  cachedTokens: number
  outputTokens: number
  tokenCostUsd: number
  routingFeeUsd: number
  totalCostUsd: number
}

export type ReferenceCostSummary = {
  rows: ReferenceCostRow[]
  pricedCalls: number
  tokenCostUsd: number
  routingFeeUsd: number
  totalCostUsd: number
  unattributedRequests: number
  missingUsageCalls: number
  unpricedModels: string[]
}

export const REFERENCE_PRICE_SNAPSHOT = {
  currency: 'USD',
  unit: 'per 1M tokens',
  retrievedOn: '2026-12-08',
  source: 'https://prices.azure.com/api/retail/prices',
  region: 'westus3',
  deploymentType: 'Global Standard',
  routerModel: 'model-router',
  routerVersion: '2025-11-18',
  routerFeePerMillionInputUsd: 0.14,
} as const

export const REFERENCE_MODEL_PRICES: readonly ReferenceModelPrice[] = [
  {
    model: 'gpt-4o-mini',
    version: '2024-07-18',
    lifecycle: 'Deprecating',
    deprecationDate: '2027-04-14',
    routedByDefault: true,
    input: 0.15,
    cachedInput: 0.075,
    output: 0.6,
  },
  {
    model: 'gpt-4.1-nano',
    version: '2025-04-14',
    lifecycle: 'Legacy',
    deprecationDate: '2027-04-14',
    routedByDefault: true,
    input: 0.1,
    cachedInput: 0.025,
    output: 0.4,
  },
  {
    model: 'gpt-4.1-mini',
    version: '2025-04-14',
    lifecycle: 'Legacy',
    deprecationDate: '2027-04-14',
    routedByDefault: true,
    input: 0.4,
    cachedInput: 0.1,
    output: 1.6,
  },
  {
    model: 'gpt-4.1',
    version: '2025-04-14',
    lifecycle: 'Legacy',
    deprecationDate: '2027-04-14',
    routedByDefault: true,
    input: 2.0,
    cachedInput: 0.5,
    output: 8.0,
  },
  {
    model: 'gpt-5-nano',
    version: '2025-08-07',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-02-09',
    routedByDefault: false,
    input: 0.05,
    cachedInput: 0.005,
    output: 0.4,
  },
  {
    model: 'gpt-5-mini',
    version: '2025-08-07',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-07-13',
    routedByDefault: true,
    input: 0.25,
    cachedInput: 0.025,
    output: 2.0,
  },
  {
    model: 'gpt-5',
    version: '2025-08-07',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-02-09',
    routedByDefault: false,
    input: 1.25,
    cachedInput: 0.125,
    output: 10.0,
  },
  {
    model: 'gpt-5.1',
    version: '2025-11-13',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-07-13',
    routedByDefault: true,
    input: 1.25,
    cachedInput: 0.125,
    output: 10.0,
  },
  {
    model: 'gpt-5.2',
    version: '2025-12-11',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-06-08',
    routedByDefault: false,
    input: 1.75,
    cachedInput: 0.175,
    output: 14.0,
  },
  {
    model: 'gpt-5.4-nano',
    version: '2026-03-17',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-09-21',
    routedByDefault: true,
    input: 0.2,
    cachedInput: 0.02,
    output: 1.25,
  },
  {
    model: 'gpt-5.4-mini',
    version: '2026-03-17',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-09-21',
    routedByDefault: true,
    input: 0.75,
    cachedInput: 0.075,
    output: 4.5,
  },
  {
    model: 'gpt-5.4',
    version: '2026-03-05',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-09-02',
    routedByDefault: false,
    input: 2.5,
    cachedInput: 0.25,
    output: 15.0,
  },
  {
    model: 'gpt-5.5',
    version: '2026-04-24',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-10-26',
    routedByDefault: false,
    input: 5.0,
    cachedInput: 0.5,
    output: 30.0,
  },
  {
    model: 'gpt-5.6-luna',
    version: '2026-07-09',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2028-01-11',
    routedByDefault: true,
    input: 0.2,
    cachedInput: 0.02,
    output: 1.2,
  },
  {
    model: 'gpt-5.6-terra',
    version: '2026-07-09',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2028-01-11',
    routedByDefault: false,
    input: 2.0,
    cachedInput: 0.2,
    output: 12.0,
  },
  {
    model: 'gpt-5.6-sol',
    version: '2026-07-09',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2028-01-11',
    routedByDefault: false,
    input: 4.0,
    cachedInput: 0.4,
    output: 20.0,
  },
  {
    model: 'gpt-6-luna',
    version: '2026-09-22',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2028-03-11',
    routedByDefault: true,
    input: 0.1,
    cachedInput: 0.01,
    output: 0.5,
  },
  {
    model: 'gpt-6-sol',
    version: '2026-09-22',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2028-03-11',
    routedByDefault: true,
    input: 2.0,
    cachedInput: 0.2,
    output: 10.0,
  },
  {
    model: 'gpt-6-astra',
    version: '2026-09-03',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2028-01-11',
    routedByDefault: false,
    input: 10.0,
    cachedInput: 1.0,
    output: 50.0,
  },
  {
    model: 'gpt-6.1-terra',
    version: '2026-10-26',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-10-26',
    routedByDefault: true,
    input: 1.0,
    cachedInput: 0.05,
    output: 5.0,
  },
  {
    model: 'gpt-6.1-sol',
    version: '2026-09-29',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2028-03-11',
    routedByDefault: true,
    input: 2.0,
    cachedInput: 0.1,
    output: 10.0,
  },
  {
    model: 'gpt-6.2-sol',
    version: '2026-11-17',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: null,
    routedByDefault: false,
    input: 2.0,
    cachedInput: 0.1,
    output: 10.0,
  },
  {
    model: 'gpt-6.2-astra',
    version: '2026-11-17',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: null,
    routedByDefault: false,
    input: 8.0,
    cachedInput: 0.4,
    output: 40.0,
  },
  {
    model: 'gpt-oss-120b',
    version: '1',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-09-15',
    routedByDefault: true,
    input: 0.15,
    cachedInput: null,
    output: 0.6,
  },
  {
    model: 'Llama-4-Maverick-17B-128E-Instruct-FP8',
    version: '1',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2099-06-03',
    routedByDefault: true,
    input: 0.25,
    cachedInput: null,
    output: 1.0,
  },
  {
    model: 'DeepSeek-V3.2',
    version: '1',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-11-02',
    routedByDefault: true,
    input: 0.58,
    cachedInput: null,
    output: 1.68,
  },
  {
    model: 'DeepSeek-V4-Flash',
    version: '2026-04-23',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: null,
    routedByDefault: false,
    input: 0.19,
    cachedInput: 0.028,
    output: 0.51,
  },
  {
    model: 'DeepSeek-V4-Pro',
    version: '2026-04-23',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: null,
    routedByDefault: false,
    input: 1.74,
    cachedInput: 0.145,
    output: 3.48,
  },
  {
    model: 'grok-4-1-fast-reasoning',
    version: '1',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2099-12-31',
    routedByDefault: true,
    input: 0.2,
    cachedInput: null,
    output: 0.5,
  },
  {
    model: 'grok-4.7',
    version: '1',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: null,
    routedByDefault: false,
    input: 2.0,
    cachedInput: 0.5,
    output: 6.0,
  },
] as const

export const VOICE_LIVE_REFERENCE_PRICES: readonly VoiceLiveReferencePrice[] = [
  {
    model: 'gpt-realtime-2.1',
    version: '2026-07-07',
    apiVersion: '2026-07-15',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-07-31',
    textInput: 4.0,
    textCachedInput: 0.4,
    textOutput: 24.0,
    audioInput: 32.0,
    audioCachedInput: 0.4,
    audioOutput: 64.0,
    audioPerHourUsd: null,
  },
  {
    model: 'gpt-realtime-2.1-mini',
    version: '2026-07-07',
    apiVersion: '2026-07-15',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: '2027-07-31',
    textInput: 0.6,
    textCachedInput: 0.06,
    textOutput: 2.4,
    audioInput: 10.0,
    audioCachedInput: 0.3,
    audioOutput: 20.0,
    audioPerHourUsd: null,
  },
  {
    model: 'mai-transcribe-2',
    version: null,
    apiVersion: '2026-07-15',
    lifecycle: 'GenerallyAvailable',
    deprecationDate: null,
    textInput: null,
    textCachedInput: null,
    textOutput: null,
    audioInput: null,
    audioCachedInput: null,
    audioOutput: null,
    audioPerHourUsd: 0.54,
  },
] as const

const PRICE_BY_LOWER = new Map<string, ReferenceModelPrice>(
  REFERENCE_MODEL_PRICES.map((entry) => [entry.model.toLowerCase(), entry]),
)

const MODEL_DATE_SUFFIX = /-(?:20\d{2}-\d{2}-\d{2}|\d{4})$/

export function lookupReferenceModelPrice(
  modelName: string | null | undefined,
): ReferenceModelPrice | null {
  if (!modelName) return null
  const trimmed = modelName.trim()
  if (!trimmed) return null
  const exact = PRICE_BY_LOWER.get(trimmed.toLowerCase())
  if (exact) return exact
  const stripped = trimmed.replace(MODEL_DATE_SUFFIX, '')
  return PRICE_BY_LOWER.get(stripped.toLowerCase()) ?? null
}

export function ratesFromReferencePrice(price: ReferenceModelPrice): Rates {
  return price.cachedInput === null
    ? { input: price.input, output: price.output }
    : {
        input: price.input,
        output: price.output,
        cachedInput: price.cachedInput,
      }
}

export function isModelRouterDeployment(
  deployment: string | null | undefined,
): boolean {
  if (!deployment) return false
  const lower = deployment.trim().toLowerCase()
  return lower === 'model-router' || lower.startsWith('model-router-')
}

function hasCompleteTokens(
  usage: Usage | null | undefined,
): usage is Usage & { input_tokens: number; output_tokens: number } {
  return usage?.input_tokens != null && usage.output_tokens != null
}

export function summarizeReferenceCosts(
  measurements: Measurement[],
): ReferenceCostSummary {
  const groups = new Map<string, ReferenceCostRow>()
  const unpriced = new Set<string>()
  let pricedCalls = 0
  let tokenCostUsd = 0
  let routingFeeUsd = 0
  let unattributedRequests = 0
  let missingUsageCalls = 0

  const addPricedCall = (
    deployment: string,
    rawModel: string,
    usage: Usage & { input_tokens: number; output_tokens: number },
  ) => {
    const price = lookupReferenceModelPrice(rawModel)
    if (!price) {
      unpriced.add(rawModel)
      return
    }
    const cachedTokens = Math.min(usage.cached_tokens ?? 0, usage.input_tokens)
    const callTokenCost = estimateCost(
      {
        input: usage.input_tokens,
        output: usage.output_tokens,
        cached: cachedTokens,
      },
      ratesFromReferencePrice(price),
    )
    const callRoutingFee = isModelRouterDeployment(deployment)
      ? (usage.input_tokens *
          REFERENCE_PRICE_SNAPSHOT.routerFeePerMillionInputUsd) /
        1_000_000
      : 0
    const key = `${deployment}::${price.model}`
    let row = groups.get(key)
    if (!row) {
      row = {
        model: price.model,
        deployment,
        calls: 0,
        inputTokens: 0,
        cachedTokens: 0,
        outputTokens: 0,
        tokenCostUsd: 0,
        routingFeeUsd: 0,
        totalCostUsd: 0,
      }
      groups.set(key, row)
    }
    row.calls += 1
    row.inputTokens += usage.input_tokens
    row.cachedTokens += cachedTokens
    row.outputTokens += usage.output_tokens
    row.tokenCostUsd += callTokenCost
    row.routingFeeUsd += callRoutingFee
    row.totalCostUsd += callTokenCost + callRoutingFee
    pricedCalls += 1
    tokenCostUsd += callTokenCost
    routingFeeUsd += callRoutingFee
  }

  for (const item of measurements) {
    if (item.outcome !== 'completed') continue
    const deployment = item.deployment?.trim() || ''

    if (item.modelCalls?.length) {
      for (const call of item.modelCalls) {
        if (!call.reported_model) {
          unattributedRequests += 1
          continue
        }
        if (!hasCompleteTokens(call.usage)) {
          missingUsageCalls += 1
          continue
        }
        addPricedCall(
          deployment || call.reported_model,
          call.reported_model,
          call.usage,
        )
      }
      continue
    }

    const reported = (item.reportedModels ?? [])
      .map((model) => model.trim())
      .filter(Boolean)
    const uniqueReported = [...new Set(reported)]
    if (uniqueReported.length > 1) {
      unattributedRequests += 1
      continue
    }
    const targetModel =
      uniqueReported[0] ??
      (deployment && !isModelRouterDeployment(deployment) ? deployment : '')
    if (!targetModel) {
      unattributedRequests += 1
      continue
    }
    if (!hasCompleteTokens(item.usage)) {
      missingUsageCalls += 1
      continue
    }
    addPricedCall(deployment || targetModel, targetModel, item.usage)
  }

  const rows = [...groups.values()].sort(
    (a, b) =>
      b.totalCostUsd - a.totalCostUsd ||
      a.model.localeCompare(b.model) ||
      a.deployment.localeCompare(b.deployment),
  )

  return {
    rows,
    pricedCalls,
    tokenCostUsd,
    routingFeeUsd,
    totalCostUsd: tokenCostUsd + routingFeeUsd,
    unattributedRequests,
    missingUsageCalls,
    unpricedModels: [...unpriced].sort((a, b) => a.localeCompare(b)),
  }
}
