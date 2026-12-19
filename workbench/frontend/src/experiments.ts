// Parsing and plain-language formatting for experiment reports.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Every measurement can be missing. A missing value is shown as "Not measured", never as 0.

export type Verdict = 'ok' | 'regression' | 'inconclusive'
export type ReportMode = 'recorded' | 'live' | 'imported'

export type ReportSummary = {
  id: string
  title: string
  created_at: string
  mode: ReportMode
  case_count: number
  config_count: number
  baseline_label: string
  verdicts: Record<Verdict, number>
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

export type FailedCase = {
  case_id: string
  category: string
  repeat: number | null
  reason: string
}

export type ExperimentResult = {
  config_id: string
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
  } | null
  cold_start_s: number | null
  tokens: { input_mean: number | null; output_mean: number | null } | null
  cost_per_100_conversations_usd: number | null
  failed_cases: FailedCase[]
  router_picks: Record<string, number> | null
}

export type Comparison = {
  config_id: string
  vs: string
  pass_rate_delta: number | null
  latency_p50_delta_pct: number | null
  cost_delta_pct: number | null
  // undefined means the report does not have the field; null means it was not measured.
  cold_start_delta_pct: number | null | undefined
  category_deltas: Record<string, number | null> | null
  verdict: Verdict
  reasons: string[]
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
  ok: 'OK',
  regression: 'Regression',
  inconclusive: 'Inconclusive',
}

export const verdictMeanings: Record<Verdict, string> = {
  ok: 'Nothing important got worse.',
  regression: 'Something important got worse.',
  inconclusive: 'Not enough evidence to say.',
}

export const modeMeanings: Record<ReportMode, string> = {
  recorded: 'Recorded: the numbers come from saved answers.',
  live: 'Live: the numbers come from a real run.',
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

const verdictKeys: Verdict[] = ['ok', 'regression', 'inconclusive']
const modeKeys: ReportMode[] = ['recorded', 'live', 'imported']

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

function parseResult(value: unknown): ExperimentResult {
  if (!isObject(value)) fail('A result')
  const rate = value.pass_rate
  const judge = value.judge_score
  const latency = value.latency_s
  const tokens = value.tokens
  const picks = value.router_picks
  return {
    config_id: text(value.config_id, 'A result config id'),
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
                },
              ]
            : [],
        )
      : [],
    router_picks: isObject(picks)
      ? (Object.fromEntries(
          Object.entries(picks).filter(
            (entry): entry is [string, number] =>
              typeof entry[1] === 'number' && entry[1] >= 0,
          ),
        ) as Record<string, number>)
      : null,
  }
}

function parseComparison(value: unknown): Comparison {
  if (!isObject(value)) fail('A comparison')
  return {
    config_id: text(value.config_id, 'A comparison config id'),
    vs: text(value.vs, 'A comparison baseline'),
    pass_rate_delta: measured(value.pass_rate_delta),
    latency_p50_delta_pct: measured(value.latency_p50_delta_pct),
    cost_delta_pct: measured(value.cost_delta_pct),
    cold_start_delta_pct:
      'cold_start_delta_pct' in value
        ? measured(value.cold_start_delta_pct)
        : undefined,
    category_deltas: isObject(value.category_deltas)
      ? numberMap(value.category_deltas, measured)
      : null,
    verdict: choice(value.verdict, verdictKeys, 'A verdict'),
    reasons: strings(value.reasons),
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
  return value.reports.map((item): ReportSummary => {
    if (!isObject(item)) fail('A report summary')
    const verdicts = isObject(item.verdicts) ? item.verdicts : {}
    return {
      id: text(item.id, 'A report id'),
      title: text(item.title, 'A report title'),
      created_at: text(item.created_at, 'A report date'),
      mode: choice(item.mode, modeKeys, 'A report mode'),
      case_count: count(item.case_count, 'A report case count'),
      config_count: count(item.config_count, 'A report config count'),
      baseline_label: optionalText(item.baseline_label) ?? '',
      verdicts: {
        ok: measured(verdicts.ok) ?? 0,
        regression: measured(verdicts.regression) ?? 0,
        inconclusive: measured(verdicts.inconclusive) ?? 0,
      },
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
  const results = (
    Array.isArray(value.results) ? value.results.map(parseResult) : []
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
  fraction === null ? NOT_MEASURED : `${trim(fraction * 100, 1)}%`

export const range = (low: number | null, high: number | null) =>
  low === null || high === null
    ? null
    : `${trim(low * 100, 1)}\u2013${trim(high * 100, 1)}%`

export const seconds = (value: number | null) =>
  value === null ? NOT_MEASURED : `${trim(value, 1)} s`

export const dollars = (value: number | null) =>
  value === null ? NOT_MEASURED : `$${value.toFixed(2)}`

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

// Preview mode opens on the sample report, which has made-up data. Otherwise the newest one opens.
export function defaultReportId(reports: ReportSummary[], preview: boolean) {
  const sample = preview
    ? reports.find((item) => item.id.startsWith('sample-'))
    : undefined
  return (sample ?? reports[0])?.id ?? ''
}

// How many cases failed in at least one run. It is null when the report lists no
// failures but the pass rate is not 100%, because then the detail is simply missing.
export function failedCaseCount(result: ExperimentResult | null) {
  if (!result) return null
  const listed = groupFailures(result.failed_cases).length
  return listed === 0 && result.pass_rate?.mean !== 1 ? null : listed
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

export type ChartRow = {
  id: string
  number: number
  name: string
  baseline: boolean
  tone: 'baseline' | Verdict | 'none'
  verdict: string
  result: ExperimentResult | null
}

// One row per config for the charts, in the order of the report.
export function chartRows(report: ExperimentReport): ChartRow[] {
  return report.configs.map((config, index) => {
    const baseline = config.id === report.baseline_config_id
    const comparison = comparisonFor(report, config.id)
    return {
      id: config.id,
      number: index + 1,
      name:
        baseline && !/baseline/i.test(config.label)
          ? `${config.label} (baseline)`
          : config.label,
      baseline,
      tone: baseline ? 'baseline' : (comparison?.verdict ?? 'none'),
      verdict: baseline
        ? 'Baseline'
        : comparison
          ? verdictLabels[comparison.verdict]
          : 'No verdict',
      result: resultFor(report, config.id),
    }
  })
}

// A y-axis for pass rates that starts below the lowest value, in steps of 10 points.
export function rateAxis(values: number[]): [number, number] {
  if (!values.length) return [0, 1]
  const low = Math.max(0, Math.floor((Math.min(...values) - 0.05) * 10) / 10)
  const high = Math.min(1, Math.ceil((Math.max(...values) + 0.02) * 10) / 10)
  return [low, high > low ? high : Math.min(1, low + 0.1)]
}

export function ticks(axis: [number, number], step: number): number[] {
  const found: number[] = []
  for (let value = axis[0]; value <= axis[1] + 1e-9; value += step)
    found.push(trim(value, 4))
  return found
}

// A 0-based axis for bar charts: about four round steps that cover the value.
export function barAxis(value: number): { max: number; step: number } {
  if (!(value > 0)) return { max: 1, step: 0.25 }
  const power = Math.floor(Math.log10(value))
  for (const exponent of [power - 1, power, power + 1])
    for (const factor of [1, 2, 2.5, 5]) {
      const step = factor * 10 ** exponent
      if (step * 4 >= value - 1e-12)
        return { max: trim(Math.ceil(value / step - 1e-9) * step, 6), step }
    }
  return { max: value, step: value / 4 }
}
