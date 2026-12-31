import { useCallback, useEffect, useState } from 'react'
import {
  FIREWALL_BLOCKED_MESSAGE,
  isFirewallBlock,
  requestJson,
} from './request'
import {
  isFinal,
  knownProblem,
  parseEvaluateAgents,
  parseCustomerEndpoints,
  parseFoundryAgents,
  parseFoundryVersions,
  parseComparison,
  parseComparisonStarted,
  parseRun,
  parseRunStarted,
  parseSavedRuns,
  parseStatus,
  parseTestSets,
  problemCode,
  problemMessage,
  startProblems,
  type EvaluateAgent,
  type EvaluateComparison,
  type EvaluateRun,
  type EvaluateStatus,
  type SavedRun,
  type StartProblem,
  type TestSet,
} from './evaluate'

export class EvaluateError extends Error {
  readonly problem: StartProblem | null
  readonly status: number

  constructor(message: string, problem: StartProblem | null, status: number) {
    super(message)
    this.problem = problem
    this.status = status
  }
}

const POLL_MS = 2000

async function evaluateRequest(
  path: string,
  options: RequestInit = {},
  signal?: AbortSignal,
): Promise<unknown> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), 30000)
  const cancel = () => controller.abort()
  signal?.addEventListener('abort', cancel, { once: true })
  if (signal?.aborted) controller.abort()
  try {
    const headers = new Headers(options.headers)
    headers.set('X-Workbench-Request', '1')
    if (options.body) headers.set('Content-Type', 'application/json')
    const { response, data } = await requestJson(
      `/api/evaluate/${path}`,
      { ...options, headers },
      controller.signal,
    )
    if (!response.ok) {
      if (isFirewallBlock(data))
        throw new EvaluateError(FIREWALL_BLOCKED_MESSAGE, null, response.status)
      const problem = knownProblem(problemCode(data))
      const said = problemMessage(data)
      // The Lab's own plain words for a refused start; "invalid" keeps the Lab's more specific reason.
      const message =
        problem && (problem !== 'invalid' || !said)
          ? startProblems[problem]
          : said || 'The Lab could not do that. Try again.'
      throw new EvaluateError(message, problem, response.status)
    }
    return data
  } finally {
    window.clearTimeout(timer)
    signal?.removeEventListener('abort', cancel)
  }
}

export const problemText = (problem: unknown, fallback: string) =>
  problem instanceof Error && problem.name !== 'AbortError'
    ? problem.message
    : fallback

type Loaded<T> = {
  value: T | null
  error: string
  retry: () => void
}

