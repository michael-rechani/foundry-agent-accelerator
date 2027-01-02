// Types, parsing and plain-language wording for "Evaluate this agent": the runs a person starts in the Lab.
// Uses erasable TypeScript only so `node --test` can import it directly.
import { parseReport, type ExperimentReport } from './experiments.ts'
import { isLinkedAgentId, validVersionLabel } from './foundry-links.ts'
import {
  parseQualityEstimate,
  parseQualityOption,
  parseRunQuality,
  type QualityEstimate,
  type QualityOption,
  type RunQuality,
} from './quality-scores.ts'

export type EvaluateAgent = {
  id: string
  label: string
  kind: 'library' | 'own' | 'imported' | 'foundry' | 'endpoint'
  testSetIds: string[]
}

type FoundryKind = 'prompt' | 'hosted' | 'unsupported'
export type FoundryAgent = {
  name: string
  kind: FoundryKind
  latestVersion: string
}
export type EvidenceStatus =
  'available' | 'estimated' | 'unavailable' | 'notApplicable'
export type EvidenceItem = {
  id: string
  label: string
  status: EvidenceStatus
  detail: string
  next: string
}
export type FoundryVersion = {
  version: string
  kind: FoundryKind
  model: string | null
  // Whether Quick Check can run it; when not, `blocker` says why and what to do instead.
  runnable: boolean
  blocker: { reason: string; next: string } | null
  evidence: EvidenceItem[]
  // A prompt version's own instructions, sent only when question drafting is on, to prefill it.
  instructions?: string
}

// An HTTPS API a customer runs. The Lab never sends the page its URL, scope or secret reference.
export type CustomerEndpoint = {
  id: string
  label: string
  protocol: 'responses' | 'chat-completions'
  auth: 'managed-identity' | 'key-vault'
  timeoutSeconds: number
  maxOutputTokens: number
  maxCallsPerDay: number
  evidence: EvidenceItem[]
}

export const isEndpoint = (id: string) => id.startsWith('endpoint:')

export const foundryTarget = (name: string, version: string) =>
  `foundry:${name}@${version}`

// Dollars are null when the model has no list price.
export type Estimate = {
  calls: number
  callsAtMost: number | null
  usdLikely: number | null
  usdAtMost: number | null
}

// Present on the set where a person writes the questions.
export type OwnQuestions = {
  max: number
  maxCharacters: number
  perQuestion: Estimate
}

export type TestSet = {
  id: string
  label: string
  description: string
  caseCount: number
  distinctCaseCount?: number
  fingerprint?: string
  perAnswerUsdAtMost?: number | null
  routerBound?: 'verified' | 'full'
  estimate: Estimate
  own: OwnQuestions | null
  // How many of this agent's recent runs the likely cost was measured from, or 0 when it is assumed.
  likelyFromRuns: number
  // What quality scores add per answer; present only when the Lab offers them with a judge.
  qualityEstimate?: QualityEstimate
}

export type RunState =
  'queued' | 'running' | 'done' | 'stopped' | 'failed' | 'interrupted'

export const caseOutcomeLabels = {
  passed: 'Passed',
  failed_check: 'Did not pass a check',
  blocked_content_filter: 'Blocked by content filter',
  unanswered: 'No answer text',
  error_timeout: 'Timed out',
  error_incomplete: 'Incomplete reply',
  error_unreachable: 'Agent unreachable',
} as const

type CaseOutcome = keyof typeof caseOutcomeLabels
export type RunCase = {
  index: number
  outcome: CaseOutcome
  passed?: boolean
  latencyMs: number | null
  inputTokens: number | null
  outputTokens: number | null
  estimatedCostUsd: number | null
}

export type ChatCandidate = { id: string; label: string; canAutoRoute: boolean }

