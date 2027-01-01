// The view model of the Compare step: saved runs of one test set side by side.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Every number comes from the same report-model functions as the scorecard and the heatmap,
// and every verdict comes from the server, which uses the verdict rules Results serves.
import {
  agentDisplayName,
  builtInSetName,
  suiteDisplayName,
} from '../../agent-names.ts'
import {
  comparisonFor,
  dollars,
  isUnmeasured,
  parseReport,
  resultFor,
  verdictLabels,
  type Comparison,
  type EvidenceClass,
  type ExperimentReport,
  type PriceTable,
  type ReportMode,
  type ReportOrigin,
  type Verdict,
} from '../../experiments.ts'
import {
  passEvidence,
  pillFor,
  safetyStoppedSummary,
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
  instructionsVersion: string | null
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
  scoringRule: 'standard' | 'legacy' | 'quick_check' | null
  inconclusive: boolean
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
    label: agentDisplayName(textOr(value.label, textOr(value.title, value.id))),
    agent: textOrNull(value.agent),
    model: textOrNull(value.model),
    instructionsVersion: textOrNull(value.instructions_version),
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
    scoringRule: oneOf(value.scoring_rule, [
      'standard',
      'legacy',
      'quick_check',
    ] as const),
    inconclusive: value.inconclusive === true,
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

// Add recorded setup details only when they help distinguish a shared label.
export function distinctRunNames(runs: CompareRun[]): Map<string, string> {
  const model = (run: CompareRun) =>
    run.model === 'unknown' ? null : run.model
  const instructions = (run: CompareRun) =>
    run.instructionsVersion?.replace(/^sha256:/, '').slice(0, 8) || null
  const differs = (values: (string | null)[]) =>
    new Set(values.filter(Boolean)).size > 1
  const byLabel = new Map<string, CompareRun[]>()
  for (const run of runs) {
    const twins = byLabel.get(run.label)
    if (twins) twins.push(run)
    else byLabel.set(run.label, [run])
  }
  const names = new Map<string, string>()
  for (const twins of byLabel.values()) {
    const showModel = differs(twins.map(model))
    const showInstructions = differs(twins.map(instructions))
    for (const run of twins) {
      const version = instructions(run)
      names.set(
        run.id,
        [
          run.label,
          showModel && model(run),
          showInstructions && version && `instructions ${version}`,
        ]
          .filter(Boolean)
          .join(' · '),
      )
    }
  }
  return names
}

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
  // Older Compare responses attached only the baseline's list to the whole
  // report. It cannot establish the basis of any other saved run.
  for (const pair of report.comparisons) {
    if (!pair.cost_comparison) {
      pair.cost_delta_pct = null
      pair.cost_comparison = {
        status: 'unavailable',
        price_table: null,
        baseline_per_100_usd: null,
        candidate_per_100_usd: null,
        reason: 'Cost not compared: price basis unknown.',
      }
    }
  }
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

// A person's name for a test set: the saved suite and version, or a built-in set of an agent template.
export function testSetName(datasetId: string, names: TestSetNames): string {
  const suite = /^(suite-[0-9a-f]+)-v(\d+)$/.exec(datasetId)
  if (suite) {
    const name = names.suites.get(suite[1])
    return `${name ? suiteDisplayName(name) : `Saved suite ${suite[1].slice(6, 14)}`} · version ${suite[2]}`
  }
  return builtInSetName(datasetId, names.templates) ?? shortId(datasetId)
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

// Match the server's test-set and evidence rules. Quick Checks are already marked unavailable.
export function testSetGroups(runs: CompareRun[]): TestSetGroup[] {
  const groups = new Map<string, TestSetGroup>()
  for (const run of runs) {
    if (run.unavailable || !run.fingerprint) continue
    const key = JSON.stringify([
      run.datasetId,
      run.fingerprint,
      run.mode,
      run.evidenceClass,
    ])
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
  priceBasis: string
  // Estimated cost per passed task. Null when cost or outcomes were not measured, or nothing passed.
  costPerSuccess: number | null
  // True when answers were checked but none passed, so there is no cost per passed task to give.
  noPasses: boolean
}

export function priceBasis(table: PriceTable | null | undefined) {
  return [
    [table?.file, table?.source].filter(Boolean).join(' · ') ||
      'Price source not recorded',
    table?.retrieved_on ?? 'Date not recorded',
    table?.region,
    table?.deployment_type,
    [table?.currency, table?.unit].filter(Boolean).join(' '),
  ]
    .filter(Boolean)
    .join(' · ')
}

export function costExplanation(cost: Comparison['cost_comparison']) {
  if (!cost || cost.status === 'unavailable')
    return cost?.reason ?? 'Cost not compared: price basis unknown.'
  if (cost.status === 'recorded')
    return `Same price list: ${priceBasis(cost.price_table)}.`
  return `Repriced per 100 conversations: baseline ${dollars(cost.baseline_per_100_usd)}, compared run ${dollars(cost.candidate_per_100_usd)}. Both use ${priceBasis(cost.price_table)}.`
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
      evidence.repeats,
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
      priceBasis: priceBasis(result?.price_table),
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
  ok: 'No overall regression found against the baseline. This is not proof of improvement.',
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

// What to do next about one compared run. It never names a winner: "within limits" means
// no regression was found, not that the run is better.
export function compareNextStep(row: DeltaRow, baselineLabel: string) {
  const { label, verdict } = row
  if (verdict === 'regression')
    return `Keep ${baselineLabel} for now, and review the tests that got worse before changing ${label}.`
  if (verdict === 'inconclusive')
    return `Rerun the same test set with more repeats or cases before deciding to switch from ${baselineLabel} to ${label}.`
  if (verdict === 'improvement')
    return `Check any test that got worse, and weigh speed and cost, before switching from ${baselineLabel} to ${label}.`
  return `No regression was found, which is not proof that one is better, so weigh speed and cost before switching from ${baselineLabel} to ${label}.`
}

// The regressions among the runs that aren't on screen, so choosing one run never hides another's.
export function otherRegressions(rows: DeltaRow[], shownId: string) {
  const labels = rows
    .filter((row) => row.id !== shownId && row.verdict === 'regression')
    .map((row) => row.label)
  if (!labels.length) return null
  const names =
    labels.length === 1
      ? labels[0]
      : `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}`
  return `Also in this comparison: ${names} ${labels.length === 1 ? 'shows' : 'show'} a regression. Choose ${labels.length === 1 ? 'it' : 'one'} above to see why.`
}

// Runs whose figures cover only part of their test set, or may.
export function completionNotes(runs: CompareRun[]) {
  return runs.flatMap(({ id, label, completion }) =>
    completion === 'partial'
      ? [
          {
            id,
            note: `${label} stopped before it finished, so its figures cover only the attempts that were recorded and scored.`,
          },
        ]
      : completion === 'unknown'
        ? [{ id, note: `The report doesn’t say whether ${label} finished.` }]
        : [],
  )
}
