// Per-tab latency and model/router summaries. Uses erasable TypeScript only so
// `node --test` can import it directly.

import type { ModelObservation } from './model-observation.ts'
import type { Usage } from './token-usage.ts'

export const NOT_REPORTED_MODEL = 'Not reported'

export type SpecialistTimingStatus = 'completed' | 'failed' | 'incomplete'

export type SpecialistTiming = {
  id: string
  label: string
  elapsedMs: number
  status: SpecialistTimingStatus
}

export type TurnTimings = {
  totalMs: number
  triageMs?: number
  specialistMs?: number
  specialists?: SpecialistTiming[]
}

export type RawSpecialistTiming = {
  id: string
  label: string
  elapsed_ms: number
  status: SpecialistTimingStatus
}

export type RawTurnTimings = {
  total_ms: number
  triage_ms?: number
  specialist_ms?: number
  specialists?: RawSpecialistTiming[]
}

const VALID_SPECIALIST_STATUSES: readonly SpecialistTimingStatus[] = [
  'completed',
  'failed',
  'incomplete',
]

function nonNegativeNumber(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? value
    : undefined
}

function nonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim().length > 0
    ? value.trim()
    : undefined
}

export function parseTurnTimings(value: unknown): TurnTimings | undefined {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    return undefined
  const row = value as Record<string, unknown>
  const totalMs =
    nonNegativeNumber(row.total_ms) ?? nonNegativeNumber(row.totalMs)
  if (totalMs === undefined) return undefined
  const timings: TurnTimings = { totalMs }
  const triageMs =
    nonNegativeNumber(row.triage_ms) ?? nonNegativeNumber(row.triageMs)
  if (triageMs !== undefined) timings.triageMs = triageMs
  const specialistMs =
    nonNegativeNumber(row.specialist_ms) ?? nonNegativeNumber(row.specialistMs)
  if (specialistMs !== undefined) timings.specialistMs = specialistMs
  if (Array.isArray(row.specialists)) {
    const branches: SpecialistTiming[] = []
    for (const item of row.specialists) {
      if (!item || typeof item !== 'object' || Array.isArray(item)) continue
      const entry = item as Record<string, unknown>
      const id = nonEmptyString(entry.id)
      const label = nonEmptyString(entry.label)
      const elapsedMs =
        nonNegativeNumber(entry.elapsed_ms) ??
        nonNegativeNumber(entry.elapsedMs)
      const status = VALID_SPECIALIST_STATUSES.find(
        (candidate) => candidate === entry.status,
      )
      if (id && label && elapsedMs !== undefined && status) {
        branches.push({ id, label, elapsedMs, status })
      }
    }
    if (branches.length > 0) timings.specialists = branches
  }
  return timings
}

export function toRawTurnTimings(timings: TurnTimings): RawTurnTimings {
  const raw: RawTurnTimings = { total_ms: Math.round(timings.totalMs) }
  if (timings.triageMs !== undefined) {
    raw.triage_ms = Math.round(timings.triageMs)
  }
  if (timings.specialistMs !== undefined) {
    raw.specialist_ms = Math.round(timings.specialistMs)
  }
  if (timings.specialists?.length) {
    raw.specialists = timings.specialists.map((branch) => ({
      id: branch.id,
      label: branch.label,
      elapsed_ms: Math.round(branch.elapsedMs),
      status: branch.status,
    }))
  }
  return raw
}

export function slowestSpecialist(
  timings: TurnTimings | undefined,
): SpecialistTiming | null {
  if (!timings?.specialists?.length) return null
  let slowest = timings.specialists[0]
  for (let i = 1; i < timings.specialists.length; i += 1) {
    if (timings.specialists[i].elapsedMs > slowest.elapsedMs) {
      slowest = timings.specialists[i]
    }
  }
  return slowest
}

export function formatTurnTimings(
  timings: TurnTimings | undefined,
  options?: { includeSlowest?: boolean },
): string | null {
  if (!timings) return null
  const seconds = (ms: number) => `${(Math.max(0, ms) / 1000).toFixed(1)}s`
  const parts: string[] = []
  if (timings.triageMs !== undefined) {
    parts.push(`Triage ${seconds(timings.triageMs)}`)
  }
  if (timings.specialistMs !== undefined) {
    const isMulti = (timings.specialists?.length ?? 0) > 1
    const base = `${isMulti ? 'Specialists' : 'Specialist'} ${seconds(timings.specialistMs)}`
    const slowest =
      options?.includeSlowest && isMulti ? slowestSpecialist(timings) : null
    parts.push(
      slowest
        ? `${base} (slowest: ${slowest.label} ${seconds(slowest.elapsedMs)})`
        : base,
    )
  }
  return parts.length > 0 ? parts.join(' · ') : null
}

