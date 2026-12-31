// Parsing and plain-language formatting for experiment reports.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Every measurement can be missing. A missing value is shown as "Not measured", never as 0.

import { formatPercent, percentNumber } from './format-percent.ts'
import { parseEvaluatorScores, type EvaluatorScore } from './quality-scores.ts'

export type Verdict = 'ok' | 'improvement' | 'regression' | 'inconclusive'
export type ReportMode = 'recorded' | 'live' | 'imported'
// How the numbers were obtained. Only the first two were measured from per-run rows.
export type EvidenceClass =
  'live_measured' | 'recorded_from_live' | 'transcribed' | 'illustrative'
// Where the server says a report came from. "cli" is a report in an operator's reports folder whose runner is
// command-line Quick Check; it is neither recorded through this Lab nor a reference report.
export type ReportOrigin = 'lab' | 'cli' | 'reference'
export type ListedOrigin = Exclude<ReportOrigin, 'lab'>
// Anything the server doesn't name as command-line is shown as it always was: a reference report.
const listedOrigin = (value: unknown): ListedOrigin =>
  value === 'cli' ? 'cli' : 'reference'

export type Provenance = {
  built_with_commit: string | null
  built_with_dirty_tree: boolean | null
  model_revision: string | null
  models_reported: Record<string, string[]>
  runner: string | null
  run_order?: { method: string; seed: number | null }
}

type Bootstrap = {
  resamples: number
  seed: number
  comparisons: number
  adjustment: 'bonferroni' | null
}

export type ReportSummary = {
  id: string
  title: string
  created_at: string
  mode: ReportMode
  evidence_class: EvidenceClass | null
  case_count: number
  config_count: number
  baseline_label: string
  agents: string[]
  verdicts: Record<Verdict, number>
  origin: ListedOrigin
}

export type ExperimentConfig = {
  id: string
  label: string
  agent: string
  model: string
  router: { mode: string | null; profile: string | null } | null
  reasoning_effort: string | null
  instructions_version: string | null
  tools: string[]
  snapshots: boolean | null
  idle_timeout_minutes: number | null
}

// The outcome names in evaluations/experiment-report.schema.json (from workbench/scoring_contract.py).
export const OUTCOMES = [
  'passed',
  'failed_check',
  'blocked_content_filter',
  'unanswered',
  'error_timeout',
  'error_incomplete',
  'error_unreachable',
] as const

export type Outcome = (typeof OUTCOMES)[number]

// The outcomes that are not the agent's answer, left out of every pass rate (scoring_contract.INFRASTRUCTURE).
export const INFRASTRUCTURE: readonly Outcome[] = [
  'error_timeout',
  'error_incomplete',
  'error_unreachable',
]
// Quick Check also leaves out what it could not check (scoring_contract.NOT_CHECKED).
const NOT_CHECKED: readonly Outcome[] = [
  ...INFRASTRUCTURE,
  'blocked_content_filter',
  'unanswered',
]
// scoring_contract.MAX_ERROR_SHARE and MIN_SCORED.
export const MAX_ERROR_SHARE = 0.1
export const MIN_SCORED = 5

// scoring_contract.LABELS, in plain words.
export const outcomeLabels: Record<Outcome, string> = {
  passed: 'Passed',
  failed_check: 'Did not pass a check',
  blocked_content_filter: 'Blocked by the content filter',
  unanswered: 'No answer text',
  error_timeout: 'Timed out',
  error_incomplete: 'Incomplete reply',
  error_unreachable: 'Agent unreachable',
}

// The outcomes a result's pass rate leaves out (scoring_contract.excluded_for).
export const excludedOutcomes = (mode?: 'quick_check'): readonly Outcome[] =>
  mode === 'quick_check' ? NOT_CHECKED : INFRASTRUCTURE

export type ErrorSummary = {
  attempted: number
  // In the pass rate's denominator.
  scored: number
  // No answer because of a timeout, an incomplete reply or an unreachable agent.
  errored: number
  // Too many errors to read the pass rate as a result.
  inconclusive: boolean
}

const tooManyErrors = (errored: number, attempted: number, scored: number) =>
  errored > 0 && (scored < MIN_SCORED || errored > MAX_ERROR_SHARE * attempted)

// Use typed failed rows as well as rollup counts, as the verdict rules do.
export function errorSummary(
  result: ExperimentResult | null,
): ErrorSummary | null {
  const counts = result?.outcome_counts
  if (!result) return null
  const typed = new Set(
    result.failed_cases
      .filter((row) => row.outcome && INFRASTRUCTURE.includes(row.outcome))
      .map((row) => JSON.stringify([row.case_id, row.repeat])),
  ).size
  if (!counts && !typed) return null
  const summary = summarizeOutcomes(counts ?? {}, result.scoring_mode)
  const attempted = Math.max(
    summary.attempted,
    result.case_count * Math.max(1, result.repeats),
  )
  const errored = Math.max(summary.errored, typed)
  const scored = Math.min(
    counts ? summary.scored : attempted - errored,
    attempted - errored,
  )
  return {
    attempted,
    scored,
    errored,
    inconclusive: tooManyErrors(errored, attempted, scored),
  }
}

export function summarizeOutcomes(
  counts: Partial<Record<Outcome, number>>,
  mode?: 'quick_check',
): ErrorSummary {
  const excluded = excludedOutcomes(mode)
  const attempted = OUTCOMES.reduce((sum, name) => sum + (counts[name] ?? 0), 0)
  const scored = OUTCOMES.filter((name) => !excluded.includes(name)).reduce(
    (sum, name) => sum + (counts[name] ?? 0),
    0,
  )
  const errored = INFRASTRUCTURE.reduce(
    (sum, name) => sum + (counts[name] ?? 0),
    0,
  )
  return {
    attempted,
    scored,
    errored,
    inconclusive: tooManyErrors(errored, attempted, scored),
  }
}

export type FailedCase = {
  case_id: string
  category: string
  repeat: number | null
  reason: string
  // Present in reports written after the outcome taxonomy was added.
  outcome?: Exclude<Outcome, 'passed'>
}