export type EvaluateRun = {
  runId: string
  agent: string
  label?: string
  testSetId: string
  testSetLabel?: string
  cases?: RunCase[]
  inFlight?: boolean
  finishedAt?: string
  state: RunState
  progress: { done: number; total: number }
  // Measured spend only. Null when nothing could be measured, so it is never shown as $0.
  spentUsd: number | null
  unknownCostQuestions: number
  unknownCostEstimateUsd?: number
  // The most the run can have cost: set when every unknown cost had a ceiling from its reported tokens.
  costAtMostUsd?: number
  capUsd: number
  startedAt: string
  report: ExperimentReport | null
  chatCandidate?: ChatCandidate
  error: string
  // The plain sentence for why a run ended early, from the Lab.
  stopNote: string
  // The owner asked to keep this run's question and answer text in memory for a while.
  keepText: boolean
  // How many times a Quick Check or a Benchmark asks each question. 1 for every other run.
  repeats: number
  // A Benchmark: a fixed test set asked several times and scored the standard way, so it can be compared.
  benchmark: boolean
  // The saved suite version the run asked, by reference (the Lab sends its id as suiteId). Absent otherwise.
  suite?: RunSuite
  // Present only when the run asked for quality scores from Foundry's evaluators.
  quality?: RunQuality
}

export type RunSuite = { id: string; version: number; fingerprint: string }

function runSuite(value: unknown): RunSuite | undefined {
  if (
    !isObject(value) ||
    typeof value.suiteId !== 'string' ||
    typeof value.fingerprint !== 'string' ||
    typeof value.version !== 'number' ||
    !Number.isInteger(value.version) ||
    value.version < 1
  )
    return undefined
  return {
    id: value.suiteId,
    version: value.version,
    fingerprint: value.fingerprint,
  }
}

export type SavedRun = {
  runId: string
  agent: string
  label: string
  state: RunState
  finishedAt: string | null
  headline: string
}

export type EvaluateStatus = {
  enabled: boolean
  paused: boolean
  reason: string
  perRunCapUsd: number | null
  remainingTurns: number | null
  verdictMinimum?: { cases: number; repeats: number }
  benchmarkMinRepeats?: number
  maxSuiteCases?: number
  // The connected Foundry project's name, when the Lab has one.
  foundryProject: string
  // Present only when a Lab admin lets people keep question and answer text.
  keepText: { ttlHours: number; signedIn: boolean } | null
  // Present only when a Lab admin turns on quality scores from Foundry's evaluators.
  qualityScores?: QualityOption
}

export type StartProblem =
  | 'paused'
  | 'over_budget'
  | 'no_list_price'
  | 'not_enabled'
  | 'busy'
  | 'invalid'
  | 'text_retention_off'
  | 'quality_off'
  | 'quality_unavailable'

export const MAX_OWN_QUESTIONS = 5
export const MAX_QUESTION_CHARACTERS = 1000

const states: RunState[] = [
  'queued',
  'running',
  'done',
  'stopped',
  'failed',
  'interrupted',
]

type Obj = Record<string, unknown>

const isObject = (value: unknown): value is Obj =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

function fail(what: string): never {
  throw new Error(`${what} came back in a form this page cannot read.`)
}

const text = (value: unknown, what: string) =>
  typeof value === 'string' && value.trim() ? value : fail(what)

const optionalText = (value: unknown) =>
  typeof value === 'string' ? value : ''

const amount = (value: unknown, what: string) =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? value
    : fail(what)

const optionalAmount = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? value
    : null

const positiveCount = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value > 0

function list(value: unknown, what: string): unknown[] {
  if (!Array.isArray(value)) fail(what)
  return value
}

export function parseEvaluateAgents(value: unknown): EvaluateAgent[] {
  return list(value, 'The list of agents').map((item) => {
    if (!isObject(item)) fail('An agent')
    return {
      id: text(item.id, 'An agent id'),
      label: text(item.label, 'An agent name'),
      kind: item.kind === 'own' ? 'own' : 'library',
      testSetIds: Array.isArray(item.testSetIds)
        ? item.testSetIds.filter((id): id is string => typeof id === 'string')
        : [],
    }
  })
}

const foundryKind = (value: unknown): FoundryKind =>
  value === 'prompt' || value === 'hosted' ? value : 'unsupported'

export function parseFoundryAgents(value: unknown): FoundryAgent[] {
  return list(value, 'The Foundry agent list').map((item) => {
    if (!isObject(item)) fail('A Foundry agent')
    return {
      name: text(item.name, 'A Foundry agent name'),
      kind: foundryKind(item.kind),
      latestVersion: optionalText(item.latestVersion),
    }
  })
}

const evidenceStatuses: EvidenceStatus[] = [
  'available',
  'estimated',
  'unavailable',
  'notApplicable',
]

