// The view model of the agent scorecard: plain words and numbers worked out from a parsed report.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Nothing here makes up a score. Readiness comes from the report's own verdicts, and a value that
// was not measured stays empty so the page can say so.
import {
  categoryDelta,
  categoryNames,
  categoryTitles,
  change,
  comparisonFor,
  dollars,
  isSafetyCategory,
  percent,
  range,
  resultFor,
  seconds,
  type Comparison,
  type ExperimentConfig,
  type ExperimentReport,
  type ExperimentResult,
  type FailedCase,
  type ReportSummary,
  type Verdict,
} from '../experiments.ts'

export type Readiness = 'ready' | 'attention' | 'not-ready' | 'not-assessed'

export const readinessLabels: Record<Readiness, string> = {
  ready: 'Ready to ship',
  attention: 'Needs attention',
  'not-ready': 'Not ready',
  'not-assessed': 'Not assessed',
}

const trim = (value: number, digits: number) => Number(value.toFixed(digits))

// The one rule that turns a report verdict into a readiness word.
export function readinessFor(verdict: Verdict | null | undefined): Readiness {
  if (verdict === 'ok' || verdict === 'improvement') return 'ready'
  if (verdict === 'regression') return 'not-ready'
  if (verdict === 'inconclusive') return 'attention'
  return 'not-assessed'
}

export function readinessSentence(
  readiness: Readiness,
  hasReference: boolean,
): string {
  switch (readiness) {
    case 'ready':
      return 'Stays within the limits set for this report.'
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

export const listReadinessLabels: Record<ListReadiness, string> = {
  ...readinessLabels,
  mixed: 'Mixed results',
}

// A report in the list has not been opened, so it is summed up from the count of each verdict.
export function listReadiness(
  verdicts: ReportSummary['verdicts'],
): ListReadiness {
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

// A report the Lab ran itself says so; a committed one is a reference. A list that says neither shows no origin.
export function summaryOrigin(
  item: { origin?: unknown } | undefined,
): ReportOrigin | null {
  const origin = item?.origin
  return origin === 'lab' || origin === 'reference' ? origin : null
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

export type Confidence = {
  runs: number
  cases: number
  repeats: number
  small: boolean
  badge: string
  lines: string[]
}

// How much the numbers rest on. "Small" is only said when the report sets a minimum and this falls below it.
export function confidenceFor(
  report: ExperimentReport,
  result: ExperimentResult | null,
): Confidence {
  const cases = result?.case_count || report.dataset.case_count
  const repeats = result?.repeats ?? 0
  const runs = cases * repeats
  const needCases = report.thresholds?.min_cases
  const needRepeats = report.thresholds?.min_repeats
  const small =
    (typeof needCases === 'number' && cases < needCases) ||
    (typeof needRepeats === 'number' && repeats < needRepeats)
  const lines = [
    repeats
      ? `Based on ${plural(runs, 'run')}: ${plural(cases, 'case')}, each answered ${plural(repeats, 'time')}.`
      : `Based on ${plural(cases, 'case')}. The report does not say how often each was answered.`,
    'A run is one case answered once. A repeat is the whole test set answered once more.',
  ]
  if (typeof needCases === 'number' || typeof needRepeats === 'number') {
    const minimum = [
      typeof needRepeats === 'number' && plural(needRepeats, 'repeat'),
      typeof needCases === 'number' && plural(needCases, 'case'),
    ].filter(Boolean)
    lines.push(
      small
        ? `This is below the report's minimum of ${minimum.join(' and ')}, so read the result as a first look.`
        : `This meets the report's minimum of ${minimum.join(' and ')}.`,
    )
  } else {
    lines.push('The report sets no minimum sample size.')
  }
  const size = repeats ? plural(runs, 'run') : plural(cases, 'case')
  return {
    runs,
    cases,
    repeats,
    small,
    badge: small ? `${size}, small sample` : size,
    lines,
  }
}

export type Tile = {
  key: 'quality' | 'speed' | 'cost'
  label: string
  value: string | null
  unit: string
  note: string | null
  delta: string | null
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
  return [
    {
      key: 'quality',
      label: 'Quality',
      value: rate?.mean == null ? null : percent(rate.mean),
      unit: 'of checks passed',
      note: spread ? `Runs ranged from ${spread}` : null,
      delta: comparison ? pointsText(comparison.pass_rate_delta) : null,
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
    },
    {
      key: 'cost',
      label: 'Cost',
      value: cost === null ? null : dollars(cost),
      unit: 'per 100 conversations',
      note: null,
      delta: comparison
        ? percentText(comparison.cost_delta_pct, 'higher', 'lower')
        : null,
    },
  ]
}

export type KindRow = {
  name: string
  title: string
  safety: boolean
  cases: number | null
  rate: number | null
  delta: string | null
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
    const move = comparison
      ? change(
          categoryDelta(
            comparison,
            name,
            rate,
            reference?.category_pass_rates[name] ?? null,
          ),
          'points',
          'higher',
        )
      : null
    return {
      name,
      title: categoryTitles[name] ?? name,
      safety: isSafetyCategory(name, report.thresholds?.safety_categories),
      cases: report.dataset.categories[name] ?? null,
      rate,
      delta: move && move.word !== 'no change' ? move.text : null,
      failedCases: failed.get(name)?.size ?? 0,
    }
  })
}

// A case the platform's content filter rejected was never answered by the agent.
export const isBlockedReason = (reason: string) =>
  /^blocked by the platform content filter/i.test(reason.trim())

export type CaseStatus = 'failed' | 'blocked' | 'both'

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