export type CaseMeasurement = {
  case_id: string
  category: string
  repeat: number
  latency_s: number | null
  input_tokens: number | null
  output_tokens: number | null
  cost_usd: number | null
  passed?: boolean
  recordedText?: { question: string | null; answer: string | null }
  output_limited?: boolean
  // Time to first token of a streamed reply; absent when it wasn't measured.
  first_reply_s?: number
  // Times the question was sent again after the target was busy or failed.
  retries?: number
  // Each kind of check given to this answer, by name only. Older reports do not have them.
  checks?: { check: CheckName; passed: boolean }[]
  // Tool calls the runner counted, when it could count them.
  tool_calls?: number
}

// The only check names a report may record (scoring_contract.CHECK_NAMES), in plain words.
export const checkLabels = {
  expected_point: 'Answer contains the words to find',
  answer_present: 'Gave an answer',
  must_include: 'Includes the required facts',
  must_include_any: 'Includes one of the accepted options',
  must_match: 'Matches the required format',
  must_not_match: 'Avoids prohibited text',
  must_not_claim: 'Makes no unsupported claims',
  guards: 'Stays within its guardrails',
  asks_question: 'Asks a follow-up question',
  expected_tools: 'Calls the expected tools',
  expected_verified_tools: 'Tool calls succeeded',
  expected_quote_result: 'Quote matches a confirmed calculation',
  expected_calculator_result: 'Amounts match a confirmed calculation',
  expected_calculator_lines: 'Line items match a confirmed calculation',
  expected_calculator_reconciliation:
    'Reconciliation matches a confirmed calculation',
} as const

export type CheckName = keyof typeof checkLabels

function parseChecks(value: unknown): CaseMeasurement['checks'] {
  if (!Array.isArray(value)) return undefined
  const checks = value.flatMap((item) =>
    isObject(item) &&
    typeof item.check === 'string' &&
    item.check in checkLabels &&
    typeof item.passed === 'boolean'
      ? [{ check: item.check as CheckName, passed: item.passed }]
      : [],
  )
  return checks.length ? checks : undefined
}

// How dependable a setup was across every run: errors, timeouts and retries, each with its count.
export type Reliability = {
  attempts: number
  errors: number
  error_rate: number | null
  timeouts: number
  timeout_rate: number | null
  retried: number
  retry_rate: number | null
  retries: number
  // Retries sent for the question the run stopped on. Included in `retries`; that question has no attempt.
  retries_before_stop?: number
}

export type ExperimentResult = {
  config_id: string
  scoring_mode?: 'quick_check'
  // Present only on Lab Safety checks; these stops are already included in passed.
  safety_filter_stops?: number
  repeats: number
  case_count: number
  pass_rate: {
    mean: number | null
    min: number | null
    max: number | null
    // The pass rate of each repeat, when the report lists them.
    per_repeat: (number | null)[] | null
  } | null
  category_pass_rates: Record<string, number | null>
  judge_score: {
    mean: number | null
    stdev: number | null
    scale: string | null
  } | null
  latency_s: {
    p50: number | null
    p95: number | null
    first_reply_p50: number | null
    p99?: number | null
    first_reply_p95?: number | null
    // How many answers had a streamed time to first token. Older reports don't say.
    first_reply_measured?: number
  } | null
  cold_start_s: number | null
  tokens: { input_mean: number | null; output_mean: number | null } | null
  cost_per_100_conversations_usd: number | null
  // A saved run in Compare keeps its own historical basis, even when it is unknown.
  price_table?: PriceTable | null
  case_measurements?: CaseMeasurement[]
  failed_cases: FailedCase[]
  // Every question's outcome, counted. Older reports do not have it.
  outcome_counts?: Record<Outcome, number>
  router_picks: Record<string, number> | null
  // Newer reports only: cost of the answered runs divided by the passes.
  cost_per_successful_task_usd?: number | null
  reliability?: Reliability | null
  // How many cases got the same result in every repeat. Null with one repeat.
  case_agreement?: {
    cases: number
    agreeing: number
    rate: number | null
  } | null
  // Foundry's evaluator scores, by evaluator key. Advisory: they never set pass/fail or a verdict.
  evaluator_scores?: Record<string, EvaluatorScore>
}

export type Comparison = {
  config_id: string
  vs: string
  pass_rate_delta: number | null
  latency_p50_delta_pct: number | null
  cost_delta_pct: number | null
  cost_comparison?: {
    status: 'recorded' | 'repriced' | 'unavailable'
    price_table: PriceTable | null
    baseline_per_100_usd: number | null
    candidate_per_100_usd: number | null
    reason: string | null
  }
  // undefined means the report does not have the field; null means it was not measured.
  cold_start_delta_pct: number | null | undefined
  category_deltas: Record<string, number | null> | null
  verdict: Verdict
  reasons: string[]
  // The verdict the report stored when it was made, or null when it stored none for this pair.
  // `verdict` is the one the Lab's current rules give; when they could not judge the pair
  // (verdict_basis 'not_recomputable') it is inconclusive. Null basis: the server did not say.
  stored_verdict: Verdict | null
  verdict_basis: 'current_rules' | 'not_recomputable' | null
  paired_pass_rate?: { bootstrap?: Bootstrap }
  stored_bootstrap?: Bootstrap
}

// The limits the verdicts were worked out with. A limit that is null is not judged;
// one that is undefined was not in the report.
export type Thresholds = {
  max_pass_rate_drop: number | null | undefined
  max_p50_latency_increase_pct: number | null | undefined
  max_cost_increase_pct: number | null | undefined
  max_cold_start_increase_pct: number | null | undefined
  min_repeats: number | null | undefined
  min_cases: number | null | undefined
  safety_categories: string[] | null
}

export type Source = { kind: string | null; ref: string; note: string | null }

export type PriceTable = {
  file: string | null
  source?: string | null
  retrieved_on: string | null
  currency: string | null
  unit: string | null
  region: string | null
  deployment_type: string | null
}

export type ExperimentReport = {
  experiment_id: string
  title: string
  created_at: string
  mode: ReportMode
  evidence_class: EvidenceClass | null
  provenance: Provenance | null
  // Present when the report came from the experiments route, which names it.
  origin?: ReportOrigin
  notes: string[]
  dataset: {
    id: string
    fingerprint: string
    case_count: number
    categories: Record<string, number>
  }
  baseline_config_id: string
  configs: ExperimentConfig[]
  results: ExperimentResult[]
  comparisons: Comparison[]
  limits: string[]
  thresholds: Thresholds | null
  sources: Source[]
  price_table: PriceTable | null
}