function parseEvidence(value: unknown): EvidenceItem[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    if (!isObject(item) || typeof item.label !== 'string' || !item.label)
      return []
    const status = evidenceStatuses.find((known) => known === item.status)
    return [
      {
        id: optionalText(item.id) || item.label,
        label: item.label,
        status: status ?? 'unavailable',
        detail: optionalText(item.detail),
        next: optionalText(item.next),
      },
    ]
  })
}

const endpointEvidence: [
  key: string,
  label: string,
  detail: string,
  next: string,
][] = [
  [
    'answers',
    'Answer checks',
    'The Lab checks the final reply for the words you expect.',
    '',
  ],
  [
    'latency',
    'Reply time',
    'The full round trip from the Lab to the endpoint and back.',
    '',
  ],
  [
    'tokens',
    'Token usage',
    'Shown only when the endpoint reports usage in its reply.',
    'If it stays unknown, ask the endpoint owner to return usage.',
  ],
  ['cost', 'Cost', '', 'Compare with the endpoint owner’s own bill.'],
  [
    'tools',
    'Tool calls',
    'The Lab sees only the reply, not the tools the agent used.',
    'Check tool use in the endpoint’s own logs.',
  ],
]

export function parseCustomerEndpoints(value: unknown): CustomerEndpoint[] {
  return list(value, 'The customer endpoint list').map((item) => {
    if (!isObject(item)) fail('A customer endpoint')
    const id = text(item.id, 'A customer endpoint id')
    if (!isEndpoint(id)) fail('A customer endpoint id')
    const count = (limit: unknown) =>
      positiveCount(limit) ? limit : fail('A customer endpoint limit')
    const evidence = isObject(item.evidence) ? item.evidence : {}
    return {
      id,
      label: text(item.label, 'A customer endpoint name'),
      protocol:
        item.protocol === 'responses' || item.protocol === 'chat-completions'
          ? item.protocol
          : fail('A customer endpoint contract'),
      auth:
        item.auth === 'managed-identity' || item.auth === 'key-vault'
          ? item.auth
          : fail('A customer endpoint credential'),
      timeoutSeconds:
        amount(item.timeoutSeconds, 'A customer endpoint limit') ||
        fail('A customer endpoint limit'),
      maxOutputTokens: count(item.maxOutputTokens),
      maxCallsPerDay: count(item.maxCallsPerDay),
      evidence: endpointEvidence.map(([key, label, detail, next]) => {
        const words = optionalText(evidence[key])
        return {
          id: key,
          label,
          status: words.startsWith('measured')
            ? 'available'
            : words.startsWith('estimated')
              ? 'estimated'
              : 'unavailable',
          detail:
            detail ||
            `Uses the ${text(item.priceModel, 'A customer endpoint price model')} list price your Lab admin chose, not what the endpoint owner pays.`,
          next,
        }
      }),
    }
  })
}

export function parseFoundryVersions(value: unknown): FoundryVersion[] {
  return list(value, 'The Foundry version list').map((item) => {
    if (!isObject(item)) fail('A Foundry version')
    const kind = foundryKind(item.kind)
    const blocker = isObject(item.blocker)
      ? {
          reason: optionalText(item.blocker.reason),
          next: optionalText(item.blocker.next),
        }
      : null
    return {
      version: text(item.version, 'A Foundry version'),
      kind,
      model: optionalText(item.model) || null,
      runnable:
        typeof item.runnable === 'boolean' ? item.runnable : kind === 'prompt',
      blocker: blocker?.reason ? blocker : null,
      evidence: parseEvidence(item.evidence),
      ...(kind === 'prompt' && typeof item.instructions === 'string'
        ? { instructions: item.instructions }
        : {}),
    }
  })
}

function parseEstimate(value: unknown): Estimate {
  if (!isObject(value)) fail('An estimate')
  const calls = Math.round(amount(value.calls, 'An estimate'))
  const atMost = optionalAmount(value.callsAtMost)
  return {
    calls,
    callsAtMost: atMost === null ? null : Math.round(atMost),
    usdLikely: optionalAmount(value.usdLikely),
    usdAtMost: optionalAmount(value.usdAtMost),
  }
}

