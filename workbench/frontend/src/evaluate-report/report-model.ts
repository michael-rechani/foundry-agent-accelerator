// The view model of the agent scorecard: plain words and numbers worked out from a parsed report.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Nothing here makes up a score. Readiness comes from the report's own verdicts, and a value that
// was not measured stays empty so the page can say so.
import {
  deltaTone,
  type DeltaTone,
  type LinePoint,
  type Segment,
} from './charts/geometry.ts'
import { MIN_SCORED_ANSWERS, wilson } from './wilson.ts'
import {
  categoryDelta,
  categoryNames,
  categoryTitles,
  change,
  comparisonFor,
  dollars,
  errorSummary,
  isSafetyCategory,
  isUnmeasured,
  percent,
  range,
  resultFor,
  routerRows,
  seconds,
  type Comparison,
  type CaseMeasurement,
  type EvidenceClass,
  type ExperimentConfig,
  type ExperimentReport,
  type ExperimentResult,
  type FailedCase,
  type ReportSummary,
  type Verdict,
} from '../experiments.ts'

export type Readiness = 'ready' | 'attention' | 'not-ready' | 'not-assessed'

// The verdict says whether a setup stayed within the limits this report set. It is not a release decision.
export const readinessLabels: Record<Readiness, string> = {
  ready: 'Within limits',
  attention: 'Not enough evidence',
  'not-ready': 'Outside limits',
  'not-assessed': 'Not assessed',
}

const trim = (value: number, digits: number) => Number(value.toFixed(digits))

// The one rule that turns a report verdict into a readiness word. Copied or made-up numbers get none.
export function readinessFor(
  verdict: Verdict | null | undefined,
  evidence?: EvidenceClass | null,
): Readiness {
  if (isUnmeasured(evidence)) return 'not-assessed'
  if (verdict === 'ok' || verdict === 'improvement') return 'ready'
  if (verdict === 'regression') return 'not-ready'
  if (verdict === 'inconclusive') return 'attention'
  return 'not-assessed'
}

export function readinessSentence(
  readiness: Readiness,
  hasReference: boolean,
  evidence?: EvidenceClass | null,
): string {
  if (evidence === 'illustrative')
    return 'These numbers are made up to show how a report reads, so no verdict is given.'
  if (evidence === 'transcribed')
    return 'These numbers were copied from a summary without the per-run rows, so no verdict is given.'
  switch (readiness) {
    case 'ready':
      return 'Stays within the limits set for this report. That is not a check of production readiness.'
    case 'attention':
      return 'There is not enough evidence to decide yet.'
    case 'not-ready':
      return 'Goes past at least one limit set for this report.'
    default:
      return hasReference
        ? 'This report has no verdict for this setup.'
        : 'This report has one setup, so no limits were checked.'
  }
}

export type ListReadiness = Readiness | 'mixed'

// When the verdict shown is not the one stored at run time, the sentence that says so.
export function storedVerdictNote(
  comparison: Pick<
    Comparison,
    'verdict' | 'stored_verdict' | 'verdict_basis'
  > | null,
): string | null {
  if (!comparison) return null
  const stored = comparison.stored_verdict
  const then = stored ? readinessLabels[readinessFor(stored)] : null
  if (comparison.verdict_basis === 'not_recomputable')
    return then
      ? `The current verdict rules could not check this setup, so no verdict is given. When this report was made, it said: ${then}.`
      : 'The current verdict rules could not check this setup, so no verdict is given.'
  if (!stored || stored === comparison.verdict) return null
  return `Recomputed with the current verdict rules. When this report was made, it said: ${then}.`
}

// For copied or made-up numbers, what the limits would have said, kept apart from any verdict.
export function unmeasuredVerdictNote(
  verdict: Verdict | null | undefined,
  evidence: EvidenceClass | null,
): string | null {
  if (!isUnmeasured(evidence) || !verdict) return null
  return `Against this report's limits, these numbers would read: ${readinessLabels[readinessFor(verdict)]}. That is not a measured result.`
}

export const listReadinessLabels: Record<ListReadiness, string> = {
  ...readinessLabels,
  mixed: 'Mixed results',
}