// Loads one read-only answer when `key` is set, and again on retry or when the key changes.
function useLoaded<T>(
  key: string | null,
  path: string,
  parse: (value: unknown) => T,
  fallback: string,
): Loaded<T> {
  const [state, setState] = useState<{
    key: string | null
    value: T | null
    error: string
  }>({ key: null, value: null, error: '' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (key === null) return
    const abort = new AbortController()
    void evaluateRequest(path, {}, abort.signal)
      .then((data) => {
        if (!abort.signal.aborted)
          setState({ key, value: parse(data), error: '' })
      })
      .catch((problem) => {
        if (!abort.signal.aborted)
          setState({
            key,
            value: null,
            // "busy" words are about starting a run; a read that is turned away is only busy.
            error:
              problem instanceof EvaluateError && problem.problem === 'busy'
                ? `${fallback} The Lab is busy. Try again in a moment.`
                : problemText(problem, fallback),
          })
      })
    return () => abort.abort()
    // `parse` and `fallback` are constants of the caller.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [key, path, attempt])
  const current = state.key === key
  const retry = useCallback(() => {
    setState({ key: null, value: null, error: '' })
    setAttempt((value) => value + 1)
  }, [])
  return {
    value: current ? state.value : null,
    error: current ? state.error : '',
    retry,
  }
}

export const useEvaluateAgents = (needed: boolean): Loaded<EvaluateAgent[]> =>
  useLoaded(
    needed ? 'agents' : null,
    'agents',
    parseEvaluateAgents,
    'The agents did not load.',
  )

export const useFoundryAgents = (needed: boolean) =>
  useLoaded(
    needed ? 'foundry-agents' : null,
    'agents?source=foundry',
    parseFoundryAgents,
    'Foundry agents did not load. Try again.',
  )

export const useCustomerEndpoints = (needed: boolean) =>
  useLoaded(
    needed ? 'endpoints' : null,
    'endpoints',
    parseCustomerEndpoints,
    'Customer endpoints did not load. Try again.',
  )

export const useFoundryVersions = (agent: string) =>
  useLoaded(
    agent || null,
    `agents?source=foundry&agent=${encodeURIComponent(agent)}`,
    parseFoundryVersions,
    'Foundry versions did not load. Try again.',
  )

export const useEvaluateStatus = (needed: boolean): Loaded<EvaluateStatus> =>
  useLoaded(
    needed ? 'status' : null,
    'status',
    parseStatus,
    'The Lab could not say whether running is on.',
  )

export const useTestSets = (agent: string): Loaded<TestSet[]> =>
  useLoaded(
    agent || null,
    `test-sets?agent=${encodeURIComponent(agent)}`,
    parseTestSets,
    'The test sets did not load.',
  )

export function useSavedRuns(needed: boolean, refreshKey: string) {
  return useLoaded<SavedRun[]>(
    needed ? `runs/${refreshKey}` : null,
    'runs',
    parseSavedRuns,
    'The saved runs did not load.',
  )
}

export async function startRun(
  agent: string,
  testSetId: string,
  customQuestions: (string | { question: string; expectedPoint: string })[],
  agentSource?: { name: string; instructions: string },
  suite?: { id: string; version: number; fingerprint: string },
  keepText = false,
  repeats = 1,
  benchmark = false,
  qualityScores = false,
): Promise<string> {
  const data = await evaluateRequest('runs', {
    method: 'POST',
    body: JSON.stringify({
      agent,
      testSetId,
      ...(customQuestions.length ? { customQuestions } : {}),
      ...(agentSource ? { agentSource } : {}),
      ...(suite ? { suite } : {}),
      ...(keepText ? { keepText: true } : {}),
      ...(repeats > 1 ? { repeats } : {}),
      ...(benchmark ? { benchmark: true } : {}),
      ...(qualityScores ? { qualityScores: true } : {}),
    }),
  })
  return parseRunStarted(data)
}

// Starts one Benchmark over several targets with the same questions, repeats and cap.
export async function startComparison(request: {
  targets: string[]
  testSetId: string
  repeats: number
  baseline: string
  suite?: { id: string; version: number; fingerprint: string }
}): Promise<string> {
  const data = await evaluateRequest('comparisons', {
    method: 'POST',
    body: JSON.stringify(request),
  })
  return parseComparisonStarted(data)
}

export async function stopComparison(comparisonId: string): Promise<void> {
  await evaluateRequest(
    `comparisons/${encodeURIComponent(comparisonId)}/stop`,
    { method: 'POST' },
  )
}

// The test sets of each extra target, for the estimate of the whole comparison.
export async function fetchTestSets(
  agent: string,
  signal?: AbortSignal,
): Promise<TestSet[]> {
  return parseTestSets(
    await evaluateRequest(
      `test-sets?agent=${encodeURIComponent(agent)}`,
      {},
      signal,
    ),
  )
}

// Follows one comparison until it is finished, like useEvaluateRun.
export function useEvaluateComparison(comparisonId: string | null) {
  const [comparison, setComparison] = useState<EvaluateComparison | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!comparisonId) return
    const abort = new AbortController()
    let timer = 0
    const poll = () => {
      void evaluateRequest(
        `comparisons/${encodeURIComponent(comparisonId)}`,
        {},
        abort.signal,
      )
        .then((data) => {
          if (abort.signal.aborted) return
          const next = parseComparison(data)
          setComparison(next)
          setError('')
          if (!isFinal(next.state)) timer = window.setTimeout(poll, POLL_MS)
        })
        .catch((problem) => {
          if (abort.signal.aborted) return
          setError(problemText(problem, 'The comparison did not load.'))
          if (
            !(problem instanceof EvaluateError) ||
            problem.status >= 500 ||
            problem.status === 429
          )
            timer = window.setTimeout(poll, POLL_MS * 2)
        })
    }
    poll()
    return () => {
      abort.abort()
      window.clearTimeout(timer)
    }
  }, [comparisonId, attempt])
  const current = comparison?.comparisonId === comparisonId ? comparison : null
  const retry = useCallback(() => {
    setError('')
    setAttempt((value) => value + 1)
  }, [])
  return { comparison: current, error: comparisonId ? error : '', retry }
}