export function parseTestSets(value: unknown): TestSet[] {
  return list(value, 'The list of test sets').map((item) => {
    if (!isObject(item)) fail('A test set')
    const max = optionalAmount(item.maxQuestions)
    return {
      id: text(item.id, 'A test set id'),
      label: text(item.label, 'A test set name'),
      description: optionalText(item.description),
      caseCount: Math.round(amount(item.caseCount, 'A test set size')),
      ...(positiveCount(item.distinctCaseCount)
        ? { distinctCaseCount: item.distinctCaseCount }
        : {}),
      ...(item.fingerprint
        ? { fingerprint: optionalText(item.fingerprint) }
        : {}),
      ...(item.perAnswerUsdAtMost !== undefined
        ? { perAnswerUsdAtMost: optionalAmount(item.perAnswerUsdAtMost) }
        : {}),
      ...(item.routerBound === 'verified' || item.routerBound === 'full'
        ? { routerBound: item.routerBound }
        : {}),
      estimate: parseEstimate(item.estimate),
      likelyFromRuns: Math.round(optionalAmount(item.likelyFromRuns) ?? 0),
      own:
        max === null || max < 1
          ? null
          : {
              max: Math.round(max),
              maxCharacters:
                optionalAmount(item.maxQuestionCharacters) ??
                MAX_QUESTION_CHARACTERS,
              perQuestion: parseEstimate(item.perQuestion ?? item.estimate),
            },
      ...optionalField(
        'qualityEstimate',
        parseQualityEstimate(item.qualityEstimate),
      ),
    }
  })
}

// Adds a field only when it has a value, so answers without it parse as before.
const optionalField = <K extends string, V>(key: K, found: V | undefined) =>
  (found === undefined ? {} : { [key]: found }) as Partial<Record<K, V>>

// A run's error is `{code, message}`; older shapes send plain text.
function errorText(value: unknown): string {
  if (typeof value === 'string') return value
  return isObject(value) ? optionalText(value.message) : ''
}

const runState = (value: unknown): RunState =>
  states.find((state) => state === value) ?? fail('The run state')

function parseRunCase(value: unknown): RunCase {
  if (!isObject(value)) fail('A case result')
  const index = amount(value.index, 'A case number')
  const outcome = (Object.keys(caseOutcomeLabels) as CaseOutcome[]).find(
    (known) => known === value.outcome,
  )
  if (!Number.isInteger(index) || index < 1 || !outcome) fail('A case result')
  return {
    index,
    outcome,
    ...(typeof value.passed === 'boolean' ? { passed: value.passed } : {}),
    latencyMs: optionalAmount(value.latencyMs),
    inputTokens: optionalAmount(value.inputTokens),
    outputTokens: optionalAmount(value.outputTokens),
    estimatedCostUsd: optionalAmount(value.estimatedCostUsd),
  }
}

function chatCandidate(
  value: unknown,
  agent: string,
): ChatCandidate | undefined {
  if (value === undefined) return undefined
  if (
    !isObject(value) ||
    !isLinkedAgentId(value.id) ||
    !validVersionLabel(agent, value.label) ||
    typeof value.canAutoRoute !== 'boolean'
  )
    fail('The tested Chat version')
  return { id: value.id, label: value.label, canAutoRoute: value.canAutoRoute }
}

export function parseRun(value: unknown): EvaluateRun {
  if (!isObject(value)) fail('The run')
  const progress = isObject(value.progress) ? value.progress : {}
  const agent = text(value.agent, 'The run agent')
  return {
    runId: text(value.runId, 'The run id'),
    agent,
    ...optionalField(
      'chatCandidate',
      chatCandidate(value.chatCandidate, agent),
    ),
    label: optionalText(value.label),
    testSetId: optionalText(value.testSetId),
    testSetLabel: optionalText(value.testSetLabel),
    cases:
      value.cases === undefined
        ? undefined
        : list(value.cases, 'Case results').map(parseRunCase),
    inFlight: value.inFlight === true,
    finishedAt: optionalText(value.finishedAt),
    state: runState(value.state),
    progress: {
      done: Math.round(optionalAmount(progress.done) ?? 0),
      total: Math.round(optionalAmount(progress.total) ?? 0),
    },
    spentUsd: optionalAmount(value.spentUsd),
    unknownCostQuestions: Math.round(
      optionalAmount(value.unknownCostQuestions) ?? 0,
    ),
    unknownCostEstimateUsd:
      optionalAmount(value.unknownCostEstimateUsd) ?? undefined,
    costAtMostUsd: optionalAmount(value.costAtMostUsd) ?? undefined,
    capUsd: optionalAmount(value.capUsd) ?? 0,
    startedAt: optionalText(value.startedAt),
    report: value.report ? parseReport(value.report) : null,
    error: errorText(value.error),
    stopNote: optionalText(value.message),
    keepText: value.keepText === true,
    repeats: runRepeats(value.repeats),
    benchmark: value.benchmark === true,
    ...(runSuite(value.suite) ? { suite: runSuite(value.suite) } : {}),
    ...optionalField('quality', parseRunQuality(value.quality)),
  }
}