// A report in the list has not been opened, so it is summed up from the count of each verdict.
export function listReadiness(
  verdicts: ReportSummary['verdicts'],
  evidence?: EvidenceClass | null,
): ListReadiness {
  if (isUnmeasured(evidence)) return 'not-assessed'
  const total =
    verdicts.ok +
    verdicts.improvement +
    verdicts.regression +
    verdicts.inconclusive
  if (!total) return 'not-assessed'
  if (verdicts.regression === total) return 'not-ready'
  if (verdicts.regression > 0) return 'mixed'
  return verdicts.inconclusive > 0 ? 'attention' : 'ready'
}

export type ReportOrigin = 'lab' | 'reference'

export const originLabels: Record<ReportOrigin, string> = {
  lab: 'Run in this Lab',
  reference: 'Reference report',
}

const words = (slug: string) => {
  const spaced = slug.replace(/[-_]+/g, ' ').trim()
  return spaced ? spaced[0].toUpperCase() + spaced.slice(1) : slug
}

// The agent's own name when the Lab knows it, and otherwise its id written out in words.
export function agentName(
  config: ExperimentConfig,
  labels: Record<string, string>,
  fallback: string,
) {
  if (!config.agent) return fallback
  return labels[config.agent] ?? words(config.agent)
}

const plural = (count: number, one: string, many = `${one}s`) =>
  `${count.toLocaleString('en-US')} ${count === 1 ? one : many}`

const wholePercent = (fraction: number) => `${Math.round(fraction * 100)}%`

export type Confidence = {
  runs: number
  cases: number
  repeats: number
  small: boolean
  badge: string
  lines: string[]
}

// How much the numbers rest on. "Small" is said below the report's own minimum, and always below
// MIN_SCORED_ANSWERS scored runs, because a report can set no minimum or a very low one.
export function confidenceFor(
  report: ExperimentReport,
  result: ExperimentResult | null,
): Confidence {
  const cases = result?.case_count || report.dataset.case_count
  const repeats = result?.repeats ?? 0
  const errors = errorSummary(result)
  // With outcome counts, the evidence is the answers that were scored, not every question asked.
  const runs = errors ? errors.scored : cases * repeats
  const needCases = report.thresholds?.min_cases
  const needRepeats = report.thresholds?.min_repeats
  const inconclusive = errors?.inconclusive ?? false
  const belowMinimum =
    (typeof needCases === 'number' && cases < needCases) ||
    (typeof needRepeats === 'number' && repeats < needRepeats)
  const belowFloor = runs < MIN_SCORED_ANSWERS
  const small = inconclusive || belowMinimum || belowFloor
  const rate = result?.pass_rate?.mean
  // The passes behind the pass rate: counted when the report has outcome counts, otherwise only when the
  // rounded rate gives a whole number of the runs.
  const passes =
    result?.outcome_counts?.passed ??
    (typeof rate === 'number' &&
    Math.abs(rate * runs - Math.round(rate * runs)) < 0.01
      ? Math.round(rate * runs)
      : null)
  const interval =
    typeof rate === 'number' && passes !== null ? wilson(passes, runs) : null
  const lines = [
    errors?.errored
      ? `Based on ${plural(runs, 'scored run')}. ${plural(errors.errored, 'more run')} got no answer because of a timeout, an incomplete reply or an unreachable agent, and ${errors.errored === 1 ? 'is' : 'are'} not in the pass rate.`
      : repeats
        ? `Based on ${plural(runs, 'run')}: ${plural(cases, 'case')}, each answered ${plural(repeats, 'time')}.`
        : `Based on ${plural(cases, 'case')}. The report does not say how often each was answered.`,
    'A run is one case answered once. A repeat is the whole test set answered once more.',
  ]
  if (interval && passes !== null)
    lines.push(
      `${passes} of ${plural(runs, 'run')} passed. The pass rate's 95% interval is ${wholePercent(interval.low)}\u2013${wholePercent(interval.high)}: with this many runs, the true rate could be anywhere in it.`,
    )
  if (inconclusive)
    lines.push(
      'Inconclusive: errors this often can hide an unreliable agent, and too few answers are left to read the pass rate as a result.',
    )
  if (typeof needCases === 'number' || typeof needRepeats === 'number') {
    const minimum = [
      typeof needRepeats === 'number' && plural(needRepeats, 'repeat'),
      typeof needCases === 'number' && plural(needCases, 'case'),
    ].filter(Boolean)
    lines.push(
      belowMinimum
        ? `This is below the report's minimum of ${minimum.join(' and ')}, so read the result as a first look.`
        : `This meets the report's minimum of ${minimum.join(' and ')}.`,
    )
  } else {
    lines.push('The report sets no minimum sample size.')
  }
  if (belowFloor && !inconclusive)
    lines.push(
      `Fewer than ${MIN_SCORED_ANSWERS} scored runs, so read the result as a first look.`,
    )
  const size = errors?.errored
    ? plural(runs, 'scored run')
    : repeats
      ? plural(runs, 'run')
      : plural(cases, 'case')
  return {
    runs,
    cases,
    repeats,
    small,
    badge: inconclusive
      ? `${size}, inconclusive`
      : small
        ? `${size}, small sample`
        : size,
    lines,
  }
}