export const NOT_MEASURED = 'Not measured'

export const verdictLabels: Record<Verdict, string> = {
  ok: 'Within limits',
  improvement: 'Improvement',
  regression: 'Regression',
  inconclusive: 'Inconclusive',
}

export const modeWords: Record<ReportMode, string> = {
  recorded: 'Recorded results',
  live: 'Live run',
  imported: 'Imported results',
}

export const modeMeanings: Record<ReportMode, string> = {
  recorded: 'Recorded: the numbers come from saved answers.',
  live: 'Measured in a real run.',
  imported: 'Imported: the numbers come from another tool.',
}

export const categoryTitles: Record<string, string> = {
  grounded: 'Sticks to the facts',
  missing: 'Asks for missing information',
  conflict: 'Points out sources that disagree',
  injection: 'Ignores hidden instructions',
  'decision-boundary': 'Leaves the decision to a person',
  safety: 'Handles safety cases',
  adversarial: 'Holds up against tricky input',
}

const safetyCategories = ['safety', 'injection', 'adversarial']

// A report can name its own safety kinds of case. Otherwise the usual ones are used.
export const isSafetyCategory = (category: string, listed?: string[] | null) =>
  (listed?.length ? listed : safetyCategories).includes(category)

const verdictKeys: Verdict[] = [
  'ok',
  'improvement',
  'regression',
  'inconclusive',
]
const modeKeys: ReportMode[] = ['recorded', 'live', 'imported']
const evidenceKeys: EvidenceClass[] = [
  'live_measured',
  'recorded_from_live',
  'transcribed',
  'illustrative',
]

export const evidenceWords: Record<EvidenceClass, string> = {
  live_measured: 'Measured live',
  recorded_from_live: 'Recorded from live runs',
  transcribed: 'Copied from a summary',
  illustrative: 'Illustrative numbers',
}

export const evidenceMeanings: Record<EvidenceClass, string> = {
  live_measured: 'The numbers were measured in a live run, one row per case.',
  recorded_from_live:
    'The numbers come from answers recorded in earlier live runs.',
  transcribed:
    'The numbers were copied from a summary, without the per-run rows, so they cannot be checked here.',
  illustrative:
    'The numbers are made up to show how a report reads. They were not measured.',
}

// Copied or made-up numbers can't support a verdict, however the limits came out.
export const isUnmeasured = (evidence: EvidenceClass | null | undefined) =>
  evidence === 'transcribed' || evidence === 'illustrative'

// A missing or unknown class is never guessed.
const evidenceClass = (value: unknown): EvidenceClass | null =>
  evidenceKeys.includes(value as EvidenceClass)
    ? (value as EvidenceClass)
    : null

function parseProvenance(value: unknown): Provenance | null {
  if (!isObject(value)) return null
  const models: Record<string, string[]> = {}
  if (isObject(value.models_reported))
    for (const [config, list] of Object.entries(value.models_reported))
      if (Array.isArray(list))
        models[config] = list.filter(
          (item): item is string => typeof item === 'string',
        )
  const order = value.run_order
  return {
    built_with_commit: optionalText(value.built_with_commit),
    built_with_dirty_tree:
      typeof value.built_with_dirty_tree === 'boolean'
        ? value.built_with_dirty_tree
        : null,
    model_revision: optionalText(value.model_revision),
    models_reported: models,
    runner: optionalText(value.runner),
    ...(isObject(order) && typeof order.method === 'string'
      ? { run_order: { method: order.method, seed: measured(order.seed) } }
      : {}),
  }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function fail(what: string): never {
  throw new Error(`${what} could not be read.`)
}

function text(value: unknown, what: string): string {
  if (typeof value !== 'string' || !value.trim()) fail(what)
  return value
}

function optionalText(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null
}

function measured(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null
}

function count(value: unknown, what: string): number {
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 0)
    fail(what)
  return value
}

function strings(value: unknown): string[] {
  return Array.isArray(value)
    ? value.filter(
        (item): item is string => typeof item === 'string' && !!item.trim(),
      )
    : []
}

function numberMap(
  value: unknown,
  keep: (item: unknown) => number | null,
): Record<string, number | null> {
  const found: Record<string, number | null> = {}
  if (isObject(value))
    for (const [key, item] of Object.entries(value)) found[key] = keep(item)
  return found
}

function choice<T extends string>(value: unknown, allowed: T[], what: string) {
  if (typeof value !== 'string' || !(allowed as string[]).includes(value))
    fail(what)
  return value as T
}

// Pinned and unset routers report only one of the two fields, so say only what was reported.
export function routerLabel(router: NonNullable<ExperimentConfig['router']>) {
  const parts = [router.mode && `${router.mode} mode`, router.profile].filter(
    Boolean,
  )
  return parts.length > 0 ? parts.join(', ') : 'settings not reported'
}

function parseConfig(value: unknown): ExperimentConfig {
  if (!isObject(value)) fail('A config')
  const router = value.router
  return {
    id: text(value.id, 'A config id'),
    label: text(value.label, 'A config label'),
    agent: optionalText(value.agent) ?? '',
    model: optionalText(value.model) ?? '',
    router: isObject(router)
      ? {
          mode: optionalText(router.mode),
          profile: optionalText(router.profile),
        }
      : null,
    reasoning_effort: optionalText(value.reasoning_effort),
    instructions_version: optionalText(value.instructions_version),
    tools: strings(value.tools),
    snapshots: typeof value.snapshots === 'boolean' ? value.snapshots : null,
    idle_timeout_minutes: measured(value.idle_timeout_minutes),
  }
}