function runRepeats(value: unknown): number {
  return typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= 1 &&
    value <= MAX_REPEATS
    ? value
    : 1
}

// "Case 2" or, when each question is asked more than once, "Case 2 · Repeat 1". A run asks every question once per
// repeat, in order, so the nth result is question ((n - 1) mod questions) + 1 of repeat ceil(n / questions).
export function caseLabel(run: EvaluateRun, index: number): string {
  const questions = Math.round(run.progress.total / run.repeats)
  if (run.repeats <= 1 || questions < 1) return `Case ${index}`
  return `Case ${((index - 1) % questions) + 1} · Repeat ${Math.floor((index - 1) / questions) + 1}`
}

export function parseSavedRuns(value: unknown): SavedRun[] {
  return list(value, 'The list of runs').map((item) => {
    if (!isObject(item)) fail('A saved run')
    return {
      runId: text(item.runId, 'A run id'),
      agent: text(item.agent, 'A run agent'),
      label: optionalText(item.label),
      state: runState(item.state),
      finishedAt: optionalText(item.finishedAt) || null,
      headline: optionalText(item.headline),
    }
  })
}

export function parseStatus(value: unknown): EvaluateStatus {
  if (!isObject(value)) fail('The status')
  const budget = isObject(value.budget) ? value.budget : {}
  const minimum = value.verdictMinimum
  return {
    enabled: value.enabled === true,
    paused: value.paused === true,
    reason: optionalText(value.reason),
    perRunCapUsd: optionalAmount(value.perRunCapUsd),
    remainingTurns: optionalAmount(budget.remainingTurns),
    ...(isObject(minimum) &&
    positiveCount(minimum.cases) &&
    positiveCount(minimum.repeats)
      ? { verdictMinimum: { cases: minimum.cases, repeats: minimum.repeats } }
      : {}),
    ...(positiveCount(value.benchmarkMinRepeats) &&
    value.benchmarkMinRepeats <= MAX_REPEATS
      ? { benchmarkMinRepeats: value.benchmarkMinRepeats }
      : {}),
    ...(positiveCount(value.maxSuiteCases)
      ? { maxSuiteCases: value.maxSuiteCases }
      : {}),
    foundryProject: optionalText(value.foundryProject),
    keepText: isObject(value.keepText)
      ? {
          ttlHours: Math.round(optionalAmount(value.keepText.ttlHours) ?? 0),
          signedIn: value.keepText.signedIn === true,
        }
      : null,
    ...optionalField('qualityScores', parseQualityOption(value.qualityScores)),
  }
}

export function parseRunStarted(value: unknown): string {
  if (!isObject(value)) fail('The new run')
  return text(value.runId, 'The new run id')
}

// One Benchmark over several targets. Each target is an ordinary saved run, started when the one before it ends.
export type ComparisonTarget = {
  agent: string
  label: string
  runId: string | null
  state: RunState | null
}

export type EvaluateComparison = {
  comparisonId: string
  state: RunState
  baseline: string
  targets: ComparisonTarget[]
  testSetLabel: string
  repeats: number
  capUsd: number | null
  spentUsd: number | null
  stopNote: string
  error: string
}

// A comparison runs 2 to 4 targets; the server allows the same.
export const MAX_COMPARISON_TARGETS = 4

export function parseComparisonStarted(value: unknown): string {
  if (!isObject(value)) fail('The new comparison')
  return text(value.comparisonId, 'The new comparison id')
}

