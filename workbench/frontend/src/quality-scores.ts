// Optional quality scores from Foundry's built-in evaluators (#905), or from the user's own evaluator
// (#934): parsing and plain wording.
// They are advisory: they never change pass/fail or a verdict. Uses erasable TypeScript only so
// `node --test` can import it directly.
import { formatPercent } from './format-percent.ts'

export type QualityScale = '1-5' | '0-1' | 'pass/fail'

// What the Lab offers, from the status answer. Absent when a Lab admin has not turned quality scores on.
export type QualityOption = {
  available: boolean
  judgeDeployment: string | null
  evaluators: { key: string; label: string; scale: QualityScale }[]
  reason: string
}

// What quality scores add to one test set's cost, per answer scored.
export type QualityEstimate = {
  judgeDeployment: string
  evaluators: string[]
  perAnswerUsdAtMost: number
}

export type QualityState =
  | 'pending'
  | 'scoring'
  | 'done'
  | 'incomplete'
  | 'stopped'
  | 'failed'
  | 'skipped'

// The quality pass of one run, and what it spent, as the run answer reports it.
export type RunQuality = {
  judgeDeployment: string
  evaluators: string[]
  state: QualityState
  spentUsd: number
  unknownCostUsd: number
  reservedUsd: number
  perAnswerUsdAtMost: number
}

export type EvaluatorScore = {
  label: string
  source: string
  judgeDeployment: string
  scale: QualityScale
  status: 'measured' | 'incomplete' | 'unavailable'
  mean: number | null
  stdev: number | null
  scored: number
  sent: number
  reason: string
}

export type QualityDelta = {
  key: string
  label: string
  scale: QualityScale
  baseline: number | null
  mean: number | null
  delta: number | null
  reason: string
  // Set only for an external evaluator.
  source?: string
}

type Obj = Record<string, unknown>

const isObject = (value: unknown): value is Obj =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const text = (value: unknown) =>
  typeof value === 'string' && value.trim() ? value : ''
const finite = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) ? value : null
const nonNegative = (value: unknown) => {
  const found = finite(value)
  return found !== null && found >= 0 ? found : null
}
const wholeCount = (value: unknown) => {
  const found = nonNegative(value)
  return found === null ? 0 : Math.round(found)
}
const scaleOf = (value: unknown): QualityScale =>
  value === 'pass/fail' || value === '0-1' ? value : '1-5'
const states: QualityState[] = [
  'pending',
  'scoring',
  'done',
  'incomplete',
  'stopped',
  'failed',
  'skipped',
]

export function parseQualityOption(value: unknown): QualityOption | undefined {
  if (!isObject(value)) return undefined
  const evaluators = Array.isArray(value.evaluators) ? value.evaluators : []
  return {
    available: value.available === true,
    judgeDeployment: text(value.judgeDeployment) || null,
    evaluators: evaluators.flatMap((item) =>
      isObject(item) && text(item.key)
        ? [
            {
              key: text(item.key),
              label: text(item.label) || text(item.key),
              scale: scaleOf(item.scale),
            },
          ]
        : [],
    ),
    reason: text(value.reason),
  }
}

export function parseQualityEstimate(
  value: unknown,
): QualityEstimate | undefined {
  if (!isObject(value)) return undefined
  const perAnswer = nonNegative(value.perAnswerUsdAtMost)
  if (perAnswer === null) return undefined
  return {
    judgeDeployment: text(value.judgeDeployment),
    evaluators: Array.isArray(value.evaluators)
      ? value.evaluators.filter(
          (item): item is string => typeof item === 'string',
        )
      : [],
    perAnswerUsdAtMost: perAnswer,
  }
}

export function parseRunQuality(value: unknown): RunQuality | undefined {
  if (!isObject(value)) return undefined
  return {
    judgeDeployment: text(value.judgeDeployment),
    evaluators: Array.isArray(value.evaluators)
      ? value.evaluators.filter(
          (item): item is string => typeof item === 'string',
        )
      : [],
    state: states.find((state) => state === value.state) ?? 'pending',
    spentUsd: nonNegative(value.spentUsd) ?? 0,
    unknownCostUsd: nonNegative(value.unknownCostUsd) ?? 0,
    reservedUsd: nonNegative(value.reservedUsd) ?? 0,
    perAnswerUsdAtMost: nonNegative(value.perAnswerUsdAtMost) ?? 0,
  }
}

