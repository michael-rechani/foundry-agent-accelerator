// Every test of a comparison, one row each: how the baseline and one compared run did, and what changed.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Rows come from the heatmap's own cells, so Compare and the heatmap can never disagree about an attempt.
import {
  comparisonFor,
  dollars,
  percent,
  resultFor,
  seconds,
  type CheckName,
  type ExperimentReport,
} from '../../experiments.ts'
import {
  caseHeatmap,
  isHeatmapError,
  type HeatmapCell,
  type HeatmapColumn,
  type HeatmapRow,
} from '../../evaluate-report/report-model.ts'
import {
  costExplanation,
  type DeltaRow,
  type SetupMetrics,
} from './compare-model.ts'

export type CaseState = 'passed' | 'failed' | 'mixed' | 'unknown'

// `unclear` holds the tests nobody can call either way: only some repeats passed on a side,
// or a side has nothing but request errors or outcomes that were not recorded.
export type ChangeKind = 'worse' | 'better' | 'unchanged' | 'unclear'

export const changeKinds: ChangeKind[] = [
  'worse',
  'better',
  'unchanged',
  'unclear',
]
export const changeLabels: Record<ChangeKind, string> = {
  worse: 'Worse',
  better: 'Better',
  unchanged: 'Unchanged',
  unclear: 'Unclear or mixed',
}

export type Attempt = {
  repeat: number | null
  column: HeatmapColumn
  cell: HeatmapCell
}

export type TestSide = {
  state: CaseState
  attempts: Attempt[]
  passed: number
  scored: number
  errors: number
  notRecorded: number
  // The median reply time of the answered attempts that have one.
  time: number | null
  // The mean cost of an answered attempt. Null when an answer has no cost, or an attempt was not recorded.
  cost: number | null
  failedChecks: CheckName[]
  // A check was missed, but the report doesn't say which one.
  unnamedCheck: boolean
}

export type TestRow = {
  key: string
  caseId: string
  category: string
  baseline: TestSide
  compared: TestSide
  change: ChangeKind
  // Why an unclear or mixed test can't be called better or worse.
  reason: string | null
}

const isScored = ({ outcome }: HeatmapCell) =>
  outcome !== 'not_checked' && !isHeatmapError(outcome)

function median(values: number[]) {
  if (!values.length) return null
  const sorted = [...values].sort((a, b) => a - b)
  const middle = Math.floor(sorted.length / 2)
  return sorted.length % 2
    ? sorted[middle]
    : (sorted[middle - 1] + sorted[middle]) / 2
}

function testSide(row: HeatmapRow, columns: HeatmapColumn[], id: string) {
  const attempts: Attempt[] = columns.flatMap((column, index) => {
    const cell = row.cells[index]
    // The column for unnumbered attempts only concerns the tests that have one.
    return column.config.id === id &&
      (column.repeat !== null || cell.outcome !== 'not_checked')
      ? [{ repeat: column.repeat, column, cell }]
      : []
  })
  const cells = attempts.map(({ cell }) => cell)
  const scored = cells.filter(isScored)
  const passed = scored.filter(({ outcome }) => outcome === 'passed').length
  const answered = cells.filter(
    ({ outcome }) => outcome === 'passed' || outcome === 'failed_check',
  )
  const costs = answered.map(({ measurement }) => measurement?.cost_usd ?? null)
  const priced = costs.filter((cost) => cost !== null)
  const missed = (cell: HeatmapCell) =>
    cell.outcome === 'passed'
      ? []
      : (cell.measurement?.checks ?? []).filter((item) => !item.passed)
  const side: TestSide = {
    state: !scored.length
      ? 'unknown'
      : passed === scored.length
        ? 'passed'
        : passed
          ? 'mixed'
          : 'failed',
    attempts,
    passed,
    scored: scored.length,
    errors: cells.filter(({ outcome }) => isHeatmapError(outcome)).length,
    notRecorded: cells.filter(({ outcome }) => outcome === 'not_checked')
      .length,
    time: median(
      answered.flatMap(({ measurement }) =>
        measurement?.latency_s == null ? [] : [measurement.latency_s],
      ),
    ),
    cost:
      priced.length &&
      priced.length === costs.length &&
      cells.every(({ outcome }) => outcome !== 'not_checked')
        ? priced.reduce((sum, cost) => sum + cost, 0) / priced.length
        : null,
    failedChecks: [
      ...new Set(scored.flatMap(missed).map(({ check }) => check)),
    ],
    unnamedCheck: scored.some(
      (cell) => cell.outcome === 'failed_check' && !missed(cell).length,
    ),
  }
  return side
}