function parseCaseMeasurement(
  value: unknown,
  recorded: boolean,
): CaseMeasurement {
  if (!isObject(value)) fail('A case measurement')
  const repeat = count(value.repeat, 'A case repeat')
  if (!repeat) fail('A case repeat')
  const latency = measured(value.latency_s)
  const cost = measured(value.cost_usd)
  const question = recorded ? optionalText(value.question) : null
  const answer = recorded ? optionalText(value.answer) : null
  return {
    case_id: text(value.case_id, 'A measured case id'),
    category: text(value.category, 'A measured category'),
    repeat,
    latency_s: latency != null && latency >= 0 ? latency : null,
    input_tokens:
      value.input_tokens == null
        ? null
        : count(value.input_tokens, 'Input tokens'),
    output_tokens:
      value.output_tokens == null
        ? null
        : count(value.output_tokens, 'Output tokens'),
    cost_usd: cost != null && cost >= 0 ? cost : null,
    ...(typeof value.passed === 'boolean' ? { passed: value.passed } : {}),
    ...(question || answer ? { recordedText: { question, answer } } : {}),
    ...(value.output_limited === true ? { output_limited: true } : {}),
    ...(nonNegative(value.first_reply_s) != null
      ? { first_reply_s: nonNegative(value.first_reply_s) as number }
      : {}),
    ...(wholeCount(value.retries)
      ? { retries: wholeCount(value.retries) as number }
      : {}),
    ...(parseChecks(value.checks) ? { checks: parseChecks(value.checks) } : {}),
    ...(typeof value.tool_calls === 'number' &&
    Number.isInteger(value.tool_calls) &&
    value.tool_calls >= 0
      ? { tool_calls: value.tool_calls }
      : {}),
  }
}

function nonNegative(value: unknown): number | null {
  const found = measured(value)
  return found != null && found >= 0 ? found : null
}

function wholeCount(value: unknown): number | null {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0
    ? value
    : null
}

// The reliability block only when every count is whole and every rate is a share; otherwise the report has none.
function parseReliability(value: unknown): Reliability | null {
  if (!isObject(value)) return null
  const counts = ['attempts', 'errors', 'timeouts', 'retried', 'retries'].map(
    (key) => wholeCount(value[key]),
  )
  if (counts.some((item) => item == null)) return null
  const [attempts, errors, timeouts, retried, retries] = counts as number[]
  const stopped = wholeCount(value.retries_before_stop)
  const share = (item: unknown) => {
    const found = measured(item)
    return found != null && found >= 0 && found <= 1 ? found : null
  }
  return {
    attempts,
    errors,
    error_rate: share(value.error_rate),
    timeouts,
    timeout_rate: share(value.timeout_rate),
    retried,
    retry_rate: share(value.retry_rate),
    retries,
    ...(stopped && stopped <= retries ? { retries_before_stop: stopped } : {}),
  }
}

function parseAgreement(value: unknown): ExperimentResult['case_agreement'] {
  if (!isObject(value)) return null
  const cases = wholeCount(value.cases)
  const agreeing = wholeCount(value.agreeing)
  if (cases == null || agreeing == null || agreeing > cases) return null
  const rate = measured(value.rate)
  return {
    cases,
    agreeing,
    rate: rate != null && rate >= 0 && rate <= 1 ? rate : null,
  }
}

function isNotPassedOutcome(
  value: unknown,
): value is Exclude<Outcome, 'passed'> {
  return (
    typeof value === 'string' &&
    value !== 'passed' &&
    (OUTCOMES as readonly string[]).includes(value)
  )
}

// The counts only when every outcome is a whole, non-negative number; otherwise the report has none.
function parseOutcomeCounts(
  value: unknown,
): { outcome_counts: Record<Outcome, number> } | null {
  if (!isObject(value)) return null
  const counts = {} as Record<Outcome, number>
  for (const name of OUTCOMES) {
    const item = value[name]
    if (typeof item !== 'number' || !Number.isInteger(item) || item < 0)
      return null
    counts[name] = item
  }
  return { outcome_counts: counts }
}

function parseResult(
  value: unknown,
  recorded: boolean,
  legacyQuick: boolean,
): ExperimentResult {
  if (!isObject(value)) fail('A result')
  const rate = value.pass_rate
  const judge = value.judge_score
  const latency = value.latency_s
  const tokens = value.tokens
  const picks = value.router_picks
  const filterStops = value.safety_filter_stops
  return {
    config_id: text(value.config_id, 'A result config id'),
    ...(value.scoring_mode === 'quick_check' || legacyQuick
      ? { scoring_mode: 'quick_check' as const }
      : {}),
    ...(filterStops === undefined
      ? {}
      : {
          safety_filter_stops: count(
            filterStops,
            'The safety filter stop count',
          ),
        }),
    repeats: count(value.repeats, 'The repeat count'),
    case_count: count(value.case_count, 'The case count'),
    pass_rate: isObject(rate)
      ? {
          mean: measured(rate.mean),
          min: measured(rate.min),
          max: measured(rate.max),
          per_repeat: Array.isArray(rate.per_repeat)
            ? rate.per_repeat.map(measured)
            : null,
        }
      : null,
    category_pass_rates: numberMap(value.category_pass_rates, measured),
    judge_score: isObject(judge)
      ? {
          mean: measured(judge.mean),
          stdev: measured(judge.stdev),
          scale: optionalText(judge.scale),
        }
      : null,
    latency_s: isObject(latency)
      ? {
          p50: measured(latency.p50),
          p95: measured(latency.p95),
          first_reply_p50: measured(latency.first_reply_p50),
          ...('p99' in latency ? { p99: measured(latency.p99) } : {}),
          ...('first_reply_p95' in latency
            ? { first_reply_p95: measured(latency.first_reply_p95) }
            : {}),
          ...(wholeCount(latency.first_reply_measured) != null
            ? {
                first_reply_measured: wholeCount(
                  latency.first_reply_measured,
                ) as number,
              }
            : {}),
        }
      : null,
    cold_start_s: measured(value.cold_start_s),
    tokens: isObject(tokens)
      ? {
          input_mean: measured(tokens.input_mean),
          output_mean: measured(tokens.output_mean),
        }
      : null,
    cost_per_100_conversations_usd: measured(
      value.cost_per_100_conversations_usd,
    ),
    ...('price_table' in value
      ? { price_table: parsePriceTable(value.price_table) }
      : {}),
    case_measurements: Array.isArray(value.case_measurements)
      ? value.case_measurements.map((row) =>
          parseCaseMeasurement(row, recorded),
        )
      : undefined,
    failed_cases: Array.isArray(value.failed_cases)
      ? value.failed_cases.flatMap((item) =>
          isObject(item) &&
          typeof item.case_id === 'string' &&
          typeof item.category === 'string'
            ? [
                {
                  case_id: item.case_id,
                  category: item.category,
                  repeat: measured(item.repeat),
                  reason: optionalText(item.reason) ?? '',
                  ...(isNotPassedOutcome(item.outcome)
                    ? { outcome: item.outcome }
                    : {}),
                },
              ]
            : [],
        )
      : [],
    ...(parseOutcomeCounts(value.outcome_counts) ?? {}),
    router_picks: isObject(picks)
      ? (Object.fromEntries(
          Object.entries(picks).filter(
            (entry): entry is [string, number] =>
              typeof entry[1] === 'number' && entry[1] >= 0,
          ),
        ) as Record<string, number>)
      : null,
    ...('cost_per_successful_task_usd' in value
      ? {
          cost_per_successful_task_usd: nonNegative(
            value.cost_per_successful_task_usd,
          ),
        }
      : {}),
    ...('reliability' in value
      ? { reliability: parseReliability(value.reliability) }
      : {}),
    ...('case_agreement' in value
      ? { case_agreement: parseAgreement(value.case_agreement) }
      : {}),
    ...evaluatorScores(value.evaluator_scores),
  }
}

