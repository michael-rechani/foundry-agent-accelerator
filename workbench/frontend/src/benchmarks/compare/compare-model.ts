// The view model of the Compare step: saved runs of one test set side by side.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Every number comes from the same report-model functions as the scorecard and the heatmap,
// and every verdict comes from the server, which uses the verdict rules Analyze serves.
import {
  comparisonFor,
  isUnmeasured,
  parseReport,
  resultFor,
  verdictLabels,
  type Comparison,
  type EvidenceClass,
  type ExperimentReport,
  type ReportMode,
  type ReportOrigin,
  type Verdict,
} from '../../experiments.ts'
import {
  caseHeatmap,
  isHeatmapError,
  passEvidence,
  pillFor,
  safetyStoppedSummary,
  type HeatmapRow,
  type Pill,
} from '../../evaluate-report/report-model.ts'
import { parseQualityDeltas, type QualityDelta } from '../../quality-scores.ts'

export const MIN_RUNS = 2
export const MAX_RUNS = 4

export type CompareRun = {
  id: string
  title: string
  label: string
  agent: string | null
  model: string | null
  createdAt: string
  origin: ReportOrigin | null
  mode: ReportMode | null
  evidenceClass: EvidenceClass | null
  datasetId: string
  fingerprint: string | null
  caseCount: number
  repeats: number | null
  completion: 'complete' | 'partial' | 'unknown'
  passRate: number | null
  // Why the run can't be compared with any other, or null when it can.
  unavailable: string | null
}

export type PairedEvidence = {
  evidence: 'paired' | 'descriptive'
  caseCount: number
  interval: [number, number] | null
  adjustedFor: number
  safetyRegressions: string[]
  trackingVerdict: Verdict | null
}

export type CompareResponse =
  | {
      status: 'matched'
      baseline: string
      runs: CompareRun[]
      report: ExperimentReport
      paired: Record<string, PairedEvidence>
      // Advisory Foundry evaluator deltas per compared run id. Empty when no run has quality scores.
      quality: Record<string, QualityDelta[]>
    }
  | {
      status: 'mismatch'
      baseline: string
      runs: CompareRun[]
      reasons: string[]
    }

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const textOr = (value: unknown, fallback: string) =>
  typeof value === 'string' && value.trim() ? value : fallback
const textOrNull = (value: unknown) =>
  typeof value === 'string' && value.trim() ? value : null
const numberOrNull = (value: unknown) =>
  typeof value === 'number' && Number.isFinite(value) ? value : null
const origins: ReportOrigin[] = ['lab', 'cli', 'reference']
const modes: ReportMode[] = ['recorded', 'live', 'imported']
const evidenceClasses: EvidenceClass[] = [
  'live_measured',
  'recorded_from_live',
  'transcribed',
  'illustrative',
]
const oneOf = <T extends string>(value: unknown, options: readonly T[]) =>
  options.find((option) => option === value) ?? null

function parseRun(value: unknown): CompareRun | null {
  if (!isObject(value) || typeof value.id !== 'string' || !value.id) return null
  return {
    id: value.id,
    title: textOr(value.title, value.id),
    label: textOr(value.label, textOr(value.title, value.id)),
    agent: textOrNull(value.agent),
    model: textOrNull(value.model),
    createdAt: textOr(value.created_at, ''),
    origin: oneOf(value.origin, origins),
    mode: oneOf(value.mode, modes),
    evidenceClass: oneOf(value.evidence_class, evidenceClasses),
    datasetId: textOr(value.dataset_id, 'Unknown test set'),
    fingerprint: textOrNull(value.fingerprint),
    caseCount: numberOrNull(value.case_count) ?? 0,
    repeats: numberOrNull(value.repeats),
    completion:
      oneOf(value.completion, ['complete', 'partial', 'unknown'] as const) ??
      'unknown',
    passRate: numberOrNull(value.pass_rate),
    unavailable:
      value.unavailable === null || value.unavailable === undefined
        ? null
        : textOr(value.unavailable, 'This run cannot be compared.'),
  }
}

const parseRuns = (value: unknown) =>
  Array.isArray(value)
    ? value.flatMap((item) => {
        const run = parseRun(item)
        return run ? [run] : []
      })
    : []

export function parseCompareRuns(value: unknown): CompareRun[] {
  if (!isObject(value) || !Array.isArray(value.runs))
    throw new Error('The list of saved runs could not be read.')
  return parseRuns(value.runs)
}

