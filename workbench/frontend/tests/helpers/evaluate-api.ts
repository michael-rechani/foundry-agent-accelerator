import { readFile } from 'node:fs/promises'
import type { Page } from '@playwright/test'
import { guidedReview } from '../fixtures'
import type { EvaluateRun, RunState } from '../../src/evaluate'

export const reportFixture = JSON.parse(
  await readFile(
    new URL('../fixtures/experiment-report.json', import.meta.url),
    'utf8',
  ),
)

export const agents = [
  {
    id: guidedReview.id,
    label: guidedReview.label,
    kind: 'library',
    testSetIds: ['standard', 'samples', 'custom'],
  },
  {
    id: 'created-my-agent',
    label: 'My own agent',
    kind: 'own',
    testSetIds: ['samples', 'custom'],
  },
]

export const testSets = [
  {
    id: 'standard',
    label: 'Standard check',
    description: 'The reviewed test questions for this kind of agent.',
    caseCount: 5,
    distinctCaseCount: 5,
    fingerprint: '0123456789abcdef',
    perAnswerUsdAtMost: 0.04,
    estimate: { calls: 10, callsAtMost: 12, usdLikely: 0.05, usdAtMost: 0.2 },
  },
  {
    id: 'samples',
    label: 'Example prompts',
    description: 'The agent’s own example prompts, checked for an answer.',
    caseCount: 20,
    estimate: { calls: 40, callsAtMost: 48, usdLikely: 0.2, usdAtMost: 0.8 },
  },
  {
    id: 'custom',
    label: 'Your own questions',
    description: 'Write a few questions of your own.',
    caseCount: 0,
    estimate: { calls: 10, callsAtMost: 12, usdLikely: 0.1, usdAtMost: 0.5 },
    maxQuestions: 5,
    maxQuestionCharacters: 1000,
    perQuestion: { calls: 2, callsAtMost: 3, usdLikely: 0.02, usdAtMost: 0.1 },
  },
]

export const openStatus = {
  enabled: true,
  paused: false,
  perRunCapUsd: 1,
  benchmarkMinRepeats: 3,
  verdictMinimum: { cases: 5, repeats: 3 },
  budget: { remainingTurns: 200 },
}

export const blockedByFilter =
  'blocked by the platform content filter; the agent did not answer'

// What the Lab saves: one setup, named this-agent, with no comparisons. One failed case is
// blocked by the content filter.
export function labReport() {
  const copy = JSON.parse(JSON.stringify(reportFixture))
  const config = { ...copy.configs[0], id: 'this-agent', label: 'This agent' }
  const result = {
    ...copy.results[0],
    config_id: 'this-agent',
    latency_s: { ...copy.results[0].latency_s, first_reply_p50: null },
  }
  result.failed_cases[0].reason = blockedByFilter
  return {
    ...copy,
    experiment_id: 'lab-run',
    title: 'Customer Support',
    mode: 'live',
    configs: [config],
    results: [result],
    baseline_config_id: 'this-agent',
    comparisons: [],
  }
}

export type RunBody = {
  runId: string
  agent: string
  testSetId: string
  state: RunState
  testSetLabel?: string
  cases?: EvaluateRun['cases']
  inFlight?: boolean
  progress: { done: number; total: number }
  spentUsd: number | null
  unknownCostQuestions?: number
  capUsd: number
  startedAt: string
  finishedAt?: string
  stopReason?: string
  message?: string
  report?: unknown
  chatCandidate?: EvaluateRun['chatCandidate']
  error?: { code: string; message: string } | null
  keepText?: boolean
  repeats?: number
  benchmark?: boolean
  suite?: { suiteId: string; version: number; fingerprint: string }
}

export const run = (overrides: Partial<RunBody> = {}): RunBody => ({
  runId: 'run-1',
  agent: guidedReview.id,
  testSetId: 'standard',
  state: 'running',
  progress: { done: 2, total: 5 },
  spentUsd: 0.04,
  capUsd: 0.2,
  startedAt: '2026-12-20T09:00:00Z',
  ...overrides,
})

export type EvaluateMock = {
  agents?: unknown
  foundryAgents?: unknown
  foundryVersions?: unknown
  customerEndpoints?: unknown
  testSets?: unknown
  status?: unknown
  saved?: unknown
  // What POST /runs answers.
  start?: { status: number; body: unknown }
  // Successive answers for GET /runs/{id}; the last one repeats.
  polls?: RunBody[]
  stopState?: string
  failAgents?: boolean
  // What GET /runs/{id}/text answers to the owner; null answers 404 as for anyone else.
  keptText?: unknown
}

// Answers every /api/evaluate/ call from the page, so tests never leave the machine.
export async function mockEvaluate(page: Page, options: EvaluateMock = {}) {
  const state = {
    starts: [] as unknown[],
    stops: 0,
    testSetRequests: [] as string[],
    polled: 0,
    textReads: 0,
    textDeletes: 0,
  }
  // Saved suites are off unless a spec turns them on with mockSuites, which is routed after this.
  await page.route('**/api/benchmark-suites', (route) =>
    route.fulfill({
      json: {
        enabled: false,
        ttlDays: 30,
        suites: [],
        limits: {
          maxCases: 50,
          maxCharacters: 1000,
          maxBytes: 786432,
          maxSuites: 50,
        },
      },
    }),
  )
  let keptText = options.keptText ?? null
  await page.route('**/api/evaluate/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace('/api/evaluate', '')
    const method = request.method()
    const json = (body: unknown, status = 200) =>
      route.fulfill({ json: body, status })
    if (path === '/agents') {
      if (url.searchParams.get('source') === 'foundry')
        return json(
          url.searchParams.has('agent')
            ? (options.foundryVersions ?? [])
            : (options.foundryAgents ?? []),
        )
      return options.failAgents
        ? json({ error: { code: 'busy', message: 'x' } }, 503)
        : json(options.agents ?? agents)
    }
    if (path === '/endpoints') return json(options.customerEndpoints ?? [])
    if (path === '/status') return json(options.status ?? openStatus)
    if (path === '/test-sets') {
      state.testSetRequests.push(url.searchParams.get('agent') ?? '')
      const id = url.searchParams.get('agent')
      const ids =
        id === 'imported-blueprint' || /^(foundry|endpoint):/.test(id ?? '')
          ? ['custom']
          : agents.find((item) => item.id === id)?.testSetIds
      const all = options.testSets ?? testSets
      return json(ids ? all.filter((item) => ids.includes(item.id)) : all)
    }
    if (path === '/runs' && method === 'POST') {
      state.starts.push(request.postDataJSON())
      const start = options.start ?? { status: 202, body: { runId: 'run-1' } }
      return json(start.body, start.status)
    }
    if (path === '/runs') return json(options.saved ?? [])
    if (path.endsWith('/stop')) {
      state.stops++
      return json({ state: options.stopState ?? 'stopped' })
    }
    if (path.startsWith('/runs/') && path.endsWith('/text')) {
      if (method === 'DELETE') {
        state.textDeletes++
        keptText = null
        return json({ deleted: true })
      }
      state.textReads++
      return keptText
        ? json(keptText)
        : json({ error: { code: 'not_found', message: 'x' } }, 404)
    }
    if (path.startsWith('/runs/')) {
      const polls = options.polls ?? [run()]
      const next = polls[Math.min(state.polled, polls.length - 1)]
      state.polled++
      return json(next)
    }
    return json({ error: { code: 'invalid', message: 'unexpected' } }, 404)
  })
  return state
}