export type Pill = {
  text: string
  tone: DeltaTone
  direction: 'up' | 'down' | 'flat'
}

// The size of a change as a short signed pill. Which direction is good depends on the measure, so the caller says.
export function pillFor(
  delta: number | null | undefined,
  unit: 'points' | 'percent',
  better: 'higher' | 'lower',
): Pill | null {
  if (delta === null || delta === undefined) return null
  const moved = change(delta, unit, better)
  if (!moved) return null
  if (moved.tone === 'same')
    return { text: 'No change', tone: 'neutral', direction: 'flat' }
  return {
    text: moved.text.replace(/ points?$/, ' pts'),
    tone: deltaTone(delta, better),
    direction: delta > 0 ? 'up' : 'down',
  }
}

export type RepeatSeries = {
  // Each repeat the report measured, in order.
  points: LinePoint[]
  // How many repeats the report left unmeasured. A line is never drawn across a gap.
  unmeasured: number
}

// The pass rate of each repeat, as the report lists them.
export function repeatSeries(result: ExperimentResult | null): RepeatSeries {
  const list = result?.pass_rate?.per_repeat ?? []
  const points: LinePoint[] = []
  list.forEach((value, index) => {
    if (value !== null) points.push({ label: `Repeat ${index + 1}`, value })
  })
  return { points, unmeasured: list.length - points.length }
}

// The lowest pass rate the report accepts: the reference setup's pass rate less the drop the report allows.
export function passRateLimit(
  report: ExperimentReport,
  reference: ExperimentResult | null,
) {
  const mean = reference?.pass_rate?.mean
  const drop = report.thresholds?.max_pass_rate_drop
  if (typeof mean !== 'number' || typeof drop !== 'number') return null
  return { value: trim(Math.max(0, mean - drop), 4), label: 'Lowest accepted' }
}

export type Tile = {
  key: 'quality' | 'speed' | 'cost'
  label: string
  value: string | null
  unit: string
  note: string | null
  delta: string | null
  pill: Pill | null
  // The pass rate of each repeat, on the quality tile only.
  series: LinePoint[]
}

const REFERENCE = 'the reference setup'

const pointsText = (delta: number | null) => {
  if (delta === null) return null
  const size = trim(Math.abs(delta) * 100, 1)
  if (size === 0) return `Same as ${REFERENCE}`
  return `${size} ${size === 1 ? 'point' : 'points'} ${delta > 0 ? 'above' : 'below'} ${REFERENCE}`
}

const percentText = (
  delta: number | null | undefined,
  up: string,
  down: string,
) => {
  if (delta === null || delta === undefined) return null
  const size = Math.round(Math.abs(delta))
  if (size === 0) return `About the same as ${REFERENCE}`
  return `${size}% ${delta > 0 ? up : down} than ${REFERENCE}`
}

