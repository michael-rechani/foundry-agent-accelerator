import type { Usage } from './token-usage'
import type { Result } from './conversation-types'
import { isModelRouterDeployment } from './model-prices.ts'

export type ModelCall = {
  reported_model: string | null
  model_status: 'reported' | 'not_reported' | 'invalid'
  usage: Usage | null
}

export type ModelObservation = {
  deployment: string
  calls: ModelCall[]
}

const deploymentName = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/
const reportedModelName = /^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$/
// Must match the server's MAX_TOOL_ROUNDS + 1.
const maxCalls = 5
const record = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
const matchesExactly = (pattern: RegExp, value: string) =>
  pattern.exec(value)?.[0] === value
const tokenCount = (value: unknown): value is number | null =>
  value === null ||
  (typeof value === 'number' && Number.isSafeInteger(value) && value >= 0)

function observedUsage(value: unknown): Usage | null | undefined {
  if (value === null) return null
  if (!record(value)) return undefined
  const {
    input_tokens,
    output_tokens,
    total_tokens,
    cached_tokens,
    reasoning_tokens,
  } = value
  if (
    !tokenCount(input_tokens) ||
    !tokenCount(output_tokens) ||
    !tokenCount(total_tokens) ||
    !tokenCount(cached_tokens) ||
    !tokenCount(reasoning_tokens)
  )
    return undefined
  return {
    input_tokens,
    output_tokens,
    total_tokens,
    cached_tokens,
    reasoning_tokens,
  }
}

export function parseModelObservation(value: unknown): ModelObservation | null {
  if (
    !record(value) ||
    typeof value.deployment !== 'string' ||
    !matchesExactly(deploymentName, value.deployment) ||
    !Array.isArray(value.calls) ||
    value.calls.length < 1 ||
    value.calls.length > maxCalls
  )
    return null
  const calls: ModelCall[] = []
  for (const call of value.calls) {
    if (!record(call)) return null
    const { reported_model, model_status } = call
    if (
      model_status !== 'reported' &&
      model_status !== 'not_reported' &&
      model_status !== 'invalid'
    )
      return null
    let model: string | null
    if (model_status === 'reported') {
      if (
        typeof reported_model !== 'string' ||
        !matchesExactly(reportedModelName, reported_model)
      )
        return null
      model = reported_model
    } else {
      if (reported_model !== null) return null
      model = null
    }
    const usage = observedUsage(call.usage)
    if (usage === undefined) return null
    calls.push({
      reported_model: model,
      model_status,
      usage,
    })
  }
  return { deployment: value.deployment, calls }
}

export function readModelObservation(value: unknown) {
  const observation = parseModelObservation(value)
  return {
    observation,
    invalid: value !== undefined && value !== null && observation === null,
  }
}

export type ModelRoutingBadge = {
  deployment: string
  reportedModels: string[]
  distinctModels: string[]
  isRouted: boolean
  servedLabel: string
  text: string
  title: string
}

export function distinctReportedModels(
  observation: ModelObservation | null,
): string[] {
  if (!observation) return []
  const seen = new Set<string>()
  const models: string[] = []
  for (const call of observation.calls) {
    if (
      call.model_status === 'reported' &&
      call.reported_model &&
      !seen.has(call.reported_model)
    ) {
      seen.add(call.reported_model)
      models.push(call.reported_model)
    }
  }
  return models
}

// Formats a truthful inline model badge from service-reported call details.
// Never invents a routed model name when the service did not report one that
// differs from the requested deployment.
export function formatModelRoutingBadge(
  observation: ModelObservation,
  options?: { stored?: boolean },
): ModelRoutingBadge {
  const deployment = observation.deployment
  const reportedModels = distinctReportedModels(observation)
  const distinctModels = reportedModels.filter((model) => model !== deployment)
  const isRouted = distinctModels.length > 0
  const servedLabel =
    distinctModels.length > 1
      ? `${distinctModels[0]} + ${distinctModels.length - 1} more`
      : (distinctModels[0] ?? '')
  const text = isRouted ? `${deployment} \u2192 ${servedLabel}` : deployment
  const storedNote = options?.stored
    ? ' Saved values are not reverified after reopening.'
    : ''
  const title =
    reportedModels.length > 0
      ? `Requested deployment: ${deployment}. Service reported: ${reportedModels.join(', ')}. A reported name may be an alias.${storedNote}`
      : `Requested deployment: ${deployment}. Underlying model not reported by service.${storedNote}`
  return {
    deployment,
    reportedModels,
    distinctModels,
    isRouted,
    servedLabel,
    text,
    title,
  }
}

export function summarizeConversationRouting(
  deployment: string,
  results: readonly Pick<Result, 'model_observation' | 'routing'>[],
) {
  const replies = results.map(({ model_observation: observation, routing }) => {
    const observedDeployment = observation?.deployment
    // Parallel specialist observations are flattened, not a single call sequence.
    if (routing?.action === 'multi') {
      return {
        kind: 'multi' as const,
        deployment: observedDeployment,
        models: distinctReportedModels(observation ?? null).filter(
          (model) => !isModelRouterDeployment(model),
        ),
      }
    }
    const finalCall = observation?.calls.at(-1)
    const answeringModel =
      finalCall?.model_status === 'reported' &&
      finalCall.reported_model &&
      !isModelRouterDeployment(finalCall.reported_model)
        ? finalCall.reported_model
        : 'not reported'
    const toolModels = observation
      ? distinctReportedModels({
          ...observation,
          calls: observation.calls.slice(0, -1),
        }).filter((model) => !isModelRouterDeployment(model))
      : []
    return {
      kind: 'single' as const,
      deployment: observedDeployment,
      answeringModel,
      toolModels,
    }
  })
  const last = replies.at(-1)
  let summary = 'See which model answers'
  if (last?.kind === 'multi') {
    summary =
      last.models.length > 1
        ? 'Several models (last reply)'
        : last.models.length === 1
          ? 'See multi-specialist models'
          : 'not reported (multi-specialist reply)'
  } else if (last) {
    summary =
      last.deployment && last.deployment !== deployment
        ? 'See reply models'
        : `${last.answeringModel} (last reply)`
  }
  return { summary, replies }
}