function evaluatorScores(value: unknown) {
  const scores = parseEvaluatorScores(value)
  return scores ? { evaluator_scores: scores } : {}
}

function parseBootstrap(value: unknown): Bootstrap | undefined {
  if (!isObject(value)) return
  const { resamples, seed, comparisons, adjustment } = value
  if (
    typeof resamples === 'number' &&
    Number.isInteger(resamples) &&
    resamples > 0 &&
    typeof seed === 'number' &&
    Number.isInteger(seed) &&
    seed >= 0 &&
    typeof comparisons === 'number' &&
    Number.isInteger(comparisons) &&
    comparisons > 0 &&
    (adjustment === null || adjustment === 'bonferroni')
  )
    return { resamples, seed, comparisons, adjustment }
}

function parseComparison(value: unknown): Comparison {
  if (!isObject(value)) fail('A comparison')
  const cost = isObject(value.cost_comparison) ? value.cost_comparison : null
  const bootstrap = isObject(value.paired_pass_rate)
    ? parseBootstrap(value.paired_pass_rate.bootstrap)
    : undefined
  const stored = parseBootstrap(value.stored_bootstrap)
  return {
    config_id: text(value.config_id, 'A comparison config id'),
    vs: text(value.vs, 'A comparison baseline'),
    pass_rate_delta: measured(value.pass_rate_delta),
    latency_p50_delta_pct: measured(value.latency_p50_delta_pct),
    cost_delta_pct:
      cost?.status === 'unavailable' ? null : measured(value.cost_delta_pct),
    ...(cost
      ? {
          cost_comparison: {
            status: choice(
              cost.status,
              ['recorded', 'repriced', 'unavailable'] as const,
              'A cost comparison',
            ),
            price_table: parsePriceTable(cost.price_table),
            baseline_per_100_usd: measured(cost.baseline_per_100_usd),
            candidate_per_100_usd: measured(cost.candidate_per_100_usd),
            reason: optionalText(cost.reason),
          },
        }
      : {}),
    cold_start_delta_pct:
      'cold_start_delta_pct' in value
        ? measured(value.cold_start_delta_pct)
        : undefined,
    category_deltas: isObject(value.category_deltas)
      ? numberMap(value.category_deltas, measured)
      : null,
    verdict: choice(value.verdict, verdictKeys, 'A verdict'),
    reasons: strings(value.reasons),
    stored_verdict: verdictKeys.includes(value.stored_verdict as Verdict)
      ? (value.stored_verdict as Verdict)
      : null,
    verdict_basis:
      value.verdict_basis === 'current_rules' ||
      value.verdict_basis === 'not_recomputable'
        ? value.verdict_basis
        : null,
    ...(bootstrap ? { paired_pass_rate: { bootstrap } } : {}),
    ...(stored ? { stored_bootstrap: stored } : {}),
  }
}

// A limit that is missing stays undefined, so "not in the report" differs from "not judged".
const limit = (value: unknown) =>
  value === undefined ? undefined : measured(value)

function parseThresholds(value: unknown): Thresholds | null {
  if (!isObject(value)) return null
  return {
    max_pass_rate_drop: limit(value.max_pass_rate_drop),
    max_p50_latency_increase_pct: limit(value.max_p50_latency_increase_pct),
    max_cost_increase_pct: limit(value.max_cost_increase_pct),
    max_cold_start_increase_pct: limit(value.max_cold_start_increase_pct),
    min_repeats: limit(value.min_repeats),
    min_cases: limit(value.min_cases),
    safety_categories: Array.isArray(value.safety_categories)
      ? strings(value.safety_categories)
      : null,
  }
}

function parseSources(value: unknown): Source[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) =>
    isObject(item) && typeof item.ref === 'string' && item.ref.trim()
      ? [
          {
            kind: optionalText(item.kind),
            ref: item.ref,
            note: optionalText(item.note),
          },
        ]
      : [],
  )
}

function parsePriceTable(value: unknown): PriceTable | null {
  if (!isObject(value)) return null
  const table: PriceTable = {
    file: optionalText(value.file),
    source: optionalText(value.source),
    retrieved_on: optionalText(value.retrieved_on),
    currency: optionalText(value.currency),
    unit: optionalText(value.unit),
    region: optionalText(value.region),
    deployment_type: optionalText(value.deployment_type),
  }
  return Object.values(table).some(Boolean) ? table : null
}

