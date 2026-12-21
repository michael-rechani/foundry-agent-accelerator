// Builds a step-by-step trace of one chat turn from what the Lab already
// records for it: routing, per-specialist timings, tool receipts, model calls
// and token usage. Nothing here reads prompts, replies or tool output.
// Uses erasable TypeScript only so `node --test` can import it directly.

import { isHandoff, plainStep, receiptState } from '../../answer-steps.ts'
import { routingPillText } from '../../auto-route.ts'
import type { Result, Turn } from '../../conversation-types.ts'
import {
  REFERENCE_PRICE_SNAPSHOT,
  isModelRouterDeployment,
  lookupReferenceModelPrice,
  ratesFromReferencePrice,
} from '../../model-prices.ts'
import { parseTurnTimings } from '../../performance-stats.ts'
import { estimateCost, type Usage } from '../../token-usage.ts'

export type TraceStepKind =
  | 'turn'
  | 'routing'
  | 'agent'
  | 'specialist'
  | 'model'
  | 'tool'
  | 'handoff'
  | 'answer'
  | 'check'
  | 'question'

export type TraceStatus = 'ok' | 'slow' | 'unverified' | 'error' | 'blocked'

// measured: reported by the Lab. derived: worked out from measured values.
// average: the mean over many cases, shown where one case has no figure of its own.
// none: the Lab did not record it, so it is left out rather than guessed.
export type TraceBasis = 'measured' | 'derived' | 'average' | 'none'

export type TraceReceipt = {
  state: 'verified' | 'unverified' | 'stored'
  tool: string
  callId: string | null
  target: string | null
}

export type TraceStep = {
  id: string
  parentId: string | null
  depth: number
  childIds: string[]
  kind: TraceStepKind
  name: string
  detail: string | null
  model: string | null
  startMs: number | null
  startBasis: TraceBasis
  durationMs: number | null
  durationBasis: TraceBasis
  status: TraceStatus
  statusLabel: string
  usage: Usage | null
  costUsd: number | null
  receipt: TraceReceipt | null
}

export type TraceTick = {
  ms: number
  label: string
  anchor: 'start' | 'middle' | 'end'
}

export type Trace = {
  // 'turn' (the default) is one measured turn. 'average' is a test case whose
  // time, tokens and cost are means over the cases of a run.
  scope?: 'turn' | 'average'
  steps: TraceStep[]
  totalMs: number
  ticks: TraceTick[]
  slowestId: string | null
  modelCalls: number | null
  tokens: number | null
  costUsd: number | null
  // True when some model calls could not be priced, so the cost is a floor.
  costPartial: boolean
  notes: string[]
}

export type TraceOutcome = 'completed' | 'error' | 'blocked'

export type TraceSource = {
  result: Result
  stored?: Turn['stored']
}

export type TraceOptions = {
  agentLabels?: Record<string, string>
  // A turn that ended without an answer. Chat turns are only saved once they
  // finish, so these are for callers that trace failed runs.
  outcome?: TraceOutcome
}

const SLOW_MIN_MS = 1000
const SLOW_SHARE = 0.4

export function formatTraceDuration(ms: number): string {
  const value = Math.max(0, ms)
  if (value < 1000) return `${Math.round(value)} ms`
  const seconds = value / 1000
  return `${seconds.toFixed(seconds < 10 ? 2 : 1)} s`
}

function humanize(name: string): string {
  const words = name
    .replace(/-[0-9a-f]{4,}$/i, '')
    .split(/[_\-\s]+/)
    .filter(Boolean)
    .join(' ')
    .toLowerCase()
  return words ? `${words.charAt(0).toUpperCase()}${words.slice(1)}` : name
}

const slug = (value: string) =>
  value
    .toLowerCase()
    .replace(/-[0-9a-f]{4,}$/i, '')
    .replace(/-agent$/, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '')

const TICK_STEPS = [
  10, 20, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000, 15000, 30000,
  60000, 120000, 300000,
]