export type Measurement = {
  id: string
  agent: string
  agentId: string
  outcome: 'completed' | 'failed' | 'stopped' | 'timed-out'
  duration: number
  at: number
  reference?: string
  message?: string
  httpStatus?: number
  errorCode?: string
  routedViaAuto?: boolean
  routedTarget?: string
  toolCount?: number
  failedTools?: string[]
  usage?: Usage | null
  timings?: TurnTimings
  deployment?: string | null
  reportedModels?: string[]
  modelCalls?: ModelObservation['calls']
}

export type ModelSummary = {
  key: string
  deployment: string
  reportedModel: string
  count: number
  /** Percentage (0-100) of attributed completed requests. */
  share: number
  averageMs: number
  p90Ms: number
  inputTokens: number | null
  outputTokens: number | null
  totalTokens: number | null
  missingUsageCount: number
}

export function percentile(values: number[], fraction: number) {
  if (!values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  return sorted[
    Math.min(sorted.length - 1, Math.ceil(fraction * sorted.length) - 1)
  ]
}

export function reportedModelsFromObservation(
  observation: ModelObservation | null,
): string[] {
  if (!observation) return []
  const seen = new Set<string>()
  const models: string[] = []
  for (const call of observation.calls) {
    if (call.reported_model && !seen.has(call.reported_model)) {
      seen.add(call.reported_model)
      models.push(call.reported_model)
    }
  }
  return models
}

function uniqueReportedModels(reportedModels?: string[]): string[] {
  if (!reportedModels?.length) return []
  const seen = new Set<string>()
  const unique: string[] = []
  for (const model of reportedModels) {
    const trimmed = model.trim()
    if (trimmed && !seen.has(trimmed)) {
      seen.add(trimmed)
      unique.push(trimmed)
    }
  }
  return unique
}

export function hasModelAttribution(
  measurement: Pick<Measurement, 'deployment' | 'reportedModels'>,
): boolean {
  return (
    Boolean(measurement.deployment?.trim()) ||
    uniqueReportedModels(measurement.reportedModels).length > 0
  )
}

export function formatMeasurementModel(
  measurement: Pick<Measurement, 'deployment' | 'reportedModels'>,
): string {
  const deployment = measurement.deployment?.trim() || null
  const reported = uniqueReportedModels(measurement.reportedModels)
  if (!deployment && !reported.length) return '—'
  if (!deployment) return reported.join(', ')
  if (!reported.length) return deployment
  if (reported.length === 1 && reported[0] === deployment) return deployment
  return `${deployment} → ${reported.join(', ')}`
}

export function summarizeByModel(measurements: Measurement[]): ModelSummary[] {
  const attributed = measurements.filter(
    (item) => item.outcome === 'completed' && hasModelAttribution(item),
  )
  if (!attributed.length) return []

  const groups = new Map<
    string,
    {
      deployment: string
      reportedModel: string
      durations: number[]
      inputTokens: number
      outputTokens: number
      totalTokens: number
      measuredUsageCount: number
      missingUsageCount: number
    }
  >()

  for (const item of attributed) {
    const deployment = item.deployment?.trim() || NOT_REPORTED_MODEL
    const reported = uniqueReportedModels(item.reportedModels)
    const reportedModel = reported.length
      ? reported.join(', ')
      : NOT_REPORTED_MODEL
    const key = `${deployment}::${reportedModel}`
    let group = groups.get(key)
    if (!group) {
      group = {
        deployment,
        reportedModel,
        durations: [],
        inputTokens: 0,
        outputTokens: 0,
        totalTokens: 0,
        measuredUsageCount: 0,
        missingUsageCount: 0,
      }
      groups.set(key, group)
    }
    group.durations.push(item.duration)
    const usage = item.usage
    if (
      usage?.input_tokens != null &&
      usage.output_tokens != null &&
      usage.total_tokens != null
    ) {
      group.inputTokens += usage.input_tokens
      group.outputTokens += usage.output_tokens
      group.totalTokens += usage.total_tokens
      group.measuredUsageCount += 1
    } else {
      group.missingUsageCount += 1
    }
  }

  const totalCount = attributed.length
  return [...groups.entries()]
    .map(([key, group]) => {
      const count = group.durations.length
      const averageMs =
        group.durations.reduce((total, value) => total + value, 0) / count
      const p90Ms = percentile(group.durations, 0.9) ?? group.durations[0]
      return {
        key,
        deployment: group.deployment,
        reportedModel: group.reportedModel,
        count,
        share: (count / totalCount) * 100,
        averageMs,
        p90Ms,
        inputTokens: group.measuredUsageCount ? group.inputTokens : null,
        outputTokens: group.measuredUsageCount ? group.outputTokens : null,
        totalTokens: group.measuredUsageCount ? group.totalTokens : null,
        missingUsageCount: group.missingUsageCount,
      }
    })
    .sort(
      (a, b) =>
        b.count - a.count ||
        a.deployment.localeCompare(b.deployment) ||
        a.reportedModel.localeCompare(b.reportedModel),
    )
}