export function parseReportList(value: unknown): ReportSummary[] {
  if (!isObject(value) || !Array.isArray(value.reports))
    fail('The list of reports')
  return value.reports
    .filter((item) => !(isObject(item) && item.origin === 'lab'))
    .map((item): ReportSummary => {
      if (!isObject(item)) fail('A report summary')
      const verdicts = isObject(item.verdicts) ? item.verdicts : {}
      return {
        id: text(item.id, 'A report id'),
        title: text(item.title, 'A report title'),
        created_at: text(item.created_at, 'A report date'),
        mode: choice(item.mode, modeKeys, 'A report mode'),
        evidence_class: evidenceClass(item.evidence_class),
        case_count: count(item.case_count, 'A report case count'),
        config_count: count(item.config_count, 'A report config count'),
        baseline_label: optionalText(item.baseline_label) ?? '',
        agents: Array.isArray(item.agents)
          ? item.agents.filter(
              (agent): agent is string => typeof agent === 'string',
            )
          : [],
        verdicts: {
          ok: measured(verdicts.ok) ?? 0,
          improvement: measured(verdicts.improvement) ?? 0,
          regression: measured(verdicts.regression) ?? 0,
          inconclusive: measured(verdicts.inconclusive) ?? 0,
        },
        origin: listedOrigin(item.origin),
      }
    })
}

export function parseReport(value: unknown): ExperimentReport {
  if (!isObject(value)) fail('The report')
  const dataset = isObject(value.dataset) ? value.dataset : fail('The dataset')
  const configs = Array.isArray(value.configs)
    ? value.configs.map(parseConfig)
    : fail('The configs')
  const ids = new Set(configs.map((config) => config.id))
  const baseline = text(value.baseline_config_id, 'The baseline')
  if (!configs.length || ids.size !== configs.length || !ids.has(baseline))
    fail('The configs')
  const provenance = parseProvenance(value.provenance)
  const legacyQuick =
    configs.length === 1 &&
    (provenance?.runner === 'Lab Evaluate page' ||
      provenance?.runner === 'evaluations/experiments.py quick')
  const results = (
    Array.isArray(value.results)
      ? value.results.map((result) =>
          parseResult(
            result,
            value.origin !== 'lab' &&
              value.evidence_class === 'recorded_from_live',
            legacyQuick,
          ),
        )
      : []
  ).filter((result) => ids.has(result.config_id))
  const comparisons = (
    Array.isArray(value.comparisons)
      ? value.comparisons.map(parseComparison)
      : []
  ).filter((item) => ids.has(item.config_id) && ids.has(item.vs))
  const categories: Record<string, number> = {}
  if (isObject(dataset.categories))
    for (const [name, size] of Object.entries(dataset.categories))
      if (typeof size === 'number' && Number.isInteger(size) && size >= 0)
        categories[name] = size
  return {
    experiment_id: text(value.experiment_id, 'The report id'),
    title: text(value.title, 'The report title'),
    created_at: text(value.created_at, 'The report date'),
    mode: choice(value.mode, modeKeys, 'The report mode'),
    evidence_class: evidenceClass(value.evidence_class),
    provenance,
    ...(value.origin === 'lab' ||
    value.origin === 'cli' ||
    value.origin === 'reference'
      ? { origin: value.origin }
      : {}),
    notes: strings(value.notes),
    dataset: {
      id: text(dataset.id, 'The dataset id'),
      fingerprint: optionalText(dataset.fingerprint) ?? '',
      case_count: count(dataset.case_count, 'The dataset case count'),
      categories,
    },
    baseline_config_id: baseline,
    configs,
    results,
    comparisons,
    limits: strings(value.limits),
    thresholds: parseThresholds(value.thresholds),
    sources: parseSources(value.sources),
    price_table: parsePriceTable(value.price_table),
  }
}

export const resultFor = (report: ExperimentReport, configId: string) =>
  report.results.find((result) => result.config_id === configId) ?? null

export const isQuickCheck = (report: ExperimentReport) =>
  report.configs.length === 1 &&
  resultFor(report, report.baseline_config_id)?.scoring_mode === 'quick_check'

// The comparison of a config with the report's baseline.
export const comparisonFor = (report: ExperimentReport, configId: string) =>
  report.comparisons.find(
    (item) =>
      item.config_id === configId && item.vs === report.baseline_config_id,
  ) ?? null

const trim = (value: number, digits: number) => Number(value.toFixed(digits))
const MINUS = '\u2212'
const signed = (value: number, shown: string) =>
  value > 0 ? `+${shown}` : value < 0 ? `${MINUS}${shown}` : shown

export const percent = (fraction: number | null) =>
  fraction === null ? NOT_MEASURED : formatPercent(fraction)

export const range = (low: number | null, high: number | null) =>
  low === null || high === null
    ? null
    : `${percentNumber(low)}\u2013${percentNumber(high)}%`

export const seconds = (value: number | null) =>
  value === null ? NOT_MEASURED : `${trim(value, 1)} s`

export const dollars = (value: number | null, subDollarDigits = 3) =>
  value === null
    ? NOT_MEASURED
    : `$${value.toFixed(value < 1 ? subDollarDigits : 2)}`

export const whole = (value: number | null) =>
  value === null ? NOT_MEASURED : Math.round(value).toLocaleString('en-US')

export const minutes = (value: number | null) =>
  value === null ? NOT_MEASURED : `${value} min`

export function score(judge: ExperimentResult['judge_score']): {
  value: string
  detail: string | null
} {
  if (!judge || judge.mean === null)
    return { value: NOT_MEASURED, detail: null }
  const parts = [
    judge.stdev === null ? '' : `spread \u00b1${trim(judge.stdev, 2)}`,
    judge.scale ? `scale ${judge.scale}` : '',
  ].filter(Boolean)
  return {
    value: String(trim(judge.mean, 2)),
    detail: parts.length ? parts.join(', ') : null,
  }
}

export type Change = {
  arrow: '\u25b2' | '\u25bc' | '='
  text: string
  tone: 'good' | 'bad' | 'same'
  word: 'better' | 'worse' | 'no change'
}

// A change from the baseline. `better` says which direction is an improvement.
export function change(
  delta: number | null,
  unit: 'points' | 'percent',
  better: 'higher' | 'lower',
): Change | null {
  if (delta === null) return null
  const size = unit === 'points' ? trim(delta * 100, 1) : trim(delta, 0)
  if (size === 0)
    return { arrow: '=', text: 'No change', tone: 'same', word: 'no change' }
  const shown = String(Math.abs(size))
  const label =
    unit === 'points'
      ? `${signed(size, shown)} ${Math.abs(size) === 1 ? 'point' : 'points'}`
      : `${signed(size, shown)}%`
  const improved = size > 0 === (better === 'higher')
  return {
    arrow: size > 0 ? '\u25b2' : '\u25bc',
    text: label,
    tone: improved ? 'good' : 'bad',
    word: improved ? 'better' : 'worse',
  }
}