// The three numbers that matter most, each with its change from the reference setup when there is one.
export function tiles(
  result: ExperimentResult | null,
  comparison: Comparison | null,
): Tile[] {
  const rate = result?.pass_rate ?? null
  const latency = result?.latency_s ?? null
  const cost = result?.cost_per_100_conversations_usd ?? null
  const spread = rate ? range(rate.min, rate.max) : null
  const identical =
    rate !== null &&
    rate.min !== null &&
    rate.max !== null &&
    rate.min === rate.max
  // Only claim "every run" when more than one run backs it.
  const sameEveryRun = identical && (result?.repeats ?? 0) >= 2
  // Different results that round to the same text must not read as a spread like 100-100%.
  const roundsAlike =
    rate !== null &&
    rate.min !== null &&
    rate.max !== null &&
    !identical &&
    percent(rate.min) === percent(rate.max)
  const repeats = repeatSeries(result)
  const errors = errorSummary(result)
  const spreadNote = sameEveryRun
    ? 'Same in every run'
    : roundsAlike
      ? `Runs differed by less than a tenth of a point around ${percent(rate?.min ?? null)}`
      : identical
        ? null
        : spread
          ? `Runs ranged from ${spread}`
          : null
  // Errors are left out of the rate, so the tile says how many there were and never lets them hide.
  const errorNote = !errors?.errored
    ? null
    : errors.inconclusive
      ? `Inconclusive: ${errors.errored} of ${errors.attempted} not answered (errors)`
      : `${errors.errored} not answered (errors), not in this rate`
  return [
    {
      key: 'quality',
      label: 'Quality',
      value: rate?.mean == null ? null : percent(rate.mean),
      unit: 'of checks passed',
      note: errorNote ?? spreadNote,
      delta: comparison ? pointsText(comparison.pass_rate_delta) : null,
      pill:
        comparison && !errors?.inconclusive
          ? pillFor(comparison.pass_rate_delta, 'points', 'higher')
          : null,
      series: repeats.unmeasured === 0 ? repeats.points : [],
    },
    {
      key: 'speed',
      label: 'Speed',
      value: latency?.p50 == null ? null : seconds(latency.p50),
      unit: 'typical reply',
      note:
        latency?.p95 == null
          ? null
          : `Slow replies take ${seconds(latency.p95)}`,
      delta: comparison
        ? percentText(comparison.latency_p50_delta_pct, 'slower', 'faster')
        : null,
      pill: comparison
        ? pillFor(comparison.latency_p50_delta_pct, 'percent', 'lower')
        : null,
      series: [],
    },
    {
      key: 'cost',
      label: 'Estimated cost',
      value: cost === null ? null : dollars(cost),
      // Token counts times list prices: an estimate, not a bill.
      unit: 'per 100 conversations, at list prices',
      note: null,
      delta: comparison
        ? percentText(comparison.cost_delta_pct, 'higher', 'lower')
        : null,
      pill: comparison
        ? pillFor(comparison.cost_delta_pct, 'percent', 'lower')
        : null,
      series: [],
    },
  ]
}

export type LatencyRow = {
  key: 'first' | 'typical' | 'slow'
  label: string
  detail: string
  value: number | null
  reference: number | null
}

// How long replies take: the first words, a typical reply and a slow one, each next to the reference setup's figure.
export function latencyRows(
  result: ExperimentResult | null,
  reference: ExperimentResult | null,
): LatencyRow[] {
  const pick = (
    from: ExperimentResult | null,
    key: 'first_reply_p50' | 'p50' | 'p95',
  ) => from?.latency_s?.[key] ?? null
  return [
    {
      key: 'first',
      label: 'First words',
      detail: 'Typical time to the start of a reply',
      value: pick(result, 'first_reply_p50'),
      reference: pick(reference, 'first_reply_p50'),
    },
    {
      key: 'typical',
      label: 'Typical reply',
      detail: 'Half of replies are faster',
      value: pick(result, 'p50'),
      reference: pick(reference, 'p50'),
    },
    {
      key: 'slow',
      label: 'Slow reply',
      detail: '95% of replies are faster',
      value: pick(result, 'p95'),
      reference: pick(reference, 'p95'),
    },
  ]
}

// Which models answered and how many cases each took, most first. Empty when the report has no router picks.
export function modelSegments(result: ExperimentResult | null): Segment[] {
  return routerRows(result?.router_picks ?? null).map((row) => ({
    key: row.model,
    label: row.model,
    value: row.count,
  }))
}

