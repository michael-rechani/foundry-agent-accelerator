// What the Trends page shows, worked out from the response of `GET /api/evaluate/trends`.
// Pure functions only, written with erasable TypeScript so `node --test` can import this file directly.
// Nothing here smooths, fills in or guesses: a value that was not measured stays null from the response to the chart.

export type TrendOrigin = 'lab' | 'cli' | 'reference'
export type RunCompletion = 'complete' | 'partial' | 'unknown'
export type TrendSource = 'lab' | 'telemetry'
export type TelemetryStatus = 'not_configured' | 'unavailable' | 'connected'
export type OriginFilter = TrendOrigin | 'both'
export type RangeDays = 7 | 30 | 90

export const RANGES: readonly RangeDays[] = [7, 30, 90]
export const DEFAULT_RANGE: RangeDays = 30
export const DEFAULT_READINESS_LIMIT = 0.95
// Above this many points in the range, the charts show one point per day.
export const GROUP_ABOVE = 60
// One request covers the longest range and the period before it, so every delta can be worked out without asking again.
export const FETCH_DAYS = 180
export const ALL_TEST_SETS = ''
// Automatic selection follows the active filters instead of pinning one test set.
export const LATEST_TEST_SET = '\u0000latest'
export const ALL_SETUPS = ''
// A change is only shown against at least this many comparable earlier runs.
export const MIN_COMPARABLE_RUNS = 3
export { MIN_SCORED_ANSWERS }

import { formatPercent } from '../../format-percent.ts'
import { agentDisplayName, builtInSetName } from '../../agent-names.ts'
import {
  MIN_SCORED_ANSWERS,
  overlaps,
  wilson,
  type Interval,
} from '../wilson.ts'

const DAY = 86_400_000

export type TrendPoint = {
  runId: string
  finishedAt: string
  time: number
  agent: string
  testSet: string
  origin: TrendOrigin
  cases: number // Attempted cases
  plannedCases: number | null
  completion: RunCompletion
  hasReport: boolean
  passRate: number | null
  typicalReplyMs: number | null
  slowReplyMs: number | null
  costPer100: number | null
  blocked: number
  // Questions with no answer because of an infrastructure error; null when the run doesn't say.
  errored: number | null
  // 'legacy': a Lab run scored before errors were counted apart. Never compared with a current one.
  scoring: 'current' | 'legacy'
  // How answers were scored; null when the run doesn't say. A Quick Check leaves blocked and unanswered questions
  // out of its rate, so a pass rate is only compared within one mode.
  scoringMode: 'quick_check' | 'standard' | null
  // Too many errors to read the pass rate as a result. Not plotted and never compared.
  inconclusive: boolean
  // The setup the run measured; null when not recorded. Runs are only compared within one setup.
  model: string | null
  instructionsVersion: string | null
  datasetFingerprint: string | null
  // Router mode or profile and reasoning effort, when the config sets them.
  variant: string | null
  // The answers behind the pass rate and how many passed; null when the run doesn't say.
  scored: number | null
  passed: number | null
}

export type TrendsData = {
  source: TrendSource
  telemetryStatus?: TelemetryStatus
  asOf: string
  asOfTime: number | null
  agents: string[]
  points: TrendPoint[]
  readinessLimit: number
}