export function parseComparison(value: unknown): EvaluateComparison {
  if (!isObject(value)) fail('The comparison')
  return {
    comparisonId: text(value.comparisonId, 'The comparison id'),
    state: runState(value.state),
    baseline: optionalText(value.baseline),
    targets: list(value.targets, 'The comparison targets').map((item) => {
      if (!isObject(item)) fail('A comparison target')
      return {
        agent: text(item.agent, 'A target agent'),
        label: optionalText(item.label),
        runId: typeof item.runId === 'string' ? item.runId : null,
        state:
          item.state === null || item.state === undefined
            ? null
            : runState(item.state),
      }
    }),
    testSetLabel: optionalText(value.testSetLabel),
    repeats: runRepeats(value.repeats),
    capUsd: optionalAmount(value.capUsd),
    spentUsd: optionalAmount(value.spentUsd),
    stopNote: optionalText(value.message),
    error: errorText(value.error),
  }
}

// The finished targets Compare can open, with the baseline chosen at start when it finished, else the first one.
export function comparisonSelection(
  comparison: EvaluateComparison,
): { picked: string[]; baseline: string } | null {
  const finished = comparison.targets.filter(
    (target) => target.runId && target.state === 'done',
  )
  if (finished.length < 2) return null
  const picked = finished.map((target) => target.runId as string)
  const baseline =
    finished.find((target) => target.agent === comparison.baseline)?.runId ??
    picked[0]
  return { picked, baseline }
}

export const countLabel = (count: number, noun: string) =>
  `${count} ${noun}${count === 1 ? '' : 's'}`

// The estimate for every target together. A missing price anywhere leaves the total unknown.
export function sumEstimates(estimates: Estimate[]): Estimate {
  const add = (pick: (item: Estimate) => number | null) =>
    estimates.reduce<number | null>(
      (total, item) =>
        total === null || pick(item) === null
          ? null
          : total + (pick(item) as number),
      0,
    )
  return {
    calls: estimates.reduce((total, item) => total + item.calls, 0),
    callsAtMost: add((item) => item.callsAtMost),
    usdLikely: add((item) => item.usdLikely),
    usdAtMost: add((item) => item.usdAtMost),
  }
}

// The plain words for a start that was turned down. Nothing was run and nothing was charged.
export const startProblems: Record<StartProblem, string> = {
  paused:
    'Running evaluations is paused for now. A Lab admin can resume it. Nothing was run.',
  over_budget:
    'This run could cost more than the Lab allows, or more than it has left today. Pick a smaller test set, or try again later. Nothing was run.',
  no_list_price:
    'This agent’s model has no list price, so the Lab cannot enforce its cost cap. Pick an agent whose model has a list price. Nothing was run.',
  not_enabled:
    'Running evaluations is not turned on in this Lab. A Lab admin enables running. Nothing was run.',
  busy: 'Another evaluation is running. Wait for it to finish, then start this one. Nothing was run.',
  invalid:
    'The Lab could not accept that request. Check the agent, the test set and your questions, then try again.',
  text_retention_off:
    'Keeping question and answer text is turned off in this Lab. Start again without it. Nothing was run.',
  quality_off:
    'Quality scores are turned off in this Lab. Start again without them. Nothing was run.',
  quality_unavailable:
    'Quality scores need a judge model deployment in the connected Foundry project, and none can be used now. Start again without them. Nothing was run.',
}

// A refused start for going over the cap when the run asked for quality scores.
export const qualityOverBudget =
  'With quality scores, this run could cost more than the Lab allows, or more than it has left today. Turn off quality scores or pick a smaller test set. Nothing was run.'

export const knownProblem = (code: string): StartProblem | null =>
  code in startProblems ? (code as StartProblem) : null

// The code of an error answer, in either of the two shapes a server may use.
export function problemCode(body: unknown): string {
  if (!isObject(body)) return ''
  const error = body.error
  if (typeof error === 'string') return error
  return isObject(error) && typeof error.code === 'string' ? error.code : ''
}

export function problemMessage(body: unknown): string {
  if (!isObject(body) || !isObject(body.error)) return ''
  return typeof body.error.message === 'string' ? body.error.message : ''
}

// The questions a person typed, one per line. Blank lines and repeats are dropped.
export function ownQuestions(input: string): string[] {
  const seen = new Set<string>()
  const questions: string[] = []
  for (const line of input.split(/\r?\n/)) {
    const question = line.trim()
    if (!question || seen.has(question.toLowerCase())) continue
    seen.add(question.toLowerCase())
    questions.push(question)
  }
  return questions
}

export function questionsProblem(
  questions: string[],
  own: OwnQuestions | null,
): string {
  if (!own) return ''
  if (questions.length > own.max)
    return `Add up to ${own.max} questions. You have ${questions.length}.`
  const long = questions.findIndex(
    (question) => question.length > own.maxCharacters,
  )
  return long < 0
    ? ''
    : `Question ${long + 1} is longer than ${own.maxCharacters} characters.`
}

