// Trace one case without reading question or answer text.
// Uses erasable TypeScript only so `node --test` can import it directly.
import type { Usage } from '../token-usage.ts'
import {
  traceTicks,
  type Trace,
  type TraceBasis,
  type TraceStatus,
  type TraceStep,
} from '../chat/trace/trace-model.ts'
import {
  checkLabels as checkNames,
  type CheckName,
  type ExperimentConfig,
  type ExperimentResult,
} from '../experiments.ts'
import {
  caseName,
  heatmapLabels,
  isBlockedReason,
  isError,
  isHeatmapError,
  runsSentence,
  type CaseOutcome,
  type HeatmapCell,
} from './report-model.ts'

export type CaseTraceContext = {
  kindTitle: string
  model: string | null
  result: ExperimentResult | null
}

export function caseTraceContext(
  config: ExperimentConfig | undefined,
  result: ExperimentResult | null,
  kindTitle: string,
): CaseTraceContext {
  const model = config?.model.trim()
  return {
    kindTitle,
    model: model && model.toLowerCase() !== 'unknown' ? model : null,
    result,
  }
}

// The UI groups failures across repeats. Never borrow a passing or blocked
// repeat's measurements for a failure with the same case id.
function failedMeasurement(
  outcome: CaseOutcome,
  result: ExperimentResult | null,
) {
  if (!result?.case_measurements) return
  const repeats = new Set(
    result.failed_cases
      .filter(
        (item) =>
          item.case_id === outcome.caseId &&
          item.category === outcome.category &&
          !isBlockedReason(item.reason) &&
          isError(item) === (outcome.status === 'error'),
      )
      .map((item) => item.repeat ?? (result.repeats === 1 ? 1 : null)),
  )
  return result.case_measurements.find(
    (item) =>
      item.case_id === outcome.caseId &&
      item.category === outcome.category &&
      repeats.has(item.repeat),
  )
}

const checkLabels = {
  failed: 'Did not pass',
  blocked: 'Blocked by content filter',
  both: 'Did not pass, and blocked in some repeats',
  error: 'Not scored',
} as const

const base: Pick<
  TraceStep,
  | 'parentId'
  | 'depth'
  | 'childIds'
  | 'model'
  | 'startMs'
  | 'startBasis'
  | 'durationMs'
  | 'durationBasis'
  | 'usage'
  | 'costUsd'
  | 'receipt'
> = {
  parentId: 'turn',
  depth: 1,
  childIds: [],
  model: null,
  startMs: null,
  startBasis: 'none',
  durationMs: null,
  durationBasis: 'none',
  usage: null,
  costUsd: null,
  receipt: null,
}

type CaseSteps = {
  name: string
  detail: string
  durationMs: number | null
  basis: TraceBasis
  status: TraceStatus
  statusLabel: string
  usage: Usage | null
  costUsd: number | null
  agent: Pick<TraceStep, 'name' | 'detail' | 'model' | 'status' | 'statusLabel'>
  checkDetail: string
  checks?: { check: CheckName; passed: boolean }[]
}

// The steps a report can show for one case: the question, the request and its checks.
function caseSteps({
  name,
  detail,
  durationMs,
  basis,
  status,
  statusLabel,
  usage,
  costUsd,
  agent,
  checkDetail,
  checks = [],
}: CaseSteps): TraceStep[] {
  return [
    {
      ...base,
      id: 'turn',
      parentId: null,
      depth: 0,
      childIds: ['question', 'agent', 'check'],
      kind: 'turn',
      name,
      detail,
      startMs: 0,
      startBasis: 'measured',
      durationMs,
      durationBasis: basis,
      status,
      statusLabel,
      usage,
      costUsd,
    },
    {
      ...base,
      id: 'question',
      kind: 'question',
      name: 'Question asked',
      detail: 'The question text is not shown on this page.',
      startMs: 0,
      startBasis: 'measured',
      status: 'ok',
      statusLabel: 'Asked',
    },
    {
      ...base,
      ...agent,
      id: 'agent',
      kind: 'agent',
      startMs: 0,
      startBasis: 'measured',
      durationMs,
      durationBasis: basis,
      usage,
      costUsd,
    },
    {
      ...base,
      id: 'check',
      kind: 'check',
      childIds: checks.map(({ check }) => `check-${check}`),
      name: 'Check result',
      detail: checkDetail,
      startMs: durationMs,
      startBasis: basis,
      status,
      statusLabel,
    },
    ...checks.map(({ check, passed }): TraceStep => ({
      ...base,
      id: `check-${check}`,
      parentId: 'check',
      depth: 2,
      kind: 'check',
      name: checkNames[check],
      detail: null,
      status: passed ? 'ok' : 'error',
      statusLabel: passed ? 'Passed' : 'Did not pass',
    })),
  ]
}

const usageOf = (
  input: number | null | undefined,
  output: number | null | undefined,
): Usage | null =>
  input != null || output != null
    ? {
        input_tokens: input == null ? null : Math.round(input),
        output_tokens: output == null ? null : Math.round(output),
        total_tokens:
          input == null || output == null ? null : Math.round(input + output),
        cached_tokens: null,
        reasoning_tokens: null,
      }
    : null

