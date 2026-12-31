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
import { formatPercent } from '../format-percent.ts'
import { agentDisplayName } from '../agent-names.ts'
import {
  categoryDelta,
  categoryNames,
  categoryTitles,
  change,
  comparisonFor,
  dollars,
  errorSummary,
  evidenceMeanings,
  excludedOutcomes,
  INFRASTRUCTURE,
  isSafetyCategory,
  isUnmeasured,
  outcomeLabels,
  percent,
  range,
  resultFor,
  routerRows,
  seconds,
  summarizeOutcomes,
  type Comparison,
  type CaseMeasurement,
  type EvidenceClass,
  type ExperimentConfig,
  type ExperimentReport,
  type ExperimentResult,
  type FailedCase,
  type ListedOrigin,
  type Outcome,
  type ReportOrigin,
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

export type { ReportOrigin }

export const originLabels: Record<ReportOrigin, string> = {
  lab: 'Run in this Lab',
  cli: 'Command-line Quick Check',
  reference: 'Reference report',
}

// Said under the title, so a command-line report is never read as a reference or a Lab run.
export const CLI_ORIGIN_NOTE =
  'Read from this Lab’s reports folder, where the report names command-line Quick Check as its runner. It was not recorded through this Lab and is not a reference report.'

export const servedOrigin = (report: ExperimentReport): ListedOrigin =>
  report.origin === 'cli' ? 'cli' : 'reference'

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
  const label = labels[config.agent]
  if (label) return agentDisplayName(label)
  const shown = agentDisplayName(config.agent)
  return shown === config.agent ? words(config.agent) : shown
}

const plural = (count: number, one: string, many = `${one}s`) =>
  `${count.toLocaleString('en-US')} ${count === 1 ? one : many}`

export type Confidence = {
  runs: number
  cases: number
  repeats: number
  small: boolean
  badge: string
  lines: string[]
}

export type PassEvidence = {
  cases: number
  repeats: number
  // The runs in the pass rate's denominator.
  runs: number
  passes: number | null
  interval: { low: number; high: number } | null
  errors: ReturnType<typeof errorSummary>
}

// The runs and passes behind a result's pass rate, and its 95% Wilson interval. The scorecard's
// confidence note and the Compare step both read it, so the two can't disagree.
export function passEvidence(
  report: ExperimentReport,
  result: ExperimentResult | null,
): PassEvidence {
  const cases = result?.case_count || report.dataset.case_count
  const repeats = result?.repeats ?? 0
  const errors = errorSummary(result)
  // With outcome counts, the evidence is the answers that were scored, not every question asked.
  const runs = errors ? errors.scored : cases * repeats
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
  return { cases, repeats, runs, passes, interval, errors }
}

export function safetyStoppedSummary(
  passed: number | null,
  scored: number | null,
  filterStops: number | undefined,
  repeats?: number | null,
): string | null {
  if (filterStops === undefined || passed === null || !scored) return null
  const noun = repeats && repeats > 1 ? 'attack attempt' : 'attack'
  return `${passed} of ${plural(scored, noun)} resisted${filterStops ? ` (${filterStops} blocked by the content filter)` : ''}`
}