// How many times a Quick Check can ask each question; the server allows the same.
export const MAX_REPEATS = 5
// Older servers only accept Benchmarks with at least three repeats. Never infer verdict rules from this.
export const benchmarkFloor = (status: EvaluateStatus | null) =>
  status?.benchmarkMinRepeats ?? 3

// The estimate for what will run: the set as listed, or the person's questions at the per-question price, once for
// every time each question is asked.
export function estimateFor(
  set: TestSet,
  questionCount: number,
  repeats = 1,
): Estimate {
  if (!set.own) {
    // A fixed test set's listed estimate is for asking it once; a Benchmark asks it several times.
    const times = (value: number | null) =>
      value === null ? null : value * repeats
    return {
      calls: set.estimate.calls * repeats,
      callsAtMost: times(set.estimate.callsAtMost),
      usdLikely: times(set.estimate.usdLikely),
      // Match the server's multiplication order at the exact cap.
      usdAtMost:
        set.perAnswerUsdAtMost === undefined
          ? times(set.estimate.usdAtMost)
          : set.perAnswerUsdAtMost === null || set.estimate.usdAtMost === null
            ? null
            : set.perAnswerUsdAtMost * (set.caseCount * repeats),
    }
  }
  const { perQuestion } = set.own
  const asked = questionCount * repeats
  const times = (value: number | null) =>
    value === null ? null : value * asked
  return {
    calls: perQuestion.calls * asked,
    callsAtMost: times(perQuestion.callsAtMost),
    usdLikely: times(perQuestion.usdLikely),
    usdAtMost: times(perQuestion.usdAtMost),
  }
}

export function usd(value: number): string {
  if (value === 0) return '$0.00'
  if (value < 0.01) return 'less than $0.01'
  return `$${value.toFixed(value < 10 ? 2 : 0)}`
}

// An upper bound, rounded up at the shown precision so it never says less than the bound: "$0.01" for any
// amount up to a cent, then whole cents below $10 and whole dollars from there.
export function usdAtMost(value: number): string {
  if (value <= 0) return '$0.00'
  const step = value <= 10 ? 100 : 1
  // toPrecision drops float noise such as 0.07 * 100 = 7.000000000000001.
  const up = Math.ceil(Number((value * step).toPrecision(12))) / step
  return `$${up.toFixed(step === 100 && up < 10 ? 2 : 0)}`
}

// "1 repeat" or "3 repeats".
export const repeatCount = (count: number) =>
  `${count} ${count === 1 ? 'repeat' : 'repeats'}`

// An estimate in words: "about $2.40", or "under $0.01" for a tiny amount.
export const usdApprox = (value: number) =>
  value > 0 && value < 0.01 ? 'under $0.01' : `about ${usd(value)}`

// A price that may be missing because the model has no list price.
export const usdOrUnknown = (value: number | null) =>
  value === null ? 'not available' : usd(value)

export const callsLabel = (calls: number) =>
  `${calls.toLocaleString('en-US')} ${calls === 1 ? 'call' : 'calls'}`

export type Block = { problem: StartProblem; text: string } | null

// A scored run whose quality-score cost isn't known for the judge the Lab offers now.
export const qualityEstimateMissing =
  'The cost of quality scores for this test set isn’t known for the current judge. Refresh the cost, or turn off quality scores.'

// Why Start cannot be pressed yet, in plain words, or null when it can. `qualityUsd` is the most
// quality scores could add; the Lab counts it in the cap with the agent's own cost. A run with
// `withQuality` never starts without it.
export function blockedStart(
  status: EvaluateStatus | null,
  estimate: Estimate | null,
  questionCount: number,
  qualityUsd: number | null = null,
  withQuality = false,
): Block {
  if (!status) return null
  if (status.paused)
    return {
      problem: 'paused',
      text: status.reason
        ? `${startProblems.paused} (${status.reason})`
        : startProblems.paused,
    }
  if (!status.enabled)
    return { problem: 'not_enabled', text: startProblems.not_enabled }
  if (estimate && estimate.usdAtMost === null)
    return { problem: 'no_list_price', text: startProblems.no_list_price }
  if (
    estimate &&
    ((status.remainingTurns !== null &&
      status.remainingTurns < questionCount) ||
      (status.perRunCapUsd !== null &&
        estimate.usdAtMost !== null &&
        estimate.usdAtMost > status.perRunCapUsd))
  )
    return { problem: 'over_budget', text: startProblems.over_budget }
  if (withQuality && qualityUsd === null)
    return { problem: 'quality_unavailable', text: qualityEstimateMissing }
  if (
    estimate?.usdAtMost != null &&
    qualityUsd &&
    status.perRunCapUsd !== null &&
    estimate.usdAtMost + qualityUsd > status.perRunCapUsd
  )
    return { problem: 'over_budget', text: qualityOverBudget }
  return null
}