export function buildCaseTrace(
  outcome: CaseOutcome,
  context: CaseTraceContext,
): Trace {
  const blockedOnly = outcome.status === 'blocked'
  const errorOnly = outcome.status === 'error'
  const status: TraceStatus = blockedOnly ? 'blocked' : 'error'
  const statusLabel = checkLabels[outcome.status]
  // With no answer to average over, only the case's own measurements are shown.
  const result = blockedOnly || errorOnly ? null : context.result
  const row = blockedOnly
    ? undefined
    : failedMeasurement(outcome, context.result)
  const latency = row ? row.latency_s : result?.latency_s?.p50
  const durationMs = latency == null ? null : latency * 1000
  const totalMs = durationMs ?? 0
  const basis = durationMs == null ? 'none' : row ? 'measured' : 'average'
  const input = row ? row.input_tokens : result?.tokens?.input_mean
  const output = row ? row.output_tokens : result?.tokens?.output_mean
  const usage = usageOf(input, output)
  const cost = result?.cost_per_100_conversations_usd
  const costUsd = row ? row.cost_usd : cost == null ? null : cost / 100
  const noFigures = durationMs == null && !usage && costUsd == null
  const repeat = row && result && result.repeats > 1 ? row.repeat : null
  const source = blockedOnly
    ? 'The content filter stopped the question before the agent answered.'
    : errorOnly
      ? 'No complete answer came back, so no check was run.'
      : noFigures
        ? 'No time, tokens or cost were recorded for this case.'
        : row
          ? `Figures are for this case${repeat ? `, repeat ${repeat}` : ''}.`
          : 'Case measurements not recorded. Figures show the run median for time and averages for tokens and cost.'
  const reasons =
    outcome.reasons.length > 0
      ? outcome.reasons.join(' ')
      : 'The report gives no reason.'
  const steps = caseSteps({
    name: repeat ? `Test case · Repeat ${repeat}` : 'Test case',
    detail: `${caseName(outcome.caseId)} · ${context.kindTitle}`,
    durationMs,
    basis,
    status,
    statusLabel,
    usage,
    costUsd,
    agent: {
      name: blockedOnly || errorOnly ? 'No answer returned' : 'Agent request',
      detail: source,
      model: context.model,
      status: blockedOnly
        ? 'blocked'
        : errorOnly
          ? 'error'
          : noFigures
            ? 'unverified'
            : 'ok',
      statusLabel: blockedOnly
        ? 'Blocked by content filter'
        : errorOnly
          ? outcome.errors.join(', ')
          : noFigures
            ? 'Not recorded'
            : 'Completed',
    },
    checkDetail: `${runsSentence(outcome, context.result?.repeats ?? 0)}. ${reasons}`,
  })

  const notes = [source, 'The question and the answer are not shown here.']
  return {
    scope: row || noFigures ? 'case' : 'average',
    steps,
    totalMs,
    ticks: traceTicks(totalMs),
    slowestId: null,
    modelCalls: null,
    tokens: usage?.total_tokens ?? null,
    costUsd,
    costPartial: false,
    notes,
  }
}

const attemptStatus = ({ outcome }: HeatmapCell): TraceStatus =>
  outcome === 'passed'
    ? 'ok'
    : outcome === 'blocked_content_filter'
      ? 'blocked'
      : outcome === 'not_checked'
        ? 'unverified'
        : 'error'

// One exact attempt, passed or not. Every figure is that attempt's own: a missing one stays missing
// instead of being filled in from another repeat or from the run's averages.
export function buildAttemptTrace(
  cell: HeatmapCell,
  attempt: {
    caseId: string
    kindTitle: string
    repeat: number | null
    model: string | null
  },
): Trace {
  const { outcome, measurement } = cell
  const seconds = measurement?.latency_s ?? null
  const durationMs = seconds === null ? null : seconds * 1000
  const usage = usageOf(measurement?.input_tokens, measurement?.output_tokens)
  const costUsd = measurement?.cost_usd ?? null
  const status = attemptStatus(cell)
  const statusLabel = heatmapLabels[outcome]
  const answered = outcome === 'passed' || outcome === 'failed_check'
  const noFigures = durationMs === null && !usage && costUsd === null
  const source = noFigures
    ? 'No time, tokens or cost were recorded for this attempt.'
    : 'Figures are for this attempt only.'
  return {
    scope: 'case',
    steps: caseSteps({
      name:
        attempt.repeat === null
          ? 'Test case · Repeat not recorded'
          : `Test case · Repeat ${attempt.repeat}`,
      detail: `${caseName(attempt.caseId)} · ${attempt.kindTitle}`,
      durationMs,
      basis: durationMs === null ? 'none' : 'measured',
      status,
      statusLabel,
      usage,
      costUsd,
      agent: {
        name: 'Agent request',
        detail: source,
        model: attempt.model,
        status: answered ? 'ok' : status,
        statusLabel: answered ? 'Completed' : statusLabel,
      },
      checkDetail:
        cell.reason ||
        (outcome === 'passed'
          ? 'Passed the recorded checks.'
          : isHeatmapError(outcome)
            ? 'No answer came back to check.'
            : 'The report gives no reason.'),
      checks: measurement?.checks,
    }),
    totalMs: durationMs ?? 0,
    ticks: traceTicks(durationMs ?? 0),
    slowestId: null,
    modelCalls: null,
    tokens: usage?.total_tokens ?? null,
    costUsd,
    costPartial: false,
    notes: [
      'The report records one time for the whole request, not a time for each step inside it.',
    ],
  }
}