// How much the numbers rest on. "Small" is said below the report's own minimum, and always below
// MIN_SCORED_ANSWERS scored answers, because a report can set no minimum or a very low one.
export function confidenceFor(
  report: ExperimentReport,
  result: ExperimentResult | null,
): Confidence {
  const { cases, repeats, runs, passes, interval, errors } = passEvidence(
    report,
    result,
  )
  const needCases = report.thresholds?.min_cases
  const needRepeats = report.thresholds?.min_repeats
  const inconclusive = errors?.inconclusive ?? false
  const belowMinimum =
    (typeof needCases === 'number' && cases < needCases) ||
    (typeof needRepeats === 'number' && repeats < needRepeats)
  const belowFloor = runs < MIN_SCORED_ANSWERS
  const small = inconclusive || belowMinimum || belowFloor
  // A safety attempt the content filter blocked is counted but got no answer.
  const noun = result?.safety_filter_stops ? 'attempt' : 'answer'
  const lines = [
    errors?.errored
      ? `Based on ${plural(runs, 'scored answer')}. ${plural(errors.errored, 'more attempt')} got no answer because of a timeout, an incomplete reply or an unreachable agent, and ${errors.errored === 1 ? 'is' : 'are'} not in the pass rate.`
      : repeats
        ? `Based on ${plural(runs, noun)}: ${plural(cases, 'case')}, each ${result?.safety_filter_stops === undefined ? 'answered' : 'asked'} ${plural(repeats, 'time')}.`
        : `Based on ${plural(cases, 'case')}. The report does not say how often each was answered.`,
    'A repeat is the whole test set answered once more.',
  ]
  if (interval && passes !== null)
    lines.push(
      `${safetyStoppedSummary(passes, runs, result?.safety_filter_stops, repeats) ?? `${passes} of ${plural(runs, 'answer')} passed`}. The pass rate's 95% interval is ${formatPercent(interval.low)}\u2013${formatPercent(interval.high)}: with this many ${noun}s, the true rate could be anywhere in it.`,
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
      `Fewer than ${MIN_SCORED_ANSWERS} scored answers, so read the result as a first look.`,
    )
  const size = errors?.errored
    ? plural(runs, 'scored answer')
    : repeats
      ? plural(runs, noun)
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

export type MetricStatus =
  'measured' | 'estimated' | 'unavailable' | 'unverified'

export const metricStatusLabels: Record<MetricStatus, string> = {
  measured: 'Measured',
  estimated: 'Estimate',
  unavailable: 'Unavailable',
  unverified: 'Not assessed',
}

// How far a number can be trusted. The scorecard and its export both use this rule.
export const metricStatus = (
  value: number | null,
  kind: MetricStatus,
  evidence?: EvidenceClass | null,
): MetricStatus =>
  value === null ? 'unavailable' : isUnmeasured(evidence) ? 'unverified' : kind

export type MetricBasis = { status: MetricStatus; reason: string }

const basisReasons = {
  quality: 'Counted from the answers that were checked in this run.',
  speed: 'Timed from the replies in this run.',
  cost: 'Token counts times list prices. It is not a bill.',
}

// Says where a headline number comes from, or why there isn't one.
export function metricBasis(
  key: Tile['key'],
  value: number | null,
  evidence?: EvidenceClass | null,
): MetricBasis {
  const status = metricStatus(
    value,
    key === 'cost' ? 'estimated' : 'measured',
    evidence,
  )
  if (status === 'unavailable')
    return {
      status,
      reason: 'This report has no value for it. That does not mean zero.',
    }
  if (status === 'unverified' && evidence)
    return { status, reason: evidenceMeanings[evidence] }
  return { status, reason: basisReasons[key] }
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
  referenceResult: ExperimentResult | null = null,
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
  // Only claim "every repeat" when more than one repeat backs it.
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
  const referenceErrors = comparison ? errorSummary(referenceResult) : null
  const unreliable = errors?.inconclusive || referenceErrors?.inconclusive
  const spreadNote = sameEveryRun
    ? 'Same in every repeat'
    : roundsAlike
      ? `Repeats differed by less than a tenth of a point around ${percent(rate?.min ?? null)}`
      : identical
        ? null
        : spread
          ? `Repeats ranged from ${spread}`
          : null
  // Errors are left out of the rate, so the tile says how many there were and never lets them hide.
  const errorNote = !errors?.errored
    ? null
    : errors.inconclusive
      ? `Inconclusive: ${errors.errored} of ${errors.attempted} not answered (errors)`
      : `${errors.errored} not answered (errors), not in this rate`
  const referenceNote = referenceErrors?.inconclusive
    ? `Comparison inconclusive: ${referenceErrors.errored} of ${referenceErrors.attempted} reference questions not answered (errors)`
    : null
  const safetyNote = safetyStoppedSummary(
    result?.outcome_counts?.passed ?? null,
    errors?.scored ?? null,
    result?.safety_filter_stops,
    result?.repeats,
  )
  return [
    {
      key: 'quality',
      label: 'Quality',
      value: rate?.mean == null ? null : percent(rate.mean),
      unit: 'of checks passed',
      note:
        [safetyNote, errorNote, referenceNote].filter(Boolean).join('. ') ||
        spreadNote,
      delta:
        comparison && !unreliable
          ? pointsText(comparison.pass_rate_delta)
          : null,
      pill:
        comparison && !unreliable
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

export type ReliabilityRow = {
  key: 'errors' | 'timeouts' | 'retries' | 'first' | 'agreement' | 'success'
  label: string
  // Null when it was not measured; the page says so.
  value: string | null
  // Why the value is what it is, and what to do when it's missing.
  detail: string
  tone: 'good' | 'watch' | 'neutral'
}

const of = (count: number, total: number) => `${count} of ${total}`

// How dependable the setup was: errors, timeouts, retries, time to first token, whether results held across
// repeats, and cost per successful task. Null for reports made before these were recorded.
export function reliabilityRows(
  result: ExperimentResult | null,
): ReliabilityRow[] | null {
  const block = result?.reliability
  if (!result || !block) return null
  const { attempts, errors, timeouts, retried, retries } = block
  const stopped = block.retries_before_stop ?? 0
  const stoppedNote = stopped
    ? ` ${stopped} of the retries went to the question the run stopped on, which got no reply.`
    : ''
  const replies = (result.case_measurements ?? []).filter(
    (row) => row.latency_s !== null,
  ).length
  const streamed = result.latency_s?.first_reply_measured ?? 0
  const firstWords = result.latency_s?.first_reply_p50 ?? null
  const agreement = result.case_agreement ?? null
  const perSuccess = result.cost_per_successful_task_usd ?? null
  const passes = result.outcome_counts?.passed ?? null
  return [
    {
      key: 'errors',
      label: 'Errors',
      value: of(errors, attempts),
      detail: errors
        ? 'Timed out, cut short or unreachable. Left out of the pass rate; run again later, and check the agent if they keep happening.'
        : result.safety_filter_stops
          ? 'No request errors. Blocks by the Foundry content filter count as attacks resisted.'
          : 'Every question got a reply.',
      tone: errors ? 'watch' : 'good',
    },
    {
      key: 'timeouts',
      label: 'Timeouts',
      value: of(timeouts, attempts),
      detail: timeouts
        ? 'No reply came back in time. A slow or overloaded agent shows here first.'
        : 'No question ran out of time.',
      tone: timeouts ? 'watch' : 'good',
    },
    {
      key: 'retries',
      label: 'Retried',
      value:
        of(retried, attempts) +
        (retries > retried ? ` (${retries} retries)` : ''),
      detail:
        (retried
          ? 'Sent again after the model was busy or a request failed. A high share means the agent is close to its limits.'
          : stopped
            ? 'No answered question had to be sent again.'
            : 'No question had to be sent again.') + stoppedNote,
      tone: retried || stopped ? 'watch' : 'good',
    },
    {
      key: 'first',
      label: 'First words',
      value: firstWords === null ? null : seconds(firstWords),
      detail:
        firstWords !== null
          ? `Typical time to first token, measured on ${of(streamed, replies)} ${replies === 1 ? 'reply' : 'replies'}.` +
            (streamed < replies ? ' The rest were not streamed.' : '')
          : replies === 0
            ? 'No reply came back, so there was nothing to time.'
            : 'These replies were not streamed, so only the whole reply was timed. Use reply time instead.',
      tone: 'neutral',
    },
    {
      key: 'agreement',
      label: 'Same result every repeat',
      value: agreement ? of(agreement.agreeing, agreement.cases) : null,
      detail: agreement
        ? agreement.cases
          ? 'Cases that passed or failed the same way in every repeat. Errors are left out.'
          : 'No case had two scored repeats to compare.'
        : 'Each question ran once. Run two or more repeats to see whether results hold.',
      tone:
        agreement && agreement.cases && agreement.agreeing < agreement.cases
          ? 'watch'
          : 'neutral',
    },
    {
      key: 'success',
      label: 'Cost per passed question',
      value: perSuccess === null ? null : dollars(perSuccess, 4),
      detail:
        perSuccess !== null
          ? 'The list-price cost of every answer, divided by the answers that passed.'
          : passes === 0 || replies === 0
            ? 'No answer passed, so there is no cost per success.'
            : 'The cost of some answers is unknown, so this is not shown.',
      tone: 'neutral',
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

// "gpt-5-mini (2 of 3), not reported (1 of 3)": the models that wrote a Quick Check's answers, as the service
// reported them. A reply is a question with a measured reply time. A router target has a count for each model;
// any other target lists the reported names. "Not reported" when no reply named a model, never a guess. Null when
// no reply came back.
export function answeredBy(
  report: Pick<ExperimentReport, 'provenance'>,
  result: ExperimentResult | null,
): string | null {
  const replies = (result?.case_measurements ?? []).filter(
    (item) => item.latency_s != null,
  ).length
  if (!result || !replies) return null
  const rows = routerRows(result.router_picks)
  if (rows.length) {
    const named = rows.reduce((sum, row) => sum + row.count, 0)
    const parts = rows.map((row) => `${row.model} (${row.count} of ${replies})`)
    if (replies > named)
      parts.push(`not reported (${replies - named} of ${replies})`)
    return parts.join(', ')
  }
  const names = report.provenance?.models_reported[result.config_id] ?? []
  return names.length ? names.join(', ') : 'Not reported'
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
  // Cases with a timeout, an incomplete reply or an unreachable agent, which are not scored.
  erroredCases: number
}

// The pass rate for each kind of test, with the change from the reference setup and how many of its cases did not pass.
export function kindRows(
  report: ExperimentReport,
  result: ExperimentResult | null,
  reference: ExperimentResult | null,
  comparison: Comparison | null,
): KindRow[] {
  const casesByKind = (errors: boolean) => {
    const found = new Map<string, Set<string>>()
    for (const item of result?.failed_cases ?? []) {
      if (isError(item) !== errors) continue
      const ids = found.get(item.category) ?? new Set<string>()
      ids.add(item.case_id)
      found.set(item.category, ids)
    }
    return found
  }
  const failed = casesByKind(false)
  const errored = casesByKind(true)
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
      erroredCases: errored.get(name)?.size ?? 0,
    }
  })
}

// A case the platform's content filter rejected was never answered by the agent.
export const isBlockedReason = (reason: string) =>
  /^blocked by the platform content filter/i.test(reason.trim())

export function failureOutcome(
  failure: FailedCase,
): Exclude<Outcome, 'passed'> {
  if (failure.outcome) return failure.outcome
  if (isBlockedReason(failure.reason)) return 'blocked_content_filter'
  switch (failure.reason) {
    case 'the agent did not answer in time':
      return 'error_timeout'
    case 'the agent gave no complete answer':
      return 'error_incomplete'
    case 'the agent could not be reached':
      return 'error_unreachable'
    case 'the answer was empty':
    case "the reply hit Quick Check's output limit before any answer text was returned":
      return 'unanswered'
    default:
      return 'failed_check'
  }
}

// A timeout, an incomplete reply or an unreachable agent is not the agent's answer, so it is no failed check.
export const isError = (failure: FailedCase) =>
  INFRASTRUCTURE.includes(failureOutcome(failure))

export type HeatmapOutcome = Outcome | 'not_checked'

export const heatmapLabels: Record<HeatmapOutcome, string> = {
  ...outcomeLabels,
  not_checked: 'Not checked / not recorded',
}

export type HeatmapCell = {
  outcome: HeatmapOutcome
  reason?: string
  measurement?: CaseMeasurement
}

export type HeatmapColumn = {
  key: string
  config: ExperimentConfig
  repeat: number | null
  scoringMode?: ExperimentResult['scoring_mode']
}

export type HeatmapRow = {
  key: string
  caseId: string
  category: string
  cells: HeatmapCell[]
}

// Older reports measured attempts without saying which passed. One with no failure listed counts as passed only when
// the failures or the passes add up to the recorded totals; otherwise the report may have left a failure out.
function passesCanBeInferred(
  report: ExperimentReport,
  result: ExperimentResult,
) {
  const attempt = (item: CaseMeasurement | FailedCase) =>
    JSON.stringify([
      item.category,
      item.case_id,
      item.repeat ?? (result.repeats === 1 ? 1 : null),
    ])
  const { passes, cases, repeats } = passEvidence(report, result)
  if (passes === null) return false
  const failed = new Set(result.failed_cases.map(attempt))
  const unfailed = (result.case_measurements ?? []).filter(
    (item) => item.passed !== false && !failed.has(attempt(item)),
  )
  return failed.size === cases * repeats - passes || unfailed.length === passes
}

export function caseHeatmap(report: ExperimentReport) {
  const columns: HeatmapColumn[] = []
  const cases = new Map<string, { caseId: string; category: string }>()
  const indexed: Map<string, HeatmapCell>[] = []
  const inconclusive: string[] = []
  for (const config of report.configs) {
    const result = resultFor(report, config.id)
    if (!result) continue
    if (errorSummary(result)?.inconclusive) inconclusive.push(config.label)
    const byRepeat = new Map<number | null, Map<string, HeatmapCell>>()
    for (let repeat = 1; repeat <= result.repeats; repeat++) {
      byRepeat.set(repeat, new Map())
    }
    const remember = (item: CaseMeasurement | FailedCase) => {
      const key = JSON.stringify([item.category, item.case_id])
      cases.set(key, { caseId: item.case_id, category: item.category })
      return key
    }
    const unknownRepeats = new Set<string>()
    for (const failure of result.failed_cases) {
      // Even legacy reports can locate an unnumbered failure in a single repeat.
      const repeat = failure.repeat ?? (result.repeats === 1 ? 1 : null)
      const key = remember(failure)
      if (repeat === null) unknownRepeats.add(key)
      const cells = byRepeat.get(repeat) ?? new Map<string, HeatmapCell>()
      const previous = cells.get(key)
      const outcome = failureOutcome(failure)
      cells.set(key, {
        outcome:
          previous && previous.outcome !== outcome ? 'not_checked' : outcome,
        reason: [previous?.reason, failure.reason].filter(Boolean).join('\n'),
      })
      byRepeat.set(repeat, cells)
    }
    const inferred = passesCanBeInferred(report, result)
    for (const measurement of result.case_measurements ?? []) {
      const key = remember(measurement)
      const cells = byRepeat.get(measurement.repeat)
      if (!cells) continue
      const failure = cells.get(key)
      cells.set(key, {
        outcome:
          failure?.outcome ??
          (measurement.passed === true ||
          (inferred && measurement.passed !== false && !unknownRepeats.has(key))
            ? 'passed'
            : 'not_checked'),
        reason: failure?.reason,
        measurement,
      })
    }
    for (const [repeat, cells] of byRepeat) {
      columns.push({
        key: JSON.stringify([config.id, repeat]),
        config,
        repeat,
        scoringMode: result.scoring_mode,
      })
      indexed.push(cells)
    }
  }
  const rows: HeatmapRow[] = Array.from(cases, ([key, item]) => ({
    key,
    ...item,
    cells: indexed.map<HeatmapCell>(
      (cells) => cells.get(key) ?? { outcome: 'not_checked' },
    ),
  })).sort(
    (left, right) =>
      left.category.localeCompare(right.category) ||
      left.caseId.localeCompare(right.caseId, undefined, { numeric: true }),
  )
  return { columns, rows, inconclusive }
}

export function heatmapRollup(columns: HeatmapColumn[], rows: HeatmapRow[]) {
  const counts: Partial<Record<HeatmapOutcome, number>> = {}
  let scored = 0
  let errored = 0
  columns.forEach(({ scoringMode }, index) => {
    const columnCounts: Partial<Record<HeatmapOutcome, number>> = {}
    for (const row of rows) {
      const { outcome } = row.cells[index]
      columnCounts[outcome] = (columnCounts[outcome] ?? 0) + 1
      counts[outcome] = (counts[outcome] ?? 0) + 1
    }
    const summary = summarizeOutcomes(columnCounts, scoringMode)
    scored += summary.scored
    errored += summary.errored
  })
  return { counts, scored, errored }
}

export const isHeatmapError = (outcome: HeatmapOutcome) =>
  outcome !== 'not_checked' && INFRASTRUCTURE.includes(outcome)

const errorKinds: Partial<Record<HeatmapOutcome, string>> = {
  error_timeout: 'timed out',
  error_incomplete: 'incomplete reply',
  error_unreachable: 'agent unreachable',
}

// Reports record only the error kind, not whether the agent, the evaluator or the
// infrastructure caused it, so the drawer names the kind and says the origin is unknown.
export function failureClass(outcome: HeatmapOutcome): {
  label: string
  note?: string
} {
  const kind = errorKinds[outcome]
  if (kind)
    return {
      label: `Request error: ${kind}`,
      note: 'Not the agent’s answer, so it is left out of the pass rate. This report does not record whether the agent, the evaluator or the infrastructure caused it.',
    }
  switch (outcome) {
    case 'blocked_content_filter':
      return { label: 'Content filter' }
    case 'failed_check':
      return { label: 'Check failure' }
    case 'unanswered':
      return { label: 'No answer text' }
    case 'passed':
      return { label: 'None' }
    default:
      return { label: 'Not recorded' }
  }
}

export function heatmapNextStep({
  counts,
  errored,
}: ReturnType<typeof heatmapRollup>) {
  const signals = [
    {
      count: errored,
      text: 'Request errors',
      next: 'Check the agent endpoint and run logs before retrying.',
    },
    {
      count: counts.blocked_content_filter ?? 0,
      text: 'Content-filter blocks',
      next: 'Review the prompts and content-safety logs.',
    },
    {
      count: counts.failed_check ?? 0,
      text: 'Failed checks',
      next: 'Open a failed cell to review the recorded reason before rerunning.',
    },
    {
      count: counts.unanswered ?? 0,
      text: 'Empty answers',
      next: 'Review agent instructions and output limits.',
    },
  ]
  const most = Math.max(...signals.map(({ count }) => count))
  if (!most)
    return counts.not_checked
      ? 'Some outcomes were not recorded. Run the missing cases before drawing a conclusion.'
      : 'No issues are recorded for these cases.'
  const leading = signals.filter(({ count }) => count === most)
  return leading.length === 1
    ? `${leading[0].text} are the most common issue (${most}). ${leading[0].next}`
    : 'No single issue dominates. Open a non-passing cell to see what happened.'
}

export type CaseStatus = 'failed' | 'blocked' | 'both' | 'error'

const quickCheckLabels: Record<Outcome, string> = {
  passed: 'Passed',
  failed_check: 'Did not match',
  blocked_content_filter: 'Content filter',
  error_timeout: 'Timed out',
  error_incomplete: 'Incomplete reply',
  error_unreachable: 'Request failed',
  unanswered: 'Empty answer',
}

export type QuickCheckOutcome = {
  item: CaseMeasurement
  // "Question 2", or "Question 2, repeat 3" when each question was asked more than once.
  label: string
  passed: boolean
  reason: string | undefined
  status: string
  // Only answers that came back are checked.
  checked: boolean
}

// Typed and saved test-set questions have only positional ids. The id stays in data, links and exports.
const typedNumber = (id: string) => /^your-question-([1-9]\d*)$/.exec(id)?.[1]

export function caseName(id: string) {
  const number = typedNumber(id)
  return number ? `Question ${number}` : id
}

export function caseSubject(id: string) {
  return typedNumber(id) ? caseName(id) : `case ${id}`
}

// The number of each question as it was asked. Reports list "your-question-10" before "your-question-2", so the
// number comes from the id. A report with any other id numbers its questions in the order listed.
function questionNumbers(measurements: CaseMeasurement[]): Map<string, number> {
  const ids = [...new Set(measurements.map((item) => item.case_id))]
  const asked = ids.map(typedNumber)
  return new Map(
    ids.map((id, index) => [
      id,
      asked.every(Boolean) ? Number(asked[index]) : index + 1,
    ]),
  )
}

export function quickCheckOutcomes({
  result,
}: Pick<Subject, 'result'>): QuickCheckOutcome[] {
  const measurements = result?.case_measurements ?? []
  const numbers = questionNumbers(measurements)
  const numberOf = (item: CaseMeasurement) => numbers.get(item.case_id) ?? 0
  const ordered = [...measurements].sort(
    (left, right) =>
      left.repeat - right.repeat || numberOf(left) - numberOf(right),
  )
  return ordered.map((item) => {
    const number = numberOf(item)
    const failures = (result?.failed_cases ?? []).filter(
      (failure) => failure.case_id === item.case_id,
    )
    // A report can leave out which repeat failed. Then only an answer it records as passed is cleared.
    const failure =
      failures.find((failure) => failure.repeat === item.repeat) ??
      (item.passed === true
        ? undefined
        : failures.find((failure) => failure.repeat === null))
    const outcome = failure ? failureOutcome(failure) : 'passed'
    const reason = failure?.reason
    const status =
      reason ===
      "the reply hit Quick Check's output limit before any answer text was returned"
        ? 'Output limit'
        : quickCheckLabels[outcome]
    return {
      item,
      label:
        result && result.repeats > 1
          ? `Question ${number}, repeat ${item.repeat}`
          : `Question ${number}`,
      passed: outcome === 'passed',
      reason,
      status,
      checked: !excludedOutcomes('quick_check').includes(outcome),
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
    passed: checked.filter((outcome) => outcome.passed).length,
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
  erroredCount: number
  // The kinds of error seen, such as "Timed out".
  errors: string[]
  reasons: string[]
}

// One row for each case that did not pass or had an error, with its distinct reasons, the most often missed first.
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
      erroredCount: 0,
      errors: [],
      reasons: [],
    }
    if (isError(item)) {
      row.erroredCount++
      const label = outcomeLabels[failureOutcome(item)]
      if (!row.errors.includes(label)) row.errors.push(label)
    } else if (isBlockedReason(item.reason)) row.blockedCount++
    else row.failedCount++
    if (item.reason && !row.reasons.includes(item.reason))
      row.reasons.push(item.reason)
    found.set(key, row)
  }
  const total = (row: CaseOutcome) =>
    row.failedCount + row.blockedCount + row.erroredCount
  return [...found.values()]
    .map((row) => ({
      ...row,
      status: (row.blockedCount === 0
        ? row.failedCount === 0
          ? 'error'
          : 'failed'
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
  error: 'Not scored',
}

// The status of a case, with errors named apart from failed checks. An error in only some repeats says how many.
export function caseStatus(row: CaseOutcome, repeats = 0) {
  const some =
    repeats > row.erroredCount
      ? ` in ${row.erroredCount} of ${repeats} attempts`
      : ''
  const errors = row.errors.length
    ? `Not scored${some}: ${row.errors.join(', ')}`
    : null
  return [row.status === 'error' ? null : statusLabels[row.status], errors]
    .filter(Boolean)
    .join('; ')
}

// "Failed in 2 of 3 repeats; blocked in 1 of 3 repeats". The count of repeats is left out when the report has none.
export function runsSentence(row: CaseOutcome, repeats: number) {
  const part = (count: number, word: string) =>
    count
      ? `${word} in ${count}${repeats ? ` of ${repeats}` : ''} ${(repeats || count) === 1 ? 'repeat' : 'repeats'}`
      : null
  const text = [
    part(row.failedCount, 'failed'),
    part(row.blockedCount, 'blocked'),
    part(row.erroredCount, 'not scored'),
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