export type TrendFilters = {
  agent: string
  days: RangeDays
  testSet: string
  origin: OriginFilter
  // A setupKey, or ALL_SETUPS.
  setup?: string
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const measure = (value: unknown): number | null =>
  typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? value
    : null

const count = (value: unknown): number =>
  typeof value === 'number' && Number.isFinite(value) && value > 0
    ? Math.floor(value)
    : 0

const text = (value: unknown): string | null =>
  typeof value === 'string' && value ? value : null

const wholeCount = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0
    ? value
    : null

const timeOf = (value: unknown): number | null => {
  if (typeof value !== 'string') return null
  const time = Date.parse(value)
  return Number.isNaN(time) ? null : time
}

function parsePoint(raw: unknown): TrendPoint | null {
  if (!isObject(raw)) return null
  const time = timeOf(raw.finishedAt)
  const origin = raw.origin
  if (
    time === null ||
    typeof raw.runId !== 'string' ||
    !raw.runId ||
    typeof raw.agent !== 'string' ||
    !raw.agent ||
    (origin !== 'lab' && origin !== 'cli' && origin !== 'reference')
  )
    return null
  const passRate = measure(raw.passRate)
  const planned = measure(raw.plannedCases)
  const plannedCases =
    planned !== null && Number.isInteger(planned) ? planned : null
  const cases = count(raw.cases)
  const scored = wholeCount(raw.scored)
  const passed = wholeCount(raw.passed)
  const counted = scored !== null && passed !== null && passed <= scored
  // The recorded tour still uses the original reference-report response.
  const legacyReference = origin === 'reference' && raw.completion === undefined
  const completion =
    raw.completion === 'partial' ||
    (plannedCases !== null && cases < plannedCases)
      ? 'partial'
      : (raw.completion === 'complete' || legacyReference) && cases > 0
        ? 'complete'
        : 'unknown'
  return {
    runId: raw.runId,
    finishedAt: raw.finishedAt as string,
    time,
    agent: raw.agent,
    testSet: typeof raw.testSet === 'string' ? raw.testSet : '',
    origin,
    cases,
    plannedCases: plannedCases ?? (legacyReference ? cases : null),
    completion,
    hasReport:
      raw.hasReport === true ||
      (legacyReference && raw.hasReport === undefined),
    passRate: passRate !== null && passRate <= 1 ? passRate : null,
    typicalReplyMs: measure(raw.typicalReplyMs),
    slowReplyMs: measure(raw.slowReplyMs),
    costPer100: measure(raw.costPer100),
    blocked: count(raw.blocked),
    errored:
      typeof raw.errored === 'number' &&
      Number.isInteger(raw.errored) &&
      raw.errored >= 0
        ? raw.errored
        : null,
    scoring: raw.scoring === 'legacy' ? 'legacy' : 'current',
    scoringMode:
      raw.scoringMode === 'quick_check' || raw.scoringMode === 'standard'
        ? raw.scoringMode
        : null,
    inconclusive: raw.inconclusive === true,
    model: text(raw.model),
    instructionsVersion: text(raw.instructionsVersion),
    datasetFingerprint: text(raw.datasetFingerprint),
    variant: text(raw.variant),
    scored: counted ? scored : null,
    passed: counted ? passed : null,
  }
}

// What a run measured: the model and how it was called (router profile, reasoning effort), the instructions and the
// exact questions. Unrecorded parts count as unknown, so a run that records them is never compared with one that
// doesn't.
export const setupKey = (point: TrendPoint) =>
  JSON.stringify([
    point.model,
    point.variant,
    point.instructionsVersion,
    point.datasetFingerprint,
  ])

export function setupLabel(point: TrendPoint): string {
  const instructions = point.instructionsVersion
    ? `instructions ${point.instructionsVersion.replace(/^.*sha256:/, '').slice(0, 7)}`
    : 'instructions not recorded'
  const model = point.model ?? 'model not recorded'
  return `${point.variant ? `${model} (${point.variant})` : model}, ${instructions}`
}

// Reads the response. A point that cannot be read is left out, and a number that is not a usable number becomes "not measured".
// Throws when the response is not a trends response at all.
export function parseTrends(raw: unknown): TrendsData {
  if (
    !isObject(raw) ||
    (raw.source !== 'lab' && raw.source !== 'telemetry') ||
    !Array.isArray(raw.points)
  )
    throw new Error('Trends came back in a form this page cannot read.')
  const points = raw.points
    .map(parsePoint)
    .filter((point): point is TrendPoint => point !== null)
    .map((point, index) => ({ point, index }))
    .sort((a, b) => a.point.time - b.point.time || a.index - b.index)
    .map((entry) => entry.point)
  const named = Array.isArray(raw.agents)
    ? raw.agents.filter(
        (agent): agent is string => typeof agent === 'string' && !!agent,
      )
    : []
  const limit = measure(raw.readinessLimit)
  const status = raw.telemetryStatus
  return {
    source: raw.source,
    telemetryStatus:
      status === 'not_configured' ||
      status === 'unavailable' ||
      status === 'connected'
        ? status
        : undefined,
    asOf: typeof raw.asOf === 'string' ? raw.asOf : '',
    asOfTime: timeOf(raw.asOf),
    agents: [...new Set([...named, ...points.map((point) => point.agent)])],
    points,
    readinessLimit:
      limit !== null && limit > 0 && limit <= 1
        ? limit
        : DEFAULT_READINESS_LIMIT,
  }
}

// The agent to show first: the one with the most recent run.
export function defaultAgent(data: TrendsData): string {
  const last = data.points[data.points.length - 1]
  return last ? last.agent : (data.agents[0] ?? '')
}

// "Now" for the page. The server's own clock when it gave one, so the range matches what it measured, otherwise the latest run.
export function anchorOf(data: TrendsData): number {
  if (data.asOfTime !== null) return data.asOfTime
  const last = data.points[data.points.length - 1]
  return last ? last.time : 0
}

const matches = (point: TrendPoint, filters: TrendFilters) =>
  point.agent === filters.agent &&
  (filters.origin === 'both' || point.origin === filters.origin) &&
  (filters.testSet === ALL_TEST_SETS || point.testSet === filters.testSet) &&
  (!filters.setup || setupKey(point) === filters.setup)

export type Period = 'current' | 'previous'

// The points that match the filters and fall in the range (`current`) or in the range of the same length just before it (`previous`).
export function selectPoints(
  data: TrendsData,
  filters: TrendFilters,
  period: Period = 'current',
): TrendPoint[] {
  const anchor = anchorOf(data)
  const length = filters.days * DAY
  const [from, to] =
    period === 'current'
      ? [anchor - length, anchor]
      : [anchor - 2 * length, anchor - length]
  return data.points.filter(
    (point) =>
      matches(point, filters) &&
      (period === 'current'
        ? point.time > from && point.time <= to
        : point.time >= from && point.time < to),
  )
}

// The test sets of an agent, for the select. Sorted so the list does not move around.
export function testSetsOf(
  data: TrendsData,
  agent: string,
  origin: OriginFilter = 'both',
): string[] {
  const names = data.points
    .filter(
      (point) =>
        point.agent === agent &&
        point.testSet &&
        (origin === 'both' || point.origin === origin),
    )
    .map((point) => point.testSet)
  return [...new Set(names)].sort((a, b) => a.localeCompare(b))
}

// The setups (model and instructions) of an agent's runs, for the select, sorted by label.
export function setupsOf(
  data: TrendsData,
  agent: string,
  origin: OriginFilter = 'both',
): { key: string; label: string }[] {
  const found = new Map<string, string>()
  for (const point of data.points)
    if (point.agent === agent && (origin === 'both' || point.origin === origin))
      found.set(setupKey(point), setupLabel(point))
  return [...found]
    .map(([key, label]) => ({ key, label }))
    .sort(
      (a, b) => a.label.localeCompare(b.label) || a.key.localeCompare(b.key),
    )
}

// Prefer the newest set with enough like-for-like runs in the window. A one-off
// set shouldn't hide the rest of the history.
function latestTestSet(data: TrendsData, filters: TrendFilters): string {
  const cohorts = new Map<string, { count: number; last: TrendPoint }>()
  let latest: TrendPoint | null = null
  for (const point of selectPoints(data, {
    ...filters,
    testSet: ALL_TEST_SETS,
  })) {
    if (
      !point.testSet ||
      !isReadable(point) ||
      (point.passRate === null &&
        point.typicalReplyMs === null &&
        point.costPer100 === null)
    )
      continue
    const key = JSON.stringify([
      point.testSet,
      setupKey(point),
      point.scoring,
      point.scoringMode,
    ])
    const previous = cohorts.get(key)
    const last =
      previous && previous.last.time > point.time ? previous.last : point
    const count = (previous?.count ?? 0) + 1
    cohorts.set(key, { count, last })
    if (count >= MIN_COMPARABLE_RUNS && (!latest || last.time >= latest.time))
      latest = last
  }
  return latest?.testSet ?? ALL_TEST_SETS
}

// Keeps the filters inside what the data offers, for example when the agent in the filters is no longer in the response.
export function settle(data: TrendsData, filters: TrendFilters): TrendFilters {
  const agent = data.agents.includes(filters.agent)
    ? filters.agent
    : defaultAgent(data)
  const setup =
    filters.setup &&
    setupsOf(data, agent, filters.origin).some(
      (option) => option.key === filters.setup,
    )
      ? filters.setup
      : ALL_SETUPS
  const testSet =
    filters.testSet === LATEST_TEST_SET
      ? latestTestSet(data, { ...filters, agent, setup })
      : testSetsOf(data, agent, filters.origin).includes(filters.testSet)
        ? filters.testSet
        : ALL_TEST_SETS
  return { ...filters, agent, testSet, setup }
}

export type TrendRow = {
  key: string
  // The run a click opens. For a day, its latest run.
  runId: string
  hasReport: boolean
  origin: TrendOrigin
  agent: string
  testSet: string
  time: number
  when: string
  title: string
  detail: string
  cases: number
  blocked: number
  runs: number
  passRate: number | null
  typicalReplyMs: number | null
  slowReplyMs: number | null
  costPer100: number | null
}

const mean = (values: number[]) =>
  values.length
    ? values.reduce((sum, value) => sum + value, 0) / values.length
    : null

const present = (values: (number | null)[]) =>
  values.filter((value): value is number => value !== null)

// A reference run id is `<experiment id>:<setup id>`; the report to open is the part before the first colon.
export const reportIdOf = (runId: string) => runId.split(':', 1)[0]

// A long run id is shortened in the middle so a tooltip stays narrow, keeping the setup after the colon of a reference id and the last characters of a Lab id. The whole id is still in the label for assistive technology.
export const shortRun = (runId: string) => {
  if (runId.length <= 16) return runId
  const colon = runId.indexOf(':')
  return colon > 0
    ? `${runId.slice(0, 6)}\u2026${runId.slice(colon)}`
    : `${runId.slice(0, 8)}\u2026${runId.slice(-6)}`
}

const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`

export const testSetLabel = (id: string) =>
  /^custom-\d{14}-[a-f0-9]{6}$/.test(id)
    ? `Custom run ${id.slice(7)}`
    : (builtInSetName(id) ?? id)

export const completionLabel = (point: TrendPoint) => {
  if (point.completion === 'complete') return ''
  const attempted =
    point.plannedCases === null
      ? `${plural(point.cases, 'case')} attempted`
      : `${point.cases} of ${plural(point.plannedCases, 'case')} attempted`
  return point.completion === 'partial'
    ? `Partial run: ${attempted}`
    : point.origin === 'cli'
      ? // An older command-line report records the questions it asked, not how many were planned.
        `Command-line Quick Check, completion not recorded: ${attempted}`
      : `Completion unknown: ${attempted}`
}

const isComplete = (point: TrendPoint) => point.completion === 'complete'

export const isCharted = (point: TrendPoint) =>
  point.origin !== 'cli' || isComplete(point)

// A pass rate that can be plotted and compared: a complete run that errors didn't leave inconclusive.
const isReadable = (point: TrendPoint) =>
  isComplete(point) && !point.inconclusive

export const LEGACY_SCORING_LABEL = 'scored before errors were counted apart'

const runDetail = (point: TrendPoint) =>
  [
    testSetLabel(point.testSet),
    completionLabel(point) || plural(point.cases, 'case'),
    point.blocked ? `${point.blocked} blocked` : '',
    point.errored ? `${point.errored} not answered (errors)` : '',
    point.inconclusive ? 'inconclusive' : '',
    point.scoring === 'legacy' ? LEGACY_SCORING_LABEL : '',
  ]
    .filter(Boolean)
    .join(' \u00b7 ')

export function whenLabel(time: number, timeZone?: string) {
  return new Date(time).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone,
  })
}

const dayKey = (time: number, timeZone?: string) =>
  new Date(time).toLocaleDateString('en-CA', { timeZone })

function dayRow(points: TrendPoint[], timeZone?: string): TrendRow {
  const last = points[points.length - 1]
  const day = dayKey(last.time, timeZone)
  const complete = points.filter(isComplete)
  const partial = points.filter(
    (point) => point.completion === 'partial',
  ).length
  const unknown = points.length - complete.length - partial
  const weighted = complete.filter(
    (point) =>
      point.passRate !== null && point.cases > 0 && !point.inconclusive,
  )
  const weight = weighted.reduce((sum, point) => sum + point.cases, 0)
  const passRate = weight
    ? weighted.reduce(
        (sum, point) => sum + (point.passRate as number) * point.cases,
        0,
      ) / weight
    : mean(present(complete.filter(isReadable).map((point) => point.passRate)))
  const sets = [...new Set(points.map((point) => point.testSet))]
  const cases = points.reduce((sum, point) => sum + point.cases, 0)
  const blocked = points.reduce((sum, point) => sum + point.blocked, 0)
  const errored = points.reduce((sum, point) => sum + (point.errored ?? 0), 0)
  const inconclusive = points.filter((point) => point.inconclusive).length
  return {
    key: day,
    runId: last.runId,
    hasReport: last.hasReport,
    origin: last.origin,
    agent: last.agent,
    testSet: sets.length === 1 ? sets[0] : '',
    time: last.time,
    when: new Date(last.time).toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      timeZone,
    }),
    title: plural(points.length, 'run'),
    detail: [
      sets.length === 1 ? testSetLabel(sets[0]) : `${sets.length} test sets`,
      plural(cases, 'case'),
      partial ? plural(partial, 'partial run') : '',
      unknown ? `${unknown} with unknown completion` : '',
      blocked ? `${blocked} blocked` : '',
      errored ? `${errored} not answered (errors)` : '',
      inconclusive ? plural(inconclusive, 'inconclusive run') : '',
    ]
      .filter(Boolean)
      .join(' \u00b7 '),
    cases,
    blocked,
    runs: points.length,
    passRate,
    typicalReplyMs: mean(present(points.map((p) => p.typicalReplyMs))),
    slowReplyMs: mean(present(points.map((p) => p.slowReplyMs))),
    costPer100: mean(present(points.map((p) => p.costPer100))),
  }
}

// One row per run, or one per day when there are more than GROUP_ABOVE runs, so the chart stays readable.
// A day's pass rate is weighted by cases; reply times and cost are plain means of the runs that measured them.
// A command-line run whose completion isn't recorded is never charted: a stopped run would look like a finished
// one. It stays in the run counts and the list of runs excluded from comparisons.
export function toRows(
  allPoints: readonly TrendPoint[],
  timeZone?: string,
): { rows: TrendRow[]; grouped: boolean } {
  const points = allPoints.filter(isCharted)
  if (points.length > GROUP_ABOVE) {
    const days = new Map<string, TrendPoint[]>()
    for (const point of points) {
      const key = dayKey(point.time, timeZone)
      days.set(key, [...(days.get(key) ?? []), point])
    }
    return {
      rows: [...days.values()].map((day) => dayRow(day, timeZone)),
      grouped: true,
    }
  }
  return {
    grouped: false,
    rows: points.map((point, index) => ({
      key: `${index}:${point.runId}`,
      runId: point.runId,
      hasReport: point.hasReport,
      origin: point.origin,
      agent: point.agent,
      testSet: point.testSet,
      time: point.time,
      when: whenLabel(point.time, timeZone),
      title: shortRun(point.runId),
      detail: runDetail(point),
      cases: point.cases,
      blocked: point.blocked,
      runs: 1,
      passRate: isReadable(point) ? point.passRate : null,
      typicalReplyMs: point.typicalReplyMs,
      slowReplyMs: point.slowReplyMs,
      costPer100: point.costPer100,
    })),
  }
}

export type TrendSeries = {
  times: number[]
  passRate: (number | null)[]
  typicalReplyMs: (number | null)[]
  slowReplyMs: (number | null)[]
  costPer100: (number | null)[]
}

// The columns the charts draw, one value per row, null where the row did not measure it.
export function toSeries(rows: readonly TrendRow[]): TrendSeries {
  return {
    times: rows.map((row) => row.time),
    passRate: rows.map((row) => row.passRate),
    typicalReplyMs: rows.map((row) => row.typicalReplyMs),
    slowReplyMs: rows.map((row) => row.slowReplyMs),
    costPer100: rows.map((row) => row.costPer100),
  }
}

export type DeltaTone = 'good' | 'bad' | 'neutral'
export type Delta = {
  text: string
  tone: DeltaTone
  direction: 'up' | 'down' | 'flat'
}

const trim = (value: number, digits: number) => Number(value.toFixed(digits))
const signed = (value: number, shown: string) =>
  value > 0 ? `+${shown}` : value < 0 ? `\u2212${shown}` : shown

const toneOf = (change: number, better: 'higher' | 'lower'): DeltaTone =>
  change === 0
    ? 'neutral'
    : change > 0 === (better === 'higher')
      ? 'good'
      : 'bad'

const directionOf = (change: number): Delta['direction'] =>
  change > 0 ? 'up' : change < 0 ? 'down' : 'flat'

// Pass rate moves in percentage points.
export function pointsDelta(latest: number, before: number): Delta {
  const change = trim((latest - before) * 100, 1)
  return {
    text:
      change === 0 ? 'No change' : signed(change, `${Math.abs(change)} pts`),
    tone: toneOf(change, 'higher'),
    direction: directionOf(change),
  }
}

// Reply time and cost move in percent of where they were. Null when there is nothing sensible to compare with.
export function relativeDelta(latest: number, before: number): Delta | null {
  if (!(before > 0)) return null
  const change = trim(((latest - before) / before) * 100, 0)
  return {
    text: change === 0 ? 'No change' : signed(change, `${Math.abs(change)}%`),
    tone: toneOf(change, 'lower'),
    direction: directionOf(change),
  }
}

export function countDelta(latest: number, before: number): Delta {
  const change = latest - before
  return {
    text: change === 0 ? 'No change' : signed(change, String(Math.abs(change))),
    tone: 'neutral',
    direction: directionOf(change),
  }
}

export type Kpi = {
  // The latest measured value, or null when no run in the range measured it or
  // the latest run is inconclusive.
  value: number | null
  // True when the latest run had too many errors to read its pass rate.
  inconclusive?: boolean
  // The run it came from.
  when: string | null
  delta: Delta | null
  // How many comparable runs of the period before were measured, for the caption.
  before: number
  // Pass rate only: the answers behind the latest value, its 95% Wilson interval, and whether
  // there are fewer than MIN_SCORED_ANSWERS of them.
  sample?: { passed: number; scored: number } | null
  interval?: Interval | null
  small?: boolean
  // What the delta compares with, in a sentence.
  caption: string
  spark: { times: number[]; values: (number | null)[] }
}

export type Kpis = {
  passRate: Kpi
  typicalReplyMs: Kpi
  costPer100: Kpi
  runs: {
    value: number
    delta: Delta | null
    caption: string
    before: number
    // How many runs fell in each equal slice of the range, oldest first.
    buckets: number[]
  }
}

// Counts the times that fall in each of `slices` equal parts of the range `(from, to]`.
export function bucketCounts(
  times: readonly number[],
  from: number,
  to: number,
  slices: number,
): number[] {
  const counts = new Array<number>(slices).fill(0)
  const span = to - from
  if (!(span > 0) || slices < 1) return counts
  for (const time of times) {
    if (time <= from || time > to) continue
    const slot = Math.min(
      slices - 1,
      Math.floor(((time - from) / span) * slices),
    )
    counts[slot] += 1
  }
  return counts
}

const SLICES: Record<RangeDays, number> = { 7: 7, 30: 10, 90: 9 }

type Measure = 'passRate' | 'typicalReplyMs' | 'costPer100'

function kpi(
  measureName: Measure,
  current: TrendPoint[],
  previous: TrendPoint[],
  days: number,
  timeZone?: string,
): Kpi {
  const passRate = measureName === 'passRate'
  const taken = current.filter((point) => point[measureName] !== null)
  const last = taken[taken.length - 1]
  const spark = {
    times: current.map((point) => point.time),
    values: current.map((point) =>
      passRate && point.inconclusive ? null : point[measureName],
    ),
  }
  // An inconclusive latest pass rate is not shown or compared, and an older run
  // does not stand in for it.
  if (passRate && last?.inconclusive)
    return {
      value: null,
      inconclusive: true,
      when: whenLabel(last.time, timeZone),
      delta: null,
      before: 0,
      caption:
        'Latest run is inconclusive: too many questions were not answered (errors) to read its pass rate, so it is not compared.',
      spark,
    }
  const sameSet = previous.filter(
    (point) =>
      last?.testSet &&
      point.testSet === last.testSet &&
      point[measureName] !== null &&
      !(passRate && point.inconclusive),
  )
  // Only the same model, instructions and questions are compared.
  const sameSetup = last
    ? sameSet.filter((point) => setupKey(point) === setupKey(last))
    : []
  // A pass rate is only compared with one scored by the same rules: for errors, and Quick Check or standard.
  const comparable = passRate
    ? sameSetup.filter(
        (point) =>
          point.scoring === last?.scoring &&
          point.scoringMode === last?.scoringMode,
      )
    : sameSetup
  const otherSetup = sameSet.length - sameSetup.length
  const otherRule = sameSetup.length - comparable.length
  const earlier = present(comparable.map((point) => point[measureName]))
  const enough = earlier.length >= MIN_COMPARABLE_RUNS
  const before = enough ? mean(earlier) : null
  const latest = last ? (last[measureName] as number) : null
  let delta: Delta | null = null
  if (latest !== null && before !== null)
    delta = passRate
      ? pointsDelta(latest, before)
      : relativeDelta(latest, before)
  const sample =
    passRate && last && last.scored !== null && last.passed !== null
      ? { passed: last.passed, scored: last.scored }
      : null
  const interval = sample ? wilson(sample.passed, sample.scored) : null
  let noise = false
  if (passRate && delta && delta.tone !== 'neutral') {
    // A move counts as better or worse only when the intervals of the latest run and of the
    // earlier runs together don't overlap. Without counts there is no interval, so it stays neutral.
    const counted = comparable.every(
      (point) => point.scored !== null && point.passed !== null,
    )
    const pooled = counted
      ? wilson(
          comparable.reduce((sum, point) => sum + (point.passed as number), 0),
          comparable.reduce((sum, point) => sum + (point.scored as number), 0),
        )
      : null
    if (!interval || !pooled || overlaps(interval, pooled)) {
      delta = { ...delta, tone: 'neutral' }
      noise = true
    }
  }
  const small = sample !== null && sample.scored < MIN_SCORED_ANSWERS
  const compared =
    latest === null
      ? 'Not measured in this range.'
      : delta
        ? `Latest run, compared with ${plural(earlier.length, 'earlier run')} of the same test set and setup in the previous ${days} days.${noise ? ' The change is within the uncertainty of these samples.' : ''}`
        : earlier.length
          ? `Latest run. Only ${plural(earlier.length, 'comparable earlier run')} in the previous ${days} days; a change is shown from ${MIN_COMPARABLE_RUNS}.`
          : otherRule
            ? `Latest run. Earlier runs of this test set were scored differently (a Quick Check or another rule for errors), so they are not compared.`
            : otherSetup
              ? `Latest run. Earlier runs of this test set used a different model, instructions or questions, so they are not compared.`
              : `Latest run. No comparable result for this test set in the previous ${days} days.`
  const uncertainty =
    sample && interval
      ? ` ${sample.passed} of ${plural(sample.scored, 'answer')} passed; 95% interval ${formatPercent(interval.low)}\u2013${formatPercent(interval.high)}.${small ? ' Small sample: read it as a first look.' : ''}`
      : ''
  const caption = compared + uncertainty
  return {
    value: latest,
    when: last ? whenLabel(last.time, timeZone) : null,
    delta,
    before: earlier.length,
    caption,
    spark,
    ...(passRate ? { sample, interval, small } : {}),
  }
}

// Measure tiles compare completed runs only. The runs tile counts all activity.
export function computeKpis(
  data: TrendsData,
  filters: TrendFilters,
  timeZone?: string,
): Kpis {
  const current = selectPoints(data, filters, 'current')
  const previous = selectPoints(data, filters, 'previous')
  const completeCurrent = current.filter(isComplete)
  const completePrevious = previous.filter(isComplete)
  const days = filters.days
  return {
    passRate: kpi(
      'passRate',
      completeCurrent,
      completePrevious,
      days,
      timeZone,
    ),
    typicalReplyMs: kpi(
      'typicalReplyMs',
      completeCurrent,
      completePrevious,
      days,
      timeZone,
    ),
    costPer100: kpi(
      'costPer100',
      completeCurrent,
      completePrevious,
      days,
      timeZone,
    ),
    runs: {
      value: current.length,
      before: previous.length,
      buckets: bucketCounts(
        current.map((point) => point.time),
        anchorOf(data) - days * DAY,
        anchorOf(data),
        SLICES[days],
      ),
      delta: previous.length
        ? countDelta(current.length, previous.length)
        : null,
      caption: previous.length
        ? `Compared with ${plural(previous.length, 'run')} in the previous ${days} days.`
        : `No runs in the previous ${days} days.`,
    },
  }
}

export { formatPercent }

export const formatReply = (ms: number) =>
  ms >= 1000 ? `${trim(ms / 1000, 1)} s` : `${Math.round(ms)} ms`

export const formatCost = (dollars: number) =>
  `$${dollars.toFixed(dollars < 1 ? 3 : 2)}`

// The sentence under the filters, also read out when they change.
export function describeRange(
  rows: readonly TrendRow[],
  runs: number,
  grouped: boolean,
  filters: TrendFilters,
): string {
  if (!runs) return ''
  const body = `${plural(runs, 'run')} in the last ${filters.days} days for ${agentDisplayName(filters.agent)}`
  return grouped
    ? `${body}. Shown as ${plural(rows.length, 'daily point')}.`
    : `${body}.`
}