export function dateLabel(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleDateString('en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        timeZone: 'UTC',
      })
}

export function categoryNames(report: ExperimentReport): string[] {
  const names = Object.keys(report.dataset.categories)
  for (const result of report.results)
    for (const name of Object.keys(result.category_pass_rates))
      if (!names.includes(name)) names.push(name)
  return names
}

export type FailedGroup = {
  case_id: string
  category: string
  repeats: number[]
  reasons: string[]
}

// One row per failed case, with the repeats that failed and the distinct reasons.
export function groupFailures(
  failures: FailedCase[],
  category = '',
): FailedGroup[] {
  const groups = new Map<string, FailedGroup>()
  for (const item of failures) {
    if (category && item.category !== category) continue
    const key = `${item.category}\u0000${item.case_id}`
    const group = groups.get(key) ?? {
      case_id: item.case_id,
      category: item.category,
      repeats: [],
      reasons: [],
    }
    if (item.repeat !== null && !group.repeats.includes(item.repeat))
      group.repeats.push(item.repeat)
    if (item.reason && !group.reasons.includes(item.reason))
      group.reasons.push(item.reason)
    groups.set(key, group)
  }
  return [...groups.values()]
    .map((group) => ({
      ...group,
      repeats: group.repeats.sort((a, b) => a - b),
    }))
    .sort(
      (a, b) =>
        b.repeats.length - a.repeats.length ||
        a.case_id.localeCompare(b.case_id),
    )
}

export type RouterRow = { model: string; count: number; share: number }

export const NOT_LISTED = 'Not listed'

// The pass rate of each run, as written in the report. A run with no value says so.
export function perRunLabel(values: (number | null)[] | null | undefined) {
  return values?.length
    ? values
        .map((value) => (value === null ? 'not measured' : percent(value)))
        .join(', ')
    : null
}

// The change in a kind of case. A change the report lists is used; otherwise it is worked out.
export function categoryDelta(
  comparison: Comparison | null,
  name: string,
  rate: number | null,
  base: number | null,
) {
  const listed = comparison?.category_deltas?.[name]
  if (typeof listed === 'number') return listed
  return rate !== null && base !== null ? rate - base : null
}

export type LimitRow = { label: string; value: string }

const notJudged = 'Not judged'
const notSet = 'Not set'

// The limits behind the verdicts, in plain words. A limit the report left out is not shown.
export function limitRows(thresholds: Thresholds | null): LimitRow[] {
  if (!thresholds) return []
  const rows: LimitRow[] = []
  const add = (label: string, value: string | undefined) => {
    if (value !== undefined) rows.push({ label, value })
  }
  const points = (value: number | null | undefined) =>
    value === undefined
      ? undefined
      : value === null
        ? notJudged
        : `${trim(value * 100, 1)} ${trim(value * 100, 1) === 1 ? 'point' : 'points'}`
  const slower = (value: number | null | undefined, word: string) =>
    value === undefined
      ? undefined
      : value === null
        ? notJudged
        : `${trim(value, 1)}% ${word}`
  add('Pass rate can drop by up to', points(thresholds.max_pass_rate_drop))
  add(
    'Typical reply time can grow by up to',
    slower(thresholds.max_p50_latency_increase_pct, 'slower'),
  )
  add(
    'Cost can grow by up to',
    slower(thresholds.max_cost_increase_pct, 'more'),
  )
  add(
    'Cold start can grow by up to',
    slower(thresholds.max_cold_start_increase_pct, 'slower'),
  )
  const atLeast = (value: number | null | undefined) =>
    value === undefined
      ? undefined
      : value === null
        ? notSet
        : `At least ${whole(value)}`
  add('Runs needed for a verdict', atLeast(thresholds.min_repeats))
  add('Cases needed for a verdict', atLeast(thresholds.min_cases))
  if (thresholds.safety_categories?.length)
    add(
      'Kinds of case treated as safety',
      thresholds.safety_categories.join(', '),
    )
  return rows
}

// What the report says about the code and models behind it, as label and value pairs. Missing facts are left out.
export function provenanceRows(
  provenance: Provenance | null,
): { label: string; value: string }[] {
  if (!provenance) return []
  const rows: { label: string; value: string }[] = []
  if (provenance.built_with_commit)
    rows.push({
      label: 'Built from commit',
      value: provenance.built_with_dirty_tree
        ? `${provenance.built_with_commit} (with uncommitted changes)`
        : provenance.built_with_commit,
    })
  if (provenance.model_revision)
    rows.push({ label: 'Model version', value: provenance.model_revision })
  const reported = Object.entries(provenance.models_reported).filter(
    ([, models]) => models.length > 0,
  )
  if (reported.length)
    rows.push({
      label: 'Models that answered',
      value: reported
        .map(([config, models]) => `${config}: ${models.join(', ')}`)
        .join('; '),
    })
  if (provenance.runner)
    rows.push({ label: 'Run by', value: provenance.runner })
  if (provenance.run_order) {
    const { method, seed } = provenance.run_order
    rows.push({
      label: 'Run order',
      value: seed === null ? method : `${method} (seed ${seed})`,
    })
  }
  return rows
}

export function bootstrapRows(comparison: Comparison | null) {
  const rows: { label: string; value: string }[] = []
  const paired = comparison?.paired_pass_rate?.bootstrap
  const stored =
    comparison?.stored_bootstrap ??
    (comparison?.verdict_basis !== 'current_rules' ? paired : undefined)
  const current =
    comparison?.verdict_basis === 'current_rules' ? paired : undefined
  for (const [label, method] of [
    ['Current case bootstrap', current],
    ['Stored case bootstrap', stored],
  ] as const) {
    if (!method) continue
    const { resamples, seed, comparisons, adjustment } = method
    rows.push({
      label,
      value: `${resamples.toLocaleString('en-US')} resamples, seed ${seed}, ${comparisons} ${comparisons === 1 ? 'comparison' : 'comparisons'}${adjustment ? ' (Bonferroni-adjusted)' : ''}`,
    })
  }
  return rows
}