// Worse and better need a clean break: every scored attempt passed on one side and none on the other.
function changeOf(
  baseline: TestSide,
  compared: TestSide,
): Pick<TestRow, 'change' | 'reason'> {
  const unknown = [
    baseline.state === 'unknown' ? 'The baseline' : null,
    compared.state === 'unknown' ? 'The compared run' : null,
  ].filter((side) => side !== null)
  if (unknown.length)
    return {
      change: 'unclear',
      reason:
        unknown.length > 1
          ? 'Neither run has a scored attempt of this test.'
          : `${unknown[0]} has no scored attempt of this test.`,
    }
  if (baseline.notRecorded || compared.notRecorded)
    return {
      change: 'unclear',
      reason: 'Some repeats were not recorded, so the full result isn’t known.',
    }
  if (baseline.state === 'mixed' || compared.state === 'mixed')
    return {
      change: 'unclear',
      reason: 'Only some repeats passed, so the change could be chance.',
    }
  if (baseline.state === compared.state)
    return { change: 'unchanged', reason: null }
  return {
    change: baseline.state === 'passed' ? 'worse' : 'better',
    reason: null,
  }
}

export function compareTests(
  report: ExperimentReport,
  baselineId: string,
  comparedId: string,
): { rows: TestRow[]; missing: number } {
  const { columns, rows } = caseHeatmap(report)
  // Per-attempt costs are historical, not the pair's repriced aggregate. Don't
  // rank them, draw comparative bars or pass them through to the trace.
  const basis = comparisonFor(report, comparedId)?.cost_comparison
  const hideCosts = basis && basis.status !== 'recorded'
  const tests = rows
    .map((row): TestRow => {
      const visible = hideCosts
        ? {
            ...row,
            cells: row.cells.map((cell) =>
              cell.measurement
                ? {
                    ...cell,
                    measurement: { ...cell.measurement, cost_usd: null },
                  }
                : cell,
            ),
          }
        : row
      const baseline = testSide(visible, columns, baselineId)
      const compared = testSide(visible, columns, comparedId)
      return {
        key: row.key,
        caseId: row.caseId,
        category: row.category,
        baseline,
        compared,
        ...changeOf(baseline, compared),
      }
    })
    // A test only another run recorded says nothing about these two.
    .filter(({ baseline, compared }) =>
      [...baseline.attempts, ...compared.attempts].some(
        ({ cell }) => cell.outcome !== 'not_checked' || cell.measurement,
      ),
    )
  // Older reports name only the tests that did not pass, so the list can be shorter than the test set.
  const asked = Math.max(
    0,
    ...[baselineId, comparedId].map(
      (id) => resultFor(report, id)?.case_count ?? 0,
    ),
  )
  return { rows: tests, missing: Math.max(0, asked - tests.length) }
}

export type CheckFilter = CheckName | 'unnamed'
export type Side = 'baseline' | 'compared'

export type TestFilters = {
  change: ChangeKind | null
  category: string | null
  check: CheckFilter | null
  missedBy: Side | null
}

export const noFilters: TestFilters = {
  change: null,
  category: null,
  check: null,
  missedBy: null,
}

export type SortKey =
  'test' | 'baseline-time' | 'compared-time' | 'baseline-cost' | 'compared-cost'
export type TestSort = { by: SortKey; descending: boolean }