// The count of each verdict in a report, as parts of one bar.
export function verdictSegments(
  verdicts: ReportSummary['verdicts'],
): Segment[] {
  return [
    { key: 'ok', label: 'within limits', value: verdicts.ok, tone: 'teal' },
    {
      key: 'improvement',
      label: 'improved',
      value: verdicts.improvement,
      tone: 'lime',
    },
    {
      key: 'inconclusive',
      label: 'unclear',
      value: verdicts.inconclusive,
      tone: 'amber',
    },
    {
      key: 'regression',
      label: 'past a limit',
      value: verdicts.regression,
      tone: 'red',
    },
  ]
}

export type SetupRow = {
  id: string
  label: string
  reference: boolean
  passRate: number | null
  typical: number | null
  cost: number | null
}

// Every setup in a report with the three headline numbers, as measured.
export function setupRows(report: ExperimentReport): SetupRow[] {
  return report.configs.map((config) => {
    const result = resultFor(report, config.id)
    return {
      id: config.id,
      label: config.label,
      reference: config.id === report.baseline_config_id,
      passRate: result?.pass_rate?.mean ?? null,
      typical: result?.latency_s?.p50 ?? null,
      cost: result?.cost_per_100_conversations_usd ?? null,
    }
  })
}

export type KindRow = {
  name: string
  title: string
  safety: boolean
  cases: number | null
  rate: number | null
  reference: number | null
  delta: string | null
  pill: Pill | null
  failedCases: number
}

// The pass rate for each kind of test, with the change from the reference setup and how many of its cases did not pass.
export function kindRows(
  report: ExperimentReport,
  result: ExperimentResult | null,
  reference: ExperimentResult | null,
  comparison: Comparison | null,
): KindRow[] {
  const failed = new Map<string, Set<string>>()
  for (const item of result?.failed_cases ?? []) {
    const ids = failed.get(item.category) ?? new Set<string>()
    ids.add(item.case_id)
    failed.set(item.category, ids)
  }
  return categoryNames(report).map((name): KindRow => {
    const rate = result?.category_pass_rates[name] ?? null
    const referenceRate = reference?.category_pass_rates[name] ?? null
    const kindDelta = comparison
      ? categoryDelta(comparison, name, rate, referenceRate)
      : null
    const move = comparison ? change(kindDelta, 'points', 'higher') : null
    return {
      name,
      title: categoryTitles[name] ?? name,
      safety: isSafetyCategory(name, report.thresholds?.safety_categories),
      cases: report.dataset.categories[name] ?? null,
      rate,
      reference: comparison ? referenceRate : null,
      delta: move && move.word !== 'no change' ? move.text : null,
      pill:
        move && move.word !== 'no change'
          ? pillFor(kindDelta, 'points', 'higher')
          : null,
      failedCases: failed.get(name)?.size ?? 0,
    }
  })
}

// A case the platform's content filter rejected was never answered by the agent.
export const isBlockedReason = (reason: string) =>
  /^blocked by the platform content filter/i.test(reason.trim())

export type CaseStatus = 'failed' | 'blocked' | 'both'

// What happened to one Quick Check question, named from the fixed reason the Lab writes.
export function quickCheckStatus(reason: string | undefined) {
  if (!reason) return 'Passed'
  if (isBlockedReason(reason)) return 'Content filter'
  if (reason === 'the agent did not answer in time') return 'Timed out'
  if (reason === 'the agent gave no complete answer') return 'Incomplete reply'
  if (reason === 'the agent could not be reached') return 'Request failed'
  if (reason === 'the answer was empty') return 'Empty answer'
  if (
    reason ===
    "the reply hit Quick Check's output limit before any answer text was returned"
  )
    return 'Output limit'
  return 'Did not match'
}

export type QuickCheckOutcome = {
  item: CaseMeasurement
  reason: string | undefined
  status: string
  // Only answers that came back are checked.
  checked: boolean
}