export function traceTicks(totalMs: number): TraceTick[] {
  if (!(totalMs > 0)) return [{ ms: 0, label: '0', anchor: 'start' }]
  const step =
    TICK_STEPS.find((candidate) => totalMs / candidate <= 5) ??
    TICK_STEPS[TICK_STEPS.length - 1]
  const ticks: TraceTick[] = []
  for (let ms = 0; ms <= totalMs; ms += step) {
    ticks.push({
      ms,
      label: ms === 0 ? '0' : formatTraceDuration(ms),
      anchor: ms === 0 ? 'start' : 'middle',
    })
  }
  return ticks
}

type CompleteUsage = Usage & { input_tokens: number; output_tokens: number }

function completeUsage(usage: Usage | null): CompleteUsage | null {
  return usage?.input_tokens != null && usage.output_tokens != null
    ? (usage as CompleteUsage)
    : null
}

// Cost at the reference list price, or null when the call cannot be priced
// from what the service reported.
export function callListCost(
  deployment: string,
  reportedModel: string | null,
  usage: Usage | null,
): number | null {
  const complete = completeUsage(usage)
  const price = lookupReferenceModelPrice(
    reportedModel ?? (isModelRouterDeployment(deployment) ? null : deployment),
  )
  if (!complete || !price) return null
  const cached = Math.min(complete.cached_tokens ?? 0, complete.input_tokens)
  const tokenCost = estimateCost(
    { input: complete.input_tokens, output: complete.output_tokens, cached },
    ratesFromReferencePrice(price),
  )
  const routing = isModelRouterDeployment(deployment)
    ? (complete.input_tokens *
        REFERENCE_PRICE_SNAPSHOT.routerFeePerMillionInputUsd) /
      1_000_000
    : 0
  return tokenCost + routing
}

type Draft = Omit<TraceStep, 'childIds' | 'depth' | 'parentId'> & {
  parent: string | null
}

const statusLabels: Record<TraceStatus, string> = {
  ok: 'Completed',
  slow: 'Slowest step',
  unverified: 'Not confirmed',
  error: 'Failed',
  blocked: 'Blocked by content filter',
}

function draft(
  partial: Partial<Draft> & Pick<Draft, 'id' | 'kind' | 'name' | 'parent'>,
): Draft {
  const status = partial.status ?? 'ok'
  return {
    detail: null,
    model: null,
    startMs: null,
    startBasis: 'none',
    durationMs: null,
    durationBasis: 'none',
    statusLabel: statusLabels[status],
    usage: null,
    costUsd: null,
    receipt: null,
    ...partial,
    status,
  }
}