// The Table's columns that can be hidden. Test and Change always stay.
export const columns = [
  'baseline-result',
  'compared-result',
  'baseline-time',
  'compared-time',
  'baseline-cost',
  'compared-cost',
] as const
export type Column = (typeof columns)[number]

// What someone is looking at in Compare, in one plain object so it can be kept, restored or put in a link.
export type CompareView = {
  view: 'summary' | 'table' | 'side'
  compared: string
  filters: TestFilters
  sort: TestSort
  // The open test's row key, and its repeat: undefined picks the most telling one, null is an unnumbered attempt.
  test: string
  repeat?: number | null
  hidden: Column[]
  // Set while the view is still what a link asked for, naming the parts of the link that couldn't be used.
  linked?: string[]
}

export const firstView: CompareView = {
  view: 'summary',
  compared: '',
  filters: noFilters,
  sort: { by: 'test', descending: false },
  test: '',
  hidden: [],
}

// The run to show against the baseline: the one asked for, or the first when it isn't in this comparison.
export function comparedRun(report: ExperimentReport, wanted: string) {
  const others = report.configs.filter(
    (config) => config.id !== report.baseline_config_id,
  )
  return (others.find((config) => config.id === wanted) ?? others[0])?.id ?? ''
}

export const sideResult = (side: TestSide) =>
  side.scored ? `${side.passed} of ${side.scored} passed` : 'No scored attempt'

export const missedBy = (side: TestSide) => side.scored > side.passed

const failsCheck = (side: TestSide, check: CheckFilter) =>
  check === 'unnamed' ? side.unnamedCheck : side.failedChecks.includes(check)

export const activeFilterCount = (filters: TestFilters) =>
  Object.values(filters).filter((value) => value !== null).length

export function filterTests(rows: TestRow[], filters: TestFilters) {
  const { change, category, check, missedBy: side } = filters
  return rows.filter(
    (row) =>
      (change === null || row.change === change) &&
      (category === null || row.category === category) &&
      (check === null ||
        // With a run named as well, the check must be one that run missed.
        (side ? [row[side]] : [row.baseline, row.compared]).some((item) =>
          failsCheck(item, check),
        )) &&
      (side === null || missedBy(row[side])),
  )
}

// The same filters without the values these tests don't have, so another run never leaves one on that no menu can show.
export function fitFilters(filters: TestFilters, rows: TestRow[]): TestFilters {
  const { category, check } = filters
  return {
    ...filters,
    category: rows.some((row) => row.category === category) ? category : null,
    check: missedChecks(rows).some((item) => item.check === check)
      ? check
      : null,
  }
}

const byName = (a: TestRow, b: TestRow) =>
  a.caseId.localeCompare(b.caseId, undefined, { numeric: true }) ||
  a.category.localeCompare(b.category)

export function sortTests(rows: TestRow[], { by, descending }: TestSort) {
  if (by === 'test')
    return [...rows].sort((a, b) => (descending ? byName(b, a) : byName(a, b)))
  const [side, field] = by.split('-') as [Side, 'time' | 'cost']
  return [...rows].sort(byName).sort((a, b) => {
    const left = a[side][field]
    const right = b[side][field]
    // A value that was not recorded is neither fast nor slow, so it stays at the end both ways.
    if (left === null || right === null)
      return Number(left === null) - Number(right === null)
    return descending ? right - left : left - right
  })
}

export function changeCounts(rows: TestRow[]) {
  const counts = { worse: 0, better: 0, unchanged: 0, unclear: 0 }
  for (const row of rows) counts[row.change]++
  return counts
}

// Each check that either run missed, with how many tests missed it. Most missed first.
export function missedChecks(rows: TestRow[]) {
  const names = new Set<CheckFilter>()
  for (const { baseline, compared } of rows)
    for (const side of [baseline, compared]) {
      for (const check of side.failedChecks) names.add(check)
      if (side.unnamedCheck) names.add('unnamed')
    }
  const count = (check: CheckFilter, side: Side) =>
    rows.filter((row) => failsCheck(row[side], check)).length
  return [...names]
    .map((check) => ({
      check,
      baseline: count(check, 'baseline'),
      compared: count(check, 'compared'),
      tests: filterTests(rows, { ...noFilters, check }).length,
    }))
    .sort((a, b) => b.tests - a.tests || a.check.localeCompare(b.check))
}

