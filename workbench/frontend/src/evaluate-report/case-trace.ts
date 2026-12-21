// Builds the step-by-step trace of one test case that did not pass, from what a
// report holds: the case, the model, the run counts and reasons, and the
// averages for the whole run. A report has no time, tokens or cost for a single
// case, so those show as averages and the page says so. It reads no question or
// answer text.
// Uses erasable TypeScript only so `node --test` can import it directly.
import {
  traceTicks,
  type Trace,
  type TraceStatus,
  type TraceStep,
} from '../chat/trace/trace-model.ts'
import type { ExperimentConfig, ExperimentResult } from '../experiments.ts'
import { runsSentence, type CaseOutcome } from './report-model.ts'

export type CaseTraceContext = {
  kindTitle: string
  runs: number
  model: string | null
  // Means over the answered cases of the run. Null when the report has none.
  replyMs: number | null
  inputTokens: number | null
  outputTokens: number | null
  costUsd: number | null
}

// The averages the report holds for the setup a case ran on.
export function caseTraceContext(
  config: ExperimentConfig | undefined,
  result: ExperimentResult | null,
  kindTitle: string,
): CaseTraceContext {
  const model = config?.model.trim()
  const reply = result?.latency_s?.p50
  const cost = result?.cost_per_100_conversations_usd
  return {
    kindTitle,
    runs: result?.repeats ?? 0,
    model: model && model.toLowerCase() !== 'unknown' ? model : null,
    replyMs: reply == null ? null : reply * 1000,
    inputTokens: result?.tokens?.input_mean ?? null,
    outputTokens: result?.tokens?.output_mean ?? null,
    costUsd: cost == null ? null : cost / 100,
  }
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
  const totalMs = blockedOnly ? 0 : Math.max(0, context.replyMs ?? 0)
  const hasTime = totalMs > 0
  const usage =
    !blockedOnly && context.inputTokens != null && context.outputTokens != null
      ? {
          input_tokens: Math.round(context.inputTokens),
          output_tokens: Math.round(context.outputTokens),
          total_tokens: Math.round(context.inputTokens + context.outputTokens),
          cached_tokens: null,
          reasoning_tokens: null,
        }
      : null
  const costUsd = blockedOnly ? null : context.costUsd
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
      name: 'Test case',
      detail: `${outcome.caseId} · ${context.kindTitle}`,
      startMs: 0,
      startBasis: 'measured',
      durationMs: hasTime ? totalMs : null,
      durationBasis: hasTime ? 'average' : 'none',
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
      name: blockedOnly ? 'No answer returned' : 'Agent answered',
      detail: blockedOnly
        ? 'The content filter stopped the question before the agent answered.'
        : 'Time, tokens and cost are averages over the answered cases of this run.',
      model: context.model,
      startMs: 0,
      startBasis: 'measured',
      durationMs: hasTime ? totalMs : null,
      durationBasis: hasTime ? 'average' : 'none',
      status: blockedOnly ? 'blocked' : 'ok',
      statusLabel: blockedOnly ? 'Blocked by content filter' : 'Completed',
      usage,
      costUsd,
    },
    {
      ...base,
      id: 'check',
      kind: 'check',
      name: 'Check result',
      detail: `${runsSentence(outcome, context.runs)}. ${reasons}`,
      startMs: totalMs,
      startBasis: 'measured',
      status,
      statusLabel,
    },
  ]

  const notes = [
    'The Lab does not record time, tokens or cost for a single case. These figures are averages over the answered cases of this run.',
    'The question and the answer are not shown here.',
  ]
  return {
    scope: 'average',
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