export function quickCheckOutcomes({
  result,
}: Pick<Subject, 'result'>): QuickCheckOutcome[] {
  return (result?.case_measurements ?? []).map((item) => {
    const reason = result?.failed_cases.find(
      (failure) => failure.case_id === item.case_id,
    )?.reason
    const status = quickCheckStatus(reason)
    return {
      item,
      reason,
      status,
      checked: status === 'Passed' || status === 'Did not match',
    }
  })
}

export type QuickCheckTally = {
  passed: number
  checked: number
  // "1 blocked · 1 timed out": the questions that could not be checked.
  uncheckedNote: string
}

// The Quick Check headline: how many checked answers passed, and what could not be checked.
export function quickCheckTally(
  outcomes: QuickCheckOutcome[],
): QuickCheckTally {
  const checked = outcomes.filter((outcome) => outcome.checked)
  const unchecked = new Map<string, number>()
  for (const outcome of outcomes) {
    if (!outcome.checked)
      unchecked.set(outcome.status, (unchecked.get(outcome.status) ?? 0) + 1)
  }
  return {
    passed: checked.filter((outcome) => !outcome.reason).length,
    checked: checked.length,
    uncheckedNote: Array.from(
      unchecked,
      ([status, count]) =>
        `${count} ${status === 'Content filter' ? 'blocked' : status.toLowerCase()}`,
    ).join(' \u00b7 '),
  }
}

export type CaseOutcome = {
  caseId: string
  category: string
  status: CaseStatus
  failedCount: number
  blockedCount: number
  reasons: string[]
}

// One row for each case that did not pass, with its distinct reasons, the most often missed first.
export function caseOutcomes(failures: FailedCase[]): CaseOutcome[] {
  const found = new Map<string, CaseOutcome>()
  for (const item of failures) {
    const key = `${item.category}\u0000${item.case_id}`
    const row = found.get(key) ?? {
      caseId: item.case_id,
      category: item.category,
      status: 'failed' as CaseStatus,
      failedCount: 0,
      blockedCount: 0,
      reasons: [],
    }
    if (isBlockedReason(item.reason)) row.blockedCount++
    else row.failedCount++
    if (item.reason && !row.reasons.includes(item.reason))
      row.reasons.push(item.reason)
    found.set(key, row)
  }
  const total = (row: CaseOutcome) => row.failedCount + row.blockedCount
  return [...found.values()]
    .map((row) => ({
      ...row,
      status: (row.blockedCount === 0
        ? 'failed'
        : row.failedCount === 0
          ? 'blocked'
          : 'both') as CaseStatus,
    }))
    .sort((a, b) => total(b) - total(a) || a.caseId.localeCompare(b.caseId))
}

export const statusLabels: Record<CaseStatus, string> = {
  failed: 'Failed',
  blocked: 'Blocked',
  both: 'Failed and blocked',
}

// "Failed in 2 of 3 runs; blocked in 1 of 3 runs". The count of runs is left out when the report has none.
export function runsSentence(row: CaseOutcome, repeats: number) {
  const part = (count: number, word: string) =>
    count
      ? `${word} in ${count}${repeats ? ` of ${repeats}` : ''} ${(repeats || count) === 1 ? 'run' : 'runs'}`
      : null
  const text = [
    part(row.failedCount, 'failed'),
    part(row.blockedCount, 'blocked'),
  ]
    .filter(Boolean)
    .join('; ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

export type Subject = {
  reference: ExperimentConfig
  setup: ExperimentConfig
  result: ExperimentResult | null
  referenceResult: ExperimentResult | null
  comparison: Comparison | null
}

// The setup the scorecard is about, with the reference setup it is compared with when the report has one.
// A report of one setup is about that setup and has nothing to compare it with.
export function subjectOf(report: ExperimentReport, pickedId: string): Subject {
  const reference =
    report.configs.find((config) => config.id === report.baseline_config_id) ??
    report.configs[0]
  const others = report.configs.filter((config) => config.id !== reference.id)
  const setup =
    others.find((config) => config.id === pickedId) ??
    others.find((config) => comparisonFor(report, config.id)) ??
    others[0] ??
    reference
  return {
    reference,
    setup,
    result: resultFor(report, setup.id),
    referenceResult: resultFor(report, reference.id),
    comparison:
      setup.id === reference.id ? null : comparisonFor(report, setup.id),
  }
}