export type KeptCase = {
  index: number
  caseId: string
  // Which time the question was asked; 1 when the Lab didn't record it.
  repeat: number
  question: string | null
  answer: string | null
}

export type KeptText = { expiresAt: string; cases: KeptCase[] }

function parseKeptText(value: unknown): KeptText {
  const body = (value ?? {}) as { expiresAt?: unknown; cases?: unknown }
  const cases = Array.isArray(body.cases) ? body.cases : []
  const optional = (item: unknown) => (typeof item === 'string' ? item : null)
  return {
    expiresAt: typeof body.expiresAt === 'string' ? body.expiresAt : '',
    cases: cases.flatMap((item) => {
      const row = (item ?? {}) as Record<string, unknown>
      return typeof row.index === 'number' && typeof row.caseId === 'string'
        ? [
            {
              index: row.index,
              caseId: row.caseId,
              repeat:
                typeof row.repeat === 'number' && row.repeat >= 1
                  ? row.repeat
                  : 1,
              question: optional(row.question),
              answer: optional(row.answer),
            },
          ]
        : []
    }),
  }
}

// The run owner's kept text, or null when there is none for this person (expired, deleted or not theirs).
export async function readKeptText(
  runId: string,
  signal?: AbortSignal,
): Promise<KeptText | null> {
  try {
    return parseKeptText(
      await evaluateRequest(
        `runs/${encodeURIComponent(runId)}/text`,
        { cache: 'no-store' },
        signal,
      ),
    )
  } catch (problem) {
    if (problem instanceof EvaluateError && [403, 404].includes(problem.status))
      return null
    throw problem
  }
}

export async function deleteKeptText(runId: string): Promise<void> {
  await evaluateRequest(`runs/${encodeURIComponent(runId)}/text`, {
    method: 'DELETE',
  })
}

export async function stopRun(runId: string): Promise<void> {
  await evaluateRequest(`runs/${encodeURIComponent(runId)}/stop`, {
    method: 'POST',
  })
}

// Follows one run until it is finished. A failed poll is shown, and the next poll tries again.
export function useEvaluateRun(runId: string | null) {
  const [run, setRun] = useState<EvaluateRun | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!runId) return
    const abort = new AbortController()
    let timer = 0
    const poll = () => {
      void evaluateRequest(
        `runs/${encodeURIComponent(runId)}`,
        {},
        abort.signal,
      )
        .then((data) => {
          if (abort.signal.aborted) return
          const next = parseRun(data)
          setRun(next)
          setError('')
          if (!isFinal(next.state)) timer = window.setTimeout(poll, POLL_MS)
        })
        .catch((problem) => {
          if (abort.signal.aborted) return
          setError(problemText(problem, 'The run did not load.'))
          if (
            !(problem instanceof EvaluateError) ||
            problem.status >= 500 ||
            problem.status === 429
          )
            timer = window.setTimeout(poll, POLL_MS * 2)
        })
    }
    poll()
    return () => {
      abort.abort()
      window.clearTimeout(timer)
    }
  }, [runId, attempt])
  const current = run?.runId === runId ? run : null
  const retry = useCallback(() => {
    setError('')
    setAttempt((value) => value + 1)
  }, [])
  const settle = useCallback(() => setAttempt((value) => value + 1), [])
  return { run: current, error: runId ? error : '', retry, settle }
}
