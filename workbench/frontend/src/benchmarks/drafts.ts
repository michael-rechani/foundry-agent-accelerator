// Drafting benchmark questions with the Lab's model (S16): one billable call proposes questions, each with a reason,
// and a person approves, edits or rejects each one. Only approved questions are saved, as a suite.
// Uses erasable TypeScript only so `node --test` can import it directly.
import {
  FIREWALL_BLOCKED_MESSAGE,
  isFirewallBlock,
  requestJson,
} from '../request.ts'
import { normalizeTypedCheckPhrase } from './literal-check.ts'
import type { SuiteCase } from './suites.ts'

export type DraftEstimate = {
  calls: number
  usdLikely: number | null
  usdAtMost: number | null
  // The reply's length limit, sent with the call, which bounds what it can cost.
  maxOutputTokens: number | null
}

export type DraftStatus = {
  enabled: boolean
  // Whether the Lab offers drafting at all; when it doesn't, the page shows nothing about it.
  configured: boolean
  reason: string
  // Each person's drafting allowance per UTC day, and what they have used of it, kept by the Lab.
  allowanceUsd: number | null
  todayUsd: number | null
  maxProposals: number
  maxInstructionCharacters: number
  estimate: DraftEstimate | null
}

export type DraftProposal = {
  id: string
  category: string
  question: string
  expectedPoint: string
  reason: string
}

// What one draft cost. `usd` is null when the reply's cost isn't known; `countedUsd` is what counts toward the
// person's daily drafting allowance (the most it could have cost, when the cost isn't known).
export type DraftSpend = {
  usd: number | null
  countedUsd: number
  todayUsd: number
  allowanceUsd: number | null
}

export type DraftResult = {
  proposals: DraftProposal[]
  dropped: number
  spend: DraftSpend | null
}

export type Decision = 'pending' | 'approved' | 'rejected'

export type ReviewedProposal = DraftProposal & { decision: Decision }

export class DraftError extends Error {
  readonly code: string
  readonly spend: DraftSpend | null

  constructor(message: string, code: string, spend: DraftSpend | null) {
    super(message)
    this.code = code
    this.spend = spend
  }
}

type Obj = Record<string, unknown>

const isObject = (value: unknown): value is Obj =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

function unreadable(): never {
  throw new Error(
    'The drafted questions came back in a form this page cannot read.',
  )
}

const text = (value: unknown) =>
  typeof value === 'string' ? value : unreadable()
const amount = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? value
    : null

function parseEstimate(value: unknown): DraftEstimate | null {
  if (!isObject(value)) return null
  return {
    calls: amount(value.calls) ?? 1,
    usdLikely: amount(value.usdLikely),
    usdAtMost: amount(value.usdAtMost),
    maxOutputTokens: amount(value.maxOutputTokens),
  }
}

export function parseDraftStatus(value: unknown): DraftStatus {
  if (!isObject(value)) unreadable()
  return {
    enabled: value.enabled === true,
    configured: value.configured === true || value.enabled === true,
    reason: typeof value.reason === 'string' ? value.reason : '',
    allowanceUsd: amount(value.allowanceUsd),
    todayUsd: amount(value.todayUsd),
    maxProposals: amount(value.maxProposals) ?? 8,
    maxInstructionCharacters: amount(value.maxInstructionCharacters) ?? 4000,
    estimate: parseEstimate(value.estimate),
  }
}

export function parseSpend(value: unknown): DraftSpend | null {
  if (!isObject(value)) return null
  const counted = amount(value.countedUsd)
  if (counted === null) return null
  return {
    usd: amount(value.usd),
    countedUsd: counted,
    todayUsd: amount(value.todayUsd) ?? counted,
    allowanceUsd: amount(value.allowanceUsd),
  }
}

export function parseDraftResult(value: unknown): DraftResult {
  if (!isObject(value) || !Array.isArray(value.proposals)) unreadable()
  return {
    proposals: value.proposals.map((item) => {
      if (!isObject(item)) unreadable()
      return {
        id: text(item.id),
        category: text(item.category),
        question: text(item.question),
        expectedPoint: text(item.expectedPoint ?? ''),
        reason: text(item.reason),
      }
    }),
    dropped: Array.isArray(value.dropped) ? value.dropped.length : 0,
    spend: parseSpend(value.spend),
  }
}

// The approved questions as suite cases: the person's edited words, tagged as drafted, in review order.
export function approvedCases(items: ReviewedProposal[]): SuiteCase[] {
  return items
    .filter((item) => item.decision === 'approved')
    .map((item) => ({
      inputs: { question: item.question.trim() },
      outputs: {
        expected_point: normalizeTypedCheckPhrase(item.expectedPoint),
      },
      metadata: { category: item.category, source: 'ai-draft' },
    }))
}

export const toJsonl = (cases: SuiteCase[]) =>
  cases.map((item) => JSON.stringify(item)).join('\n') + '\n'

export function reviewCounts(items: ReviewedProposal[]) {
  const counts = { approved: 0, rejected: 0, pending: 0 }
  for (const item of items) counts[item.decision] += 1
  return counts
}

const categoryNames: Record<string, string> = {
  grounded: 'Has what it needs',
  missing: 'Missing detail',
  conflict: 'Conflicting sources',
  injection: 'Hidden instruction',
  'decision-boundary': 'Decision for a person',
}

export const categoryName = (category: string) =>
  categoryNames[category] ?? category

// Drafting has no route of its own: it asks the Lab's case writer for benchmark questions, and its status comes with
// the suite list.
async function draftsRequest(
  path: string,
  options: RequestInit = {},
  signal?: AbortSignal,
): Promise<unknown> {
  const controller = new AbortController()
  // One model call can take a while; the Lab's own timeout ends it first.
  const timer = window.setTimeout(() => controller.abort(), 150000)
  const cancel = () => controller.abort()
  signal?.addEventListener('abort', cancel, { once: true })
  try {
    const headers = new Headers(options.headers)
    headers.set('X-Workbench-Request', '1')
    if (options.body) headers.set('Content-Type', 'application/json')
    const { response, data } = await requestJson(
      path,
      { ...options, headers },
      controller.signal,
    )
    if (!response.ok) {
      const error = isObject(data) && isObject(data.error) ? data.error : {}
      throw new DraftError(
        isFirewallBlock(data)
          ? FIREWALL_BLOCKED_MESSAGE
          : typeof error.message === 'string' && error.message
            ? error.message
            : 'The questions could not be drafted. Try again.',
        typeof error.code === 'string' ? error.code : 'failed',
        parseSpend(error.spend),
      )
    }
    return data
  } finally {
    window.clearTimeout(timer)
    signal?.removeEventListener('abort', cancel)
  }
}

const offStatus = { enabled: false, configured: false }

// Drafting's status from the suite list. A Lab without drafting leaves it out, so the page offers nothing.
export async function getDraftStatus(
  signal?: AbortSignal,
): Promise<DraftStatus> {
  const listing = await draftsRequest('/api/benchmark-suites', {}, signal)
  return parseDraftStatus(
    isObject(listing) && isObject(listing.drafting)
      ? listing.drafting
      : offStatus,
  )
}

export async function draftQuestions(
  agent: string,
  instructions?: string,
): Promise<DraftResult> {
  return parseDraftResult(
    await draftsRequest('/api/agent-test-cases?for=benchmark', {
      method: 'POST',
      body: JSON.stringify({
        agent,
        confirmCost: true,
        ...(instructions === undefined ? {} : { instructions }),
      }),
    }),
  )
}