// A result's `evaluator_scores`, in the order the report lists them. Undefined when it has none.
export function parseEvaluatorScores(
  value: unknown,
): Record<string, EvaluatorScore> | undefined {
  if (!isObject(value)) return undefined
  const scores: Record<string, EvaluatorScore> = {}
  for (const [key, item] of Object.entries(value)) {
    if (!isObject(item)) continue
    const status =
      item.status === 'measured' || item.status === 'incomplete'
        ? item.status
        : 'unavailable'
    scores[key] = {
      label: text(item.label) || key,
      source: text(item.source),
      judgeDeployment: text(item.judge_deployment),
      scale: scaleOf(item.scale),
      status,
      mean: finite(item.mean),
      stdev: nonNegative(item.stdev),
      scored: wholeCount(item.scored),
      sent: wholeCount(item.sent),
      reason: text(item.reason),
    }
  }
  return Object.keys(scores).length ? scores : undefined
}

// The compare answer's `quality`: per compared run id, each evaluator's baseline, mean and delta.
export function parseQualityDeltas(
  value: unknown,
): Record<string, QualityDelta[]> {
  const found: Record<string, QualityDelta[]> = {}
  if (!isObject(value)) return found
  for (const [runId, entries] of Object.entries(value)) {
    if (!isObject(entries)) continue
    const rows = Object.entries(entries).flatMap(([key, item]) =>
      isObject(item)
        ? [
            {
              key,
              label: text(item.label) || key,
              scale: scaleOf(item.scale),
              baseline: finite(item.baseline),
              mean: finite(item.mean),
              delta: finite(item.delta),
              reason: text(item.reason),
              ...(text(item.source) ? { source: text(item.source) } : {}),
            },
          ]
        : [],
    )
    if (rows.length) found[runId] = rows
  }
  return found
}

export const qualityStatusWords: Record<EvaluatorScore['status'], string> = {
  measured: 'Measured',
  incomplete: 'Incomplete',
  unavailable: 'Not available',
}

// The user's own code rather than a Foundry evaluator (EXTERNAL_PREFIX in workbench/scoring_contract.py).
export const isExternal = (source: string) => source.startsWith('External ')

// A mean on its scale: "4.25 of 5", "0.82 of 1", or "80% passed" for a pass/fail evaluator. Null when there is
// no number to show, so a missing score is never shown as 0.
export function qualityValue(
  scale: QualityScale,
  mean: number | null,
): string | null {
  if (mean === null) return null
  return scale === 'pass/fail'
    ? `${formatPercent(mean)} passed`
    : `${mean.toFixed(2)} of ${scale === '0-1' ? 1 : 5}`
}

// An evaluator's score as the report shows it: measured scores only, never a number for one that
// is incomplete or not available.
export const scoreText = (score: EvaluatorScore) =>
  score.status === 'measured' ? qualityValue(score.scale, score.mean) : null

// A change in score: "+0.25" on the 1-5 and 0-1 scales, "+10 points" for the share passed.
export function qualityDeltaText(scale: QualityScale, delta: number): string {
  const sign = delta > 0 ? '+' : delta < 0 ? '−' : ''
  if (scale === 'pass/fail') {
    const shown = formatPercent(Math.abs(delta)).replace('%', '')
    return `${sign}${shown} ${shown === '1' ? 'point' : 'points'}`
  }
  return `${sign}${Math.abs(delta).toFixed(2)}`
}

// What quality scores can add to a run: the judge's worst case for each answer, for every answer.
// The most quality scores could add, or null when the test set's estimate is missing or was made
// for a different judge than the one the Lab offers now. A scored run can't start without it.
export const qualityUsdAtMost = (
  estimate: QualityEstimate | undefined,
  answers: number,
  option?: QualityOption,
) =>
  estimate &&
  (!option ||
    (option.available && option.judgeDeployment === estimate.judgeDeployment))
    ? estimate.perAnswerUsdAtMost * answers
    : null

// One evaluator spend sentence. Unknown spend is counted at its worst case against the cap.
export function qualitySpendText(
  quality: RunQuality,
  usd: (value: number) => string,
): string {
  const spent = `Evaluator spend: ${usd(quality.spentUsd)} at list prices for the judge's tokens`
  const unknown = quality.unknownCostUsd
    ? `, plus up to ${usd(quality.unknownCostUsd)} not reported, counted at its worst case`
    : ''
  return `${spent}${unknown}. It is counted in the run's cap and is separate from the agent's cost.`
}