export function buildTrace(
  source: TraceSource,
  options: TraceOptions = {},
): Trace {
  const { result } = source
  const turn: Turn = { question: '', result, stored: source.stored }
  const outcome = options.outcome ?? 'completed'
  const labels = options.agentLabels ?? {}
  const timings = parseTurnTimings(result.timings)
  const routing = result.routing
  const observation = result.model_observation ?? null
  const notes: string[] = []

  const triageMs = timings?.triageMs ?? routing?.triage_ms
  const specialists = timings?.specialists ?? []
  const routedAway = routing?.action === 'clarify'

  const turnTotal = Math.max(
    0,
    Number.isFinite(result.elapsed_ms)
      ? result.elapsed_ms
      : (timings?.totalMs ?? 0),
  )
  const routingEnd = triageMs ?? 0

  const turnStatus: TraceStatus =
    outcome === 'blocked' ? 'blocked' : outcome === 'error' ? 'error' : 'ok'
  const failure: Partial<Draft> =
    outcome === 'completed'
      ? {}
      : { status: turnStatus, statusLabel: statusLabels[turnStatus] }
  const drafts: Draft[] = []
  const add = (item: Draft) => {
    drafts.push(item)
    return item
  }

  const turnUsage = result.usage ?? null
  add(
    draft({
      id: 'turn',
      parent: null,
      kind: 'turn',
      name: 'Turn',
      detail: result.agent ? humanize(result.agent) : null,
      startMs: 0,
      startBasis: 'measured',
      durationMs: turnTotal,
      durationBasis: 'measured',
      usage: turnUsage,
      ...failure,
    }),
  )

  if (triageMs !== undefined) {
    add(
      draft({
        id: 'routing',
        parent: 'turn',
        kind: 'routing',
        name: 'Routing decision',
        detail: routing ? routingPillText(routing) : null,
        startMs: 0,
        startBasis: 'measured',
        durationMs: triageMs,
        durationBasis: 'measured',
        status: routing?.fallback ? 'unverified' : 'ok',
        statusLabel: routing?.fallback ? 'Fell back' : 'Completed',
      }),
    )
  }

  // Receipts name the agent that ran the tool, so they can be filed under the
  // specialist whose timing matches.
  const owners = new Map<string, string>()
  const agentIds: string[] = []
  if (specialists.length > 0) {
    specialists.forEach((branch, index) => {
      const id = `specialist-${index}`
      agentIds.push(id)
      owners.set(slug(branch.id), id)
      owners.set(slug(branch.label), id)
      const branchState: Partial<Draft> =
        outcome !== 'completed'
          ? failure
          : branch.status === 'failed'
            ? { status: 'error', statusLabel: 'Failed' }
            : branch.status === 'incomplete'
              ? { status: 'error', statusLabel: 'Incomplete' }
              : {}
      add(
        draft({
          id,
          parent: 'turn',
          kind: 'specialist',
          name: branch.label,
          startMs: routingEnd,
          startBasis: 'derived',
          durationMs: branch.elapsedMs,
          durationBasis: 'measured',
          ...branchState,
        }),
      )
    })
  } else if (!routedAway) {
    const specialistMs = timings?.specialistMs
    const id = 'agent'
    agentIds.push(id)
    owners.set(slug(result.agent || ''), id)
    add(
      draft({
        id,
        parent: 'turn',
        kind: 'agent',
        name:
          routing?.target_label ||
          labels[result.agent] ||
          humanize(result.agent || 'Agent'),
        detail: routing ? 'Answering specialist' : 'Answering agent',
        model: observation?.deployment ?? null,
        startMs: routingEnd,
        startBasis: triageMs !== undefined ? 'derived' : 'measured',
        durationMs: specialistMs ?? Math.max(0, turnTotal - routingEnd),
        durationBasis: specialistMs !== undefined ? 'measured' : 'derived',
        usage: turnUsage,
        ...failure,
      }),
    )
  }
  const soleAgent = agentIds.length === 1 ? agentIds[0] : null

  let pricedCost = 0
  let pricedCalls = 0
  if (observation) {
    observation.calls.forEach((call, index) => {
      const cost = callListCost(
        observation.deployment,
        call.reported_model,
        call.usage,
      )
      if (cost !== null) {
        pricedCost += cost
        pricedCalls += 1
      }
      add(
        draft({
          id: `model-${index}`,
          parent: soleAgent ?? 'turn',
          kind: 'model',
          name: `Model call ${index + 1}`,
          detail:
            call.model_status === 'reported'
              ? 'Model reported by the service'
              : call.model_status === 'invalid'
                ? 'Reported model name could not be read'
                : 'Underlying model not reported',
          model: call.reported_model ?? observation.deployment,
          usage: call.usage,
          costUsd: cost,
        }),
      )
    })
  }

  result.receipts.forEach((receipt, index) => {
    const state = receiptState(turn, receipt)
    add(
      draft({
        id: `tool-${index}`,
        parent:
          (receipt.agent && owners.get(slug(receipt.agent))) ||
          soleAgent ||
          'turn',
        kind: isHandoff(turn, receipt) ? 'handoff' : 'tool',
        name: plainStep(turn, receipt, labels),
        detail: receipt.agent ? humanize(receipt.agent) : null,
        status: state === 'unverified' ? 'unverified' : 'ok',
        statusLabel:
          state === 'verified'
            ? 'Confirmed'
            : state === 'unverified'
              ? 'Not confirmed'
              : 'Saved earlier',
        receipt: {
          state,
          tool: receipt.tool,
          callId: receipt.call_id,
          target: receipt.agent,
        },
      }),
    )
  })

  add(
    draft({
      id: 'answer',
      parent: 'turn',
      kind: 'answer',
      name: outcome === 'completed' ? 'Final answer' : 'No answer returned',
      startMs: turnTotal,
      startBasis: 'measured',
      ...failure,
    }),
  )

  // Routing first, then branches, model calls and tool calls as recorded, and
  // the answer last. Branches that share a start keep their recorded order.
  const rank: Record<TraceStepKind, number> = {
    turn: 0,
    routing: 1,
    agent: 2,
    specialist: 2,
    model: 3,
    tool: 4,
    handoff: 4,
    answer: 5,
    check: 6,
    question: 1,
  }
  const order = new Map(drafts.map((item, index) => [item.id, index]))
  const childrenOf = (parent: string | null) =>
    drafts
      .filter((item) => item.parent === parent)
      .sort(
        (a, b) =>
          rank[a.kind] - rank[b.kind] ||
          (a.startMs ?? 0) - (b.startMs ?? 0) ||
          (order.get(a.id) ?? 0) - (order.get(b.id) ?? 0),
      )

  const steps: TraceStep[] = []
  const walk = (parent: string | null, depth: number) => {
    for (const item of childrenOf(parent)) {
      const { parent: parentId, ...rest } = item
      steps.push({
        ...rest,
        parentId,
        depth,
        childIds: childrenOf(item.id).map((child) => child.id),
      })
      walk(item.id, depth + 1)
    }
  }
  walk(null, 0)

  const totalMs = steps.reduce(
    (max, step) => Math.max(max, (step.startMs ?? 0) + (step.durationMs ?? 0)),
    turnTotal,
  )

  const candidates = steps.filter(
    (step) =>
      step.durationMs !== null &&
      (step.kind === 'agent' || step.kind === 'specialist'),
  )
  let slowest: TraceStep | null = null
  for (const step of candidates) {
    if (!slowest || (step.durationMs ?? 0) > (slowest.durationMs ?? 0)) {
      slowest = step
    }
  }
  if (
    slowest &&
    candidates.length > 1 &&
    slowest.status === 'ok' &&
    (slowest.durationMs ?? 0) >= SLOW_MIN_MS &&
    (slowest.durationMs ?? 0) >= turnTotal * SLOW_SHARE
  ) {
    slowest.status = 'slow'
    slowest.statusLabel = statusLabels.slow
  }

  if (steps.some((step) => step.kind === 'tool' || step.kind === 'model')) {
    notes.push(
      'Individual tool and model calls are not timed by the Lab, so they have no bar.',
    )
  }
  if (steps.some((step) => step.startBasis === 'derived')) {
    notes.push(
      'Lighter bars start where routing ended; the Lab records their length, not their exact start.',
    )
  }

  const modelTokens = observation
    ? observation.calls.reduce<number | null>(
        (sum, call) =>
          sum === null || call.usage?.total_tokens == null
            ? null
            : sum + call.usage.total_tokens,
        0,
      )
    : null
  const callCount = observation?.calls.length ?? null
  const costUsd = pricedCalls > 0 ? pricedCost : null
  steps[0].costUsd = costUsd

  return {
    steps,
    totalMs,
    ticks: traceTicks(totalMs),
    slowestId: slowest?.id ?? null,
    modelCalls: callCount,
    tokens: turnUsage?.total_tokens ?? modelTokens,
    costUsd,
    costPartial:
      callCount !== null && pricedCalls > 0 && pricedCalls < callCount,
    notes,
  }
}