function parsePaired(value: unknown): PairedEvidence | null {
  if (!isObject(value)) return null
  const interval = Array.isArray(value.pass_rate_delta_ci95)
    ? value.pass_rate_delta_ci95.map(numberOrNull)
    : null
  return {
    evidence: value.evidence === 'paired' ? 'paired' : 'descriptive',
    caseCount: numberOrNull(value.case_count) ?? 0,
    interval:
      interval?.length === 2 && interval[0] !== null && interval[1] !== null
        ? [interval[0], interval[1]]
        : null,
    adjustedFor: numberOrNull(value.adjusted_for) ?? 1,
    trackingVerdict: oneOf(value.tracking_verdict, [
      'ok',
      'improvement',
      'regression',
      'inconclusive',
    ] as const),
    safetyRegressions: Array.isArray(value.safety_regressions)
      ? value.safety_regressions.filter(
          (item): item is string => typeof item === 'string',
        )
      : [],
  }
}

export function parseCompareResponse(value: unknown): CompareResponse {
  if (!isObject(value)) throw new Error('The comparison could not be read.')
  const runs = parseRuns(value.runs)
  const baseline = textOr(value.baseline, runs[0]?.id ?? '')
  if (value.status === 'mismatch')
    return {
      status: 'mismatch',
      baseline,
      runs,
      reasons: Array.isArray(value.reasons)
        ? value.reasons.filter(
            (item): item is string => typeof item === 'string',
          )
        : [],
    }
  if (value.status !== 'matched')
    throw new Error('The comparison could not be read.')
  const report = parseReport(value.report)
  const paired: Record<string, PairedEvidence> = {}
  if (isObject(value.paired))
    for (const [id, entry] of Object.entries(value.paired)) {
      const parsed = parsePaired(entry)
      if (parsed) paired[id] = parsed
    }
  const quality = parseQualityDeltas(value.quality)
  return { status: 'matched', baseline, runs, report, paired, quality }
}

export type TestSetGroup = {
  key: string
  datasetId: string
  fingerprint: string
  runs: CompareRun[]
}

// Names for test set ids: saved suite id to its name, and agent template id to its label.
export type TestSetNames = {
  suites: Map<string, string>
  templates: Map<string, string>
}

export const noTestSetNames = (): TestSetNames => ({
  suites: new Map(),
  templates: new Map(),
})

// Reads names leniently from the suites list and the template catalog: a missing or odd answer just leaves ids unnamed.
export function testSetNamesFrom(
  suites: unknown,
  catalog: unknown,
): TestSetNames {
  const names = noTestSetNames()
  const pairs = (
    list: unknown,
    label: 'name' | 'label',
    into: Map<string, string>,
  ) => {
    if (!Array.isArray(list)) return
    for (const item of list)
      if (isObject(item) && typeof item.id === 'string') {
        const text = textOrNull(item[label])
        if (text) into.set(item.id, text.trim())
      }
  }
  if (isObject(suites)) pairs(suites.suites, 'name', names.suites)
  if (isObject(catalog)) pairs(catalog.templates, 'label', names.templates)
  return names
}

const shortId = (id: string, keep = 24) =>
  id.length > keep ? `${id.slice(0, keep)}…` : id
const humanize = (id: string) =>
  id ? id.charAt(0).toUpperCase() + id.slice(1).replace(/-/g, ' ') : id

// A person's name for a test set: the saved suite and version, or the Standard checks of an agent template.
export function testSetName(datasetId: string, names: TestSetNames): string {
  const suite = /^(suite-[0-9a-f]+)-v(\d+)$/.exec(datasetId)
  if (suite) {
    const name = names.suites.get(suite[1])
    return `${name ?? `Saved suite ${suite[1].slice(6, 14)}`} · version ${suite[2]}`
  }
  const standard = /^lab-standard-(.+)$/.exec(datasetId)
  if (standard)
    return `Standard checks · ${names.templates.get(standard[1]) ?? humanize(standard[1])}`
  return shortId(datasetId)
}

export const baselineKey = (run: CompareRun) =>
  JSON.stringify([run.agent, run.datasetId, run.fingerprint])

export function latestTrackedRun(baseline: CompareRun, runs: CompareRun[]) {
  const later = runs.filter(
    (run) =>
      run.id !== baseline.id &&
      run.completion === 'complete' &&
      run.agent === baseline.agent &&
      run.datasetId === baseline.datasetId &&
      Date.parse(run.createdAt) > Date.parse(baseline.createdAt),
  )
  // The API lists newest first. If the test set changed, let Compare explain why it can't be judged.
  return (
    later.find((run) => baselineKey(run) === baselineKey(baseline)) ?? later[0]
  )
}

