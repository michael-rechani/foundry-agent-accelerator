// Trace one failed case without reading question or answer text.
// Uses erasable TypeScript only so `node --test` can import it directly.
import {
  traceTicks,
  type Trace,
  type TraceStatus,
  type TraceStep,
} from '../chat/trace/trace-model.ts'
import type { ExperimentConfig, ExperimentResult } from '../experiments.ts'
import {
  isBlockedReason,
  runsSentence,
  type CaseOutcome,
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
          !isBlockedReason(item.reason),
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
  both: 'Did not pass, and blocked in some runs',
} as const

export function buildCaseTrace(
  outcome: CaseOutcome,
  context: CaseTraceContext,
): Trace {
  const blockedOnly = outcome.status === 'blocked'
  const status: TraceStatus = blockedOnly ? 'blocked' : 'error'
  const statusLabel = checkLabels[outcome.status]
  const result = blockedOnly ? null : context.result
  const row = failedMeasurement(outcome, result)
  const latency = row ? row.latency_s : result?.latency_s?.p50
  const durationMs = latency == null ? null : latency * 1000
  const totalMs = durationMs ?? 0
  const basis = durationMs == null ? 'none' : row ? 'measured' : 'average'
  const input = row ? row.input_tokens : result?.tokens?.input_mean
  const output = row ? row.output_tokens : result?.tokens?.output_mean
  const usage =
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
  const cost = result?.cost_per_100_conversations_usd
  const costUsd = row ? row.cost_usd : cost == null ? null : cost / 100
  const noFigures = durationMs == null && !usage && costUsd == null
  const repeat = row && result && result.repeats > 1 ? row.repeat : null
  const source = blockedOnly
    ? 'The content filter stopped the question before the agent answered.'
    : noFigures
      ? 'No time, tokens or cost were recorded for this case.'
      : row
        ? `Figures are for this case${repeat ? `, repeat ${repeat}` : ''}.`
        : 'Case measurements not recorded. Figures show the run median for time and averages for tokens and cost.'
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

  const reasons =
    outcome.reasons.length > 0
      ? outcome.reasons.join(' ')
      : 'The report gives no reason.'
  const steps: TraceStep[] = [
    {
      ...base,
      id: 'turn',
      parentId: null,
      depth: 0,
      childIds: ['question', 'agent', 'check'],
      kind: 'turn',
      name: repeat ? `Test case · Repeat ${repeat}` : 'Test case',
      detail: `${outcome.caseId} · ${context.kindTitle}`,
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
      id: 'agent',
      kind: 'agent',
      name: blockedOnly ? 'No answer returned' : 'Agent request',
      detail: source,
      model: context.model,
      startMs: 0,
      startBasis: 'measured',
      durationMs,
      durationBasis: basis,
      status: blockedOnly ? 'blocked' : noFigures ? 'unverified' : 'ok',
      statusLabel: blockedOnly
        ? 'Blocked by content filter'
        : noFigures
          ? 'Not recorded'
          : 'Completed',
      usage,
      costUsd,
    },
    {
      ...base,
      id: 'check',
      kind: 'check',
      name: 'Check result',
      detail: `${runsSentence(outcome, context.result?.repeats ?? 0)}. ${reasons}`,
      startMs: durationMs,
      startBasis: basis,
      status,
      statusLabel,
    },
  ]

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