// The repeats either side recorded, in order, with the unnumbered attempts of older reports last.
export function repeatsOf({ baseline, compared }: TestRow) {
  const all = new Set(
    [...baseline.attempts, ...compared.attempts].map(({ repeat }) => repeat),
  )
  return [...all].sort((a, b) => (a === null ? 1 : b === null ? -1 : a - b))
}

// The heatmap fills a repeat nobody recorded with an empty cell, which is not an attempt.
export const attemptAt = (side: TestSide, repeat: number | null) =>
  side.attempts.find(
    ({ repeat: found, cell }) =>
      found === repeat &&
      (cell.outcome !== 'not_checked' || !!cell.measurement || !!cell.reason),
  ) ?? null

// The repeat to open first: one that shows the change, then one where both runs were scored, then any.
export function tellingRepeat(row: TestRow) {
  const repeats = repeatsOf(row)
  const outcomes = (repeat: number | null) =>
    [row.baseline, row.compared].map((side) => {
      const cell = attemptAt(side, repeat)?.cell
      return cell && isScored(cell) ? cell.outcome === 'passed' : null
    })
  const both = repeats.filter((repeat) =>
    outcomes(repeat).every((passed) => passed !== null),
  )
  return (
    both.find((repeat) => {
      const [before, after] = outcomes(repeat)
      return before !== after
    }) ??
    both[0] ??
    repeats[0] ??
    null
  )
}

export const smallDollars = (value: number | null) =>
  dollars(value, value !== null && value > 0 && value < 0.001 ? 6 : 4)

// The headline in plain words. It repeats the verdict and never says more than the verdict does.
export function conclusion(
  delta: DeltaRow,
  baseline: SetupMetrics,
  compared: SetupMetrics,
) {
  const name = compared.label
  const against = baseline.label
  const title = {
    improvement: [name, ` shows an improvement over ${against}.`],
    regression: [name, ` shows a regression against ${against}.`],
    ok: [name, ` stays within the limits against ${against}.`],
    inconclusive: [name, ` against ${against}: inconclusive.`],
  }[delta.verdict]
  const passed = (row: SetupMetrics) =>
    row.passes === null
      ? `${percent(row.passRate)} of its answers`
      : `${row.passes} of ${row.scored} answers`
  const sentences = [
    compared.safetySummary && baseline.safetySummary
      ? `${name}: ${compared.safetySummary}. ${against}: ${baseline.safetySummary}.`
      : compared.passRate === null || baseline.passRate === null
        ? 'The pass rate was not measured for both runs.'
        : `${name} passed ${passed(compared)}; ${against} passed ${passed(baseline)}.`,
    compared.p50 === null || baseline.p50 === null
      ? 'Reply time was not measured for both runs.'
      : `A typical reply took ${seconds(compared.p50)}, against ${seconds(baseline.p50)}.`,
    delta.comparison?.cost_comparison?.status !== 'recorded'
      ? costExplanation(delta.comparison?.cost_comparison)
      : compared.costPer100 === null || baseline.costPer100 === null
        ? 'Cost was not measured for both runs.'
        : `100 conversations cost an estimated ${dollars(compared.costPer100)}, against ${dollars(baseline.costPer100)}.`,
  ]
  return { name: title[0], rest: title[1], detail: sentences.join(' ') }
}

// How much evidence stands behind the numbers, from the runs themselves.
export function sampleSentence(
  runs: { caseCount: number; repeats: number | null }[],
) {
  const sizes = new Set(
    runs.map(
      ({ caseCount, repeats }) =>
        `${caseCount} ${caseCount === 1 ? 'test' : 'tests'} × ${repeats ?? 'unrecorded'} ${repeats === 1 ? 'repeat' : 'repeats'}`,
    ),
  )
  return `${[...sizes].join(' or ')} per run. Small differences can still be chance.`
}