// Comparable runs grouped by what they asked: the dataset id and fingerprint together. The newest group first.
export function testSetGroups(runs: CompareRun[]): TestSetGroup[] {
  const groups = new Map<string, TestSetGroup>()
  for (const run of runs) {
    if (run.unavailable || !run.fingerprint) continue
    const key = JSON.stringify([run.datasetId, run.fingerprint])
    const group = groups.get(key) ?? {
      key,
      datasetId: run.datasetId,
      fingerprint: run.fingerprint,
      runs: [],
    }
    group.runs.push(run)
    groups.set(key, group)
  }
  const latest = (group: TestSetGroup) =>
    group.runs.reduce(
      (most, run) => (run.createdAt > most ? run.createdAt : most),
      '',
    )
  return [...groups.values()]
    .map((group) => ({
      ...group,
      runs: [...group.runs].sort((a, b) =>
        b.createdAt.localeCompare(a.createdAt),
      ),
    }))
    .sort((a, b) => latest(b).localeCompare(latest(a)))
}

export type SetupMetrics = {
  id: string
  label: string
  model: string
  baseline: boolean
  passRate: number | null
  interval: { low: number; high: number } | null
  passes: number | null
  safetySummary?: string
  scored: number
  errored: number
  inconclusive: boolean
  p50: number | null
  p95: number | null
  costPer100: number | null
  // Estimated cost per passed task. Null when cost or outcomes were not measured, or nothing passed.
  costPerSuccess: number | null
  // True when answers were checked but none passed, so there is no cost per passed task to give.
  noPasses: boolean
}

// The report's recorded cost per passed task (benchmark_core.results.build_result), null kept as null.
// Only reports from before that field existed get it rebuilt: the cost of the answered conversations
// divided by the ones that passed, where cost per 100 conversations is the mean cost of an answered one.
export function costPerSuccess(
  costPer100: number | null,
  counts: Partial<Record<string, number>> | undefined,
  recorded?: number | null,
) {
  const passed = counts?.passed ?? 0
  const answered = passed + (counts?.failed_check ?? 0)
  const noPasses = !!counts && !passed && answered > 0
  if (recorded !== undefined) return { value: recorded, noPasses }
  if (costPer100 === null || !counts) return { value: null, noPasses: false }
  if (!passed) return { value: null, noPasses }
  return { value: ((costPer100 / 100) * answered) / passed, noPasses: false }
}

export function setupMetrics(report: ExperimentReport): SetupMetrics[] {
  return report.configs.map((config) => {
    const result = resultFor(report, config.id)
    const evidence = passEvidence(report, result)
    const safetySummary = safetyStoppedSummary(
      evidence.passes,
      evidence.runs,
      result?.safety_filter_stops,
    )
    const cost = result?.cost_per_100_conversations_usd ?? null
    const perSuccess = costPerSuccess(
      cost,
      result?.outcome_counts,
      result && 'cost_per_successful_task_usd' in result
        ? (result.cost_per_successful_task_usd ?? null)
        : undefined,
    )
    return {
      id: config.id,
      label: config.label,
      model: config.model,
      baseline: config.id === report.baseline_config_id,
      passRate: result?.pass_rate?.mean ?? null,
      interval: evidence.interval,
      passes: evidence.passes,
      ...(safetySummary ? { safetySummary } : {}),
      scored: evidence.runs,
      errored: evidence.errors?.errored ?? 0,
      inconclusive: evidence.errors?.inconclusive ?? false,
      p50: result?.latency_s?.p50 ?? null,
      p95: result?.latency_s?.p95 ?? null,
      costPer100: cost,
      costPerSuccess: perSuccess.value,
      noPasses: perSuccess.noPasses,
    }
  })
}

export type DeltaRow = {
  id: string
  label: string
  comparison: Comparison | null
  verdict: Verdict
  verdictLabel: string
  passRate: Pill | null
  latency: Pill | null
  cost: Pill | null
  paired: PairedEvidence | null
}

// Each compared run against the baseline, as the server's verdict rules judged it. A run without a
// comparison, or with numbers that were not measured, is inconclusive: never a winner.
export function deltaRows(
  report: ExperimentReport,
  paired: Record<string, PairedEvidence>,
): DeltaRow[] {
  const unmeasured = isUnmeasured(report.evidence_class)
  return report.configs
    .filter((config) => config.id !== report.baseline_config_id)
    .map((config) => {
      const comparison = comparisonFor(report, config.id)
      const verdict: Verdict =
        comparison && !unmeasured ? comparison.verdict : 'inconclusive'
      return {
        id: config.id,
        label: config.label,
        comparison,
        verdict,
        verdictLabel: verdictLabels[verdict],
        passRate: pillFor(comparison?.pass_rate_delta, 'points', 'higher'),
        latency: pillFor(comparison?.latency_p50_delta_pct, 'percent', 'lower'),
        cost: pillFor(comparison?.cost_delta_pct, 'percent', 'lower'),
        paired: paired[config.id] ?? null,
      }
    })
}