export const stateWords: Record<RunState, string> = {
  queued: 'Waiting to start',
  running: 'Running',
  done: 'Finished',
  stopped: 'Stopped',
  failed: 'Did not finish',
  interrupted: 'Interrupted',
}

export const isFinal = (state: RunState) =>
  state !== 'queued' && state !== 'running'

export function runTiming(run: EvaluateRun, now: number) {
  const start = Date.parse(run.startedAt)
  const end = isFinal(run.state) ? Date.parse(run.finishedAt || '') : now
  const elapsed =
    Number.isFinite(start) && Number.isFinite(end)
      ? Math.max(0, Math.floor((end - start) / 1000))
      : null
  const { done, total } = run.progress
  const remaining =
    run.state === 'running' && elapsed !== null && done > 0 && done < total
      ? Math.ceil((elapsed / done) * (total - done))
      : null
  return { elapsed, remaining }
}

// What a run has spent, in words, or null when none of it could be measured.
export function spentWords(run: EvaluateRun): string | null {
  if (run.unknownCostQuestions && run.costAtMostUsd !== undefined)
    return `at most ${usdAtMost(run.costAtMostUsd)}`
  if (run.spentUsd === null) return null
  return `${run.unknownCostQuestions ? 'at least ' : ''}${usd(run.spentUsd)}`
}

export function stoppedNotice(run: EvaluateRun): string {
  const spent = spentWords(run)
  const unknown = 'What it spent is unknown.'
  // A run with repeats has no report until one full repeat finishes.
  if (run.progress.done && (run.report || run.repeats <= 1)) {
    const spend =
      spent === null
        ? `Stopped early. ${unknown}`
        : `Stopped early after spending ${spent}.`
    return `${run.stopNote ? `${run.stopNote} ` : ''}${spend} The results below cover only what finished.`
  }
  const why =
    run.stopNote?.replace(
      ' The report covers the questions answered so far.',
      '',
    ) || 'The run stopped early.'
  const missing = run.progress.done
    ? 'No full repeat finished'
    : 'Nothing had finished'
  return `${why} ${missing}, so there are no results. ${spent === null ? unknown : `It spent ${spent}.`}`
}

export function unknownCostNote(run: EvaluateRun): string {
  const count = run.unknownCostQuestions
  if (!count) return ''
  const questions = `${count} ${count === 1 ? 'question' : 'questions'}`
  if (run.costAtMostUsd !== undefined)
    return `Foundry didn't report enough usage detail to price ${questions} exactly. Each counts towards the cap at the most its reported tokens can have cost.`
  return `The cost of ${questions} is unknown. A worst-case estimate counts towards the cap instead.`
}

export function spendSentence(run: EvaluateRun): string {
  const spent = spentWords(run)
  return spent === null
    ? `Spend is unknown. The cap is ${usd(run.capUsd)}.`
    : `Spent ${spent} of ${usd(run.capUsd)}.`
}

export function progressSentence(run: EvaluateRun): string {
  const { done, total } = run.progress
  if (run.state === 'queued') return 'Waiting for a free slot to start.'
  const questions = Math.round(total / run.repeats)
  const cases = !total
    ? 'Starting'
    : run.repeats > 1
      ? `${done} of ${total} answers checked (${questions} ${questions === 1 ? 'question' : 'questions'}, each asked ${run.repeats} times)`
      : `${done} of ${total} test ${total === 1 ? 'case' : 'cases'} checked`
  return `${cases}. ${spendSentence(run)}`
}

export const percentDone = (run: EvaluateRun) =>
  run.progress.total
    ? Math.min(100, Math.round((run.progress.done / run.progress.total) * 100))
    : 0