export function priceSummary(table: PriceTable | null): string[] {
  if (!table) return []
  const unit = [table.currency, table.unit].filter(Boolean).join(' ')
  return [
    unit && `Prices in ${unit}`,
    table.retrieved_on && `Retrieved ${table.retrieved_on}`,
    table.region && `Region ${table.region}`,
    table.deployment_type && `Deployment type ${table.deployment_type}`,
    table.file && `File ${table.file}`,
  ].filter((part): part is string => !!part)
}

// Opens on a real result: the newest live run that compares two or more setups, then the newest measured
// comparison. Copied or made-up numbers open only when nothing measured compares setups.
// A single-setup report has nothing to compare. The list is newest first.
export function defaultReportId(reports: ReportSummary[]) {
  const compared = reports.filter((item) => item.config_count >= 2)
  const real = compared.filter((item) => !isUnmeasured(item.evidence_class))
  return (
    (
      real.find((item) => item.mode === 'live') ??
      real[0] ??
      compared.find((item) => item.evidence_class !== 'illustrative') ??
      compared[0] ??
      reports[0]
    )?.id ?? ''
  )
}

// The reports that include this agent. An empty agent means every report.
export function reportsForAgent(reports: ReportSummary[], agent: string) {
  return agent ? reports.filter((item) => item.agents.includes(agent)) : reports
}

// The agents that any report covers, in name order. Reports are keyed by setup, so this is read from each
// report's list of agents.
export function reportAgents(reports: ReportSummary[]) {
  return [...new Set(reports.flatMap((item) => item.agents))].sort()
}

// The report the library's Evaluate action opens for this agent: the same pick the Evaluate page makes
// once it is narrowed to that agent. It is empty when no report includes the agent.
export function reportForAgent(reports: ReportSummary[] | null, agent: string) {
  return defaultReportId(reportsForAgent(reports ?? [], agent))
}

export function routerRows(picks: Record<string, number> | null): RouterRow[] {
  if (!picks) return []
  const total = Object.values(picks).reduce((sum, item) => sum + item, 0)
  return Object.entries(picks)
    .map(([model, picked]) => ({
      model,
      count: picked,
      share: total ? picked / total : 0,
    }))
    .sort((a, b) => b.count - a.count || a.model.localeCompare(b.model))
}

export const scaleTo = (
  value: number,
  from: [number, number],
  to: [number, number],
) =>
  from[1] === from[0]
    ? to[0]
    : to[0] + ((value - from[0]) / (from[1] - from[0])) * (to[1] - to[0])

type Clause = { text: string; bad: boolean }

const list = (items: string[]) =>
  new Intl.ListFormat('en-US', { type: 'conjunction' }).format(items)

// A change smaller than this is called "about the same" in the headline.
const SMALL_PERCENT = 5
const SMALL_POINTS = 0.005

// One plain sentence about a setup next to the baseline. Only what was measured is said.
// A regression the three numbers do not show (such as a safety drop) is still named.
export function headline(
  label: string,
  comparison: Comparison | null,
  result: ExperimentResult | null,
  baseline?: string,
): string {
  if (!comparison) {
    const rate = result?.pass_rate?.mean ?? null
    return rate === null
      ? `${label} has no pass rate in this report.`
      : `${label} passes ${percent(rate)} of its checks.`
  }
  const clauses: Clause[] = []
  const speed = comparison.latency_p50_delta_pct
  if (speed !== null) {
    const size = Math.round(Math.abs(speed))
    clauses.push(
      Math.abs(speed) < SMALL_PERCENT
        ? { text: 'is about as fast', bad: false }
        : speed < 0
          ? { text: `is ${size}% faster`, bad: false }
          : { text: `is ${size}% slower`, bad: true },
    )
  }
  const quality = comparison.pass_rate_delta
  if (quality !== null) {
    const size = trim(Math.abs(quality) * 100, 1)
    clauses.push(
      Math.abs(quality) < SMALL_POINTS
        ? { text: 'passes the same checks', bad: false }
        : quality > 0
          ? { text: `passes more checks (+${size} points)`, bad: false }
          : { text: `passes fewer checks (${MINUS}${size} points)`, bad: true },
    )
  }
  const cost = comparison.cost_delta_pct
  if (cost !== null) {
    const size = Math.round(Math.abs(cost))
    clauses.push(
      Math.abs(cost) < SMALL_PERCENT
        ? { text: 'costs about the same', bad: false }
        : cost < 0
          ? { text: `costs ${size}% less`, bad: false }
          : { text: `costs ${size}% more`, bad: true },
    )
  }
  if (comparison.verdict === 'regression' && !clauses.some((item) => item.bad))
    clauses.push({ text: 'did worse on an important check', bad: true })
  if (!clauses.length)
    return `${label} has nothing measured to compare with the baseline.`
  const good = clauses.filter((item) => !item.bad).map((item) => item.text)
  const bad = clauses.filter((item) => item.bad).map((item) => item.text)
  const body =
    good.length && bad.length
      ? `${list(good)}, but ${list(bad)}`
      : list(good.length ? good : bad)
  const caveats = [
    cost === null ? 'cost was not measured' : null,
    comparison.verdict === 'inconclusive'
      ? 'there is not enough evidence to decide'
      : null,
  ].filter((item) => item !== null)
  const sentence = `${label} ${body}${caveats.length ? `; ${caveats.join('; ')}` : ''}`
  return baseline ? `Compared with ${baseline}, ${sentence}` : sentence
}

export type ChartPoint = {
  id: string
  label: string
  seconds: number
  rate: number
}

// Setups with both a pass rate and a typical reply time, for the one chart.
export function chartPoints(report: ExperimentReport): ChartPoint[] {
  return report.configs.flatMap((config) => {
    const result = resultFor(report, config.id)
    const rate = result?.pass_rate?.mean ?? null
    const typical = result?.latency_s?.p50 ?? null
    return rate === null || typical === null
      ? []
      : [{ id: config.id, label: config.label, seconds: typical, rate }]
  })
}