export const verdictMeaning: Record<Verdict, string> = {
  ok: 'No regression found against the baseline. This is not proof that it is better.',
  improvement: 'Better than the baseline under the verdict rules.',
  regression: 'Worse than the baseline under the verdict rules.',
  inconclusive: 'The evidence can’t tell this run apart from the baseline.',
}

function points(value: number) {
  return `${value > 0 ? '+' : value < 0 ? '−' : ''}${Math.abs(value * 100).toFixed(1)}`
}

export function pairedSentence(paired: PairedEvidence | null) {
  if (paired?.evidence !== 'paired')
    return 'Descriptive only: the runs’ case rows can’t be paired, so the change is not tested.'
  const { caseCount, interval, adjustedFor } = paired
  const range = interval
    ? `: 95% interval ${points(interval[0])} to ${points(interval[1])} points${
        adjustedFor > 1 ? `, adjusted for ${adjustedFor} comparisons` : ''
      }`
    : ''
  return `Paired over ${caseCount} cases${range}.`
}

// What the comparison means and what to do next. It never names a winner: "within limits" means
// no regression was found, not that the run is better.
export function compareNextStep(rows: DeltaRow[], baselineLabel: string) {
  const names = (list: DeltaRow[]) => list.map((row) => row.label).join(', ')
  const regressions = rows.filter((row) => row.verdict === 'regression')
  const inconclusive = rows.filter((row) => row.verdict === 'inconclusive')
  if (regressions.length)
    return `${names(regressions)} ${regressions.length === 1 ? 'shows' : 'show'} a regression against ${baselineLabel}. Keep the baseline, and review the cases that flipped before changing anything.`
  if (inconclusive.length === rows.length)
    return `No verdict yet: the evidence can’t tell ${rows.length === 1 ? 'this run' : 'these runs'} apart from ${baselineLabel}. Rerun the same test set with more repeats or cases before deciding to switch.`
  if (inconclusive.length)
    return `${names(inconclusive)} ${inconclusive.length === 1 ? 'is' : 'are'} inconclusive. The others stay within the limits against ${baselineLabel}: no regression was found, which is not proof that one is better.`
  return `Every run stays within the limits against ${baselineLabel}. No regression was found, which is not proof that one is better, so weigh speed and cost before switching.`
}

export type CaseState = 'passed' | 'failed' | 'mixed' | 'unknown'

export type CaseFlip = {
  row: HeatmapRow
  kind: 'regressed' | 'fixed'
  // The heatmap columns to open in the case drawer for each side.
  baselineColumn: number
  candidateColumn: number
}

function caseState(row: HeatmapRow, columns: number[]): CaseState {
  const scored = columns
    .map((index) => row.cells[index].outcome)
    .filter((outcome) => outcome !== 'not_checked' && !isHeatmapError(outcome))
  if (!scored.length) return 'unknown'
  const passed = scored.filter((outcome) => outcome === 'passed').length
  return passed === scored.length ? 'passed' : passed ? 'mixed' : 'failed'
}

// The cases that passed every scored run on one side and none on the other. Cases with only errors or
// unrecorded outcomes on either side can't flip; they are counted apart so nothing is hidden.
export function caseFlips(
  report: ExperimentReport,
  baselineId: string,
  candidateId: string,
) {
  const { columns, rows } = caseHeatmap(report)
  const indexes = (id: string) =>
    columns.flatMap((column, index) => (column.config.id === id ? [index] : []))
  const before = indexes(baselineId)
  const after = indexes(candidateId)
  const flips: CaseFlip[] = []
  let unclear = 0
  let mixed = 0
  for (const row of rows) {
    const from = caseState(row, before)
    const to = caseState(row, after)
    if (from === 'unknown' || to === 'unknown') {
      unclear++
      continue
    }
    if (from === 'mixed' || to === 'mixed') {
      if (from !== to) mixed++
      continue
    }
    if (from === to) continue
    const kind = from === 'passed' ? 'regressed' : 'fixed'
    // Show a scored attempt on each side; never an error or unchecked attempt as the evidence.
    const pick = (list: number[], passed: boolean) =>
      list.find((index) => {
        const outcome = row.cells[index].outcome
        return (
          outcome !== 'not_checked' &&
          !isHeatmapError(outcome) &&
          (outcome === 'passed') === passed
        )
      }) ?? list[0]
    flips.push({
      row,
      kind,
      baselineColumn: pick(before, kind === 'regressed'),
      candidateColumn: pick(after, kind === 'fixed'),
    })
  }
  return { columns, flips, unclear, mixed }
}
