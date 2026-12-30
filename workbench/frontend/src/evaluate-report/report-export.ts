// A shareable copy of the scorecard: print-ready HTML, Markdown and JSON.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Every number comes from the same report-model functions the scorecard uses, so the export
// and the page always agree. Redaction is on unless the caller turns names on: names become
// placeholders, and the report's own free-text notes and limits are left out. Question and
// answer text, and the free-text reason a case failed, are never exported.
import {
  OUTCOMES,
  categoryTitles,
  dateLabel,
  evidenceMeanings,
  evidenceWords,
  errorSummary,
  bootstrapRows,
  excludedOutcomes,
  isQuickCheck,
  isUnmeasured,
  modeMeanings,
  modeWords,
  outcomeLabels,
  percent,
  priceSummary,
  provenanceRows,
  score,
  seconds,
  whole,
  type EvidenceClass,
  type ExperimentConfig,
  type ExperimentReport,
  type Outcome,
} from '../experiments.ts'
import {
  agentName,
  caseOutcomes,
  caseStatus,
  confidenceFor,
  kindRows,
  latencyRows,
  originLabels,
  quickCheckOutcomes,
  quickCheckTally,
  readinessFor,
  readinessLabels,
  readinessSentence,
  reliabilityRows,
  safetyStoppedSummary,
  statusLabels,
  storedVerdictNote,
  subjectOf,
  tiles,
  unmeasuredVerdictNote,
  type ReportOrigin,
} from './report-model.ts'
import { builtInSetName } from '../agent-names.ts'

export const EXPORT_SCHEMA = 'foundry-agent-lab/benchmark-report-export'
export const EXPORT_SCHEMA_VERSION = 1

// The JSON keeps "Not stated"; a printed copy just leaves the row out.
export const evidenceFact = (run: {
  evidence: string
  evidence_class: unknown
}): [string, string][] =>
  run.evidence_class ? [['Evidence', run.evidence]] : []

export type ExportOptions = {
  // Off by default: agent, model, test set, tool and person names are hidden.
  includeNames?: boolean
  origin?: ReportOrigin | null
  agentLabels?: Record<string, string>
  generatedAt?: Date
  // Placeholders for setup names by setup id, for a copy that covers more than one compared run.
  setupPlaceholders?: Record<string, string>
  // Shared by such a copy, so a hidden agent keeps its number in every run.
  hideAgent?: ReturnType<typeof agentHider>
}

export type MetricStatus =
  'measured' | 'estimated' | 'unavailable' | 'unverified'

export const metricStatusLabels: Record<MetricStatus, string> = {
  measured: 'Measured',
  estimated: 'Estimate',
  unavailable: 'Unavailable',
  unverified: 'Not assessed',
}

// One row of the scorecard's Reliability panel. `value` reads "Not measured" when it wasn't.
export type ExportReliability = {
  key: string
  label: string
  value: string
  status: MetricStatus
  detail: string
}

export type ExportMetric = {
  key: string
  label: string
  value: string
  raw: number | null
  status: MetricStatus
  change: string | null
}

export type ReportExport = {
  schema: typeof EXPORT_SCHEMA
  schema_version: typeof EXPORT_SCHEMA_VERSION
  redacted: boolean
  generated_at: string
  kind: 'quick-check' | 'benchmark'
  title: string
  target: {
    agent: string
    version: string | null
    model: string
    setup: string | null
    reference: string | null
  }
  run: {
    date: string
    created_at: string
    origin: string | null
    mode: string
    evidence_class: EvidenceClass | null
    evidence: string
    evidence_meaning: string
  }
  verdict: {
    label: string
    sentence: string
    indicative: boolean
    notes: string[]
  }
  pass_rate: {
    value: string
    mean: number | null
    passed: number | null
    safety_filter_stops?: number
    denominator: number | null
    denominator_label: string
    summary: string
    note: string | null
    inconclusive: boolean
  }
  outcomes: {
    key: Outcome
    label: string
    count: number
    in_pass_rate: boolean
  }[]
  metrics: ExportMetric[]
  // Empty for a report made before reliability was recorded.
  reliability: ExportReliability[]
  kinds: {
    title: string
    cases: number | null
    pass_rate: string
    rate: number | null
    not_passed: number
    // Cases with a timeout or another error, which are not scored.
    errored: number
  }[]
  cases: { id: string; kind: string; status: string }[]
  confidence: string[]
  method: string[]
  limits: string[]
  notes: string[]
  provenance: { label: string; value: string }[]
  evidence_legend: {
    key: EvidenceClass
    label: string
    meaning: string
    applies: boolean
  }[]
  redaction: string[]
}

// Placeholders for hidden names. Kept short so a sentence still reads.
const HIDDEN = {
  agent: 'Target agent',
  model: '[model]',
  testSet: '[test set]',
  tool: '[tool]',
  person: '[person]',
  link: '[link]',
  email: '[email]',
  id: '[id]',
  resource: '[resource]',
  endpoint: '[endpoint]',
}

// Things that look like internal identifiers wherever they appear in free text.
const PATTERNS: [RegExp, string][] = [
  [/\/subscriptions\/[^\s,;)"'<>]+/gi, HIDDEN.resource],
  [/\bhttps?:\/\/[^\s)"'<>]+/gi, HIDDEN.link],
  [/\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b/g, HIDDEN.email],
  [
    /\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b/gi,
    HIDDEN.id,
  ],
  [
    /\b[\w-]+(?:\.[\w-]+)*\.(?:azure\.com|azure\.net|windows\.net|azurewebsites\.net|azurecontainerapps\.io|azurecr\.io|azure-api\.net|microsoft\.com)\b/gi,
    HIDDEN.endpoint,
  ],
]

// Words that are never treated as a name to hide, so ordinary text is left alone.
const COMMON = new Set(['unknown', 'none', 'null', 'imported', 'this-agent'])

// A name under three characters is matched with its own capitals, so "IT" is hidden but "it" is not.
// These short words, and plain numbers, are only hidden where the verdict rules put a name.
const SHORT_WORDS = new Set(
  'a an as at be by do if in is it no of on or s so to up us vs we'.split(' '),
)

// A short word as written or starting a sentence, such as "No". All capitals, such as "IT", is a name.
const isShortWord = (term: string) =>
  SHORT_WORDS.has(term.toLowerCase()) &&
  term.slice(1) === term.slice(1).toLowerCase()

const escapeRegExp = (text: string) =>
  text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

type Scrub = (text: string) => string

// A function that replaces every known name with its placeholder, longest first, then hides
// anything that looks like an address, email, GUID or Azure resource.
function scrubber(names: Map<string, string>): Scrub {
  const terms = [...names.entries()]
    .filter(
      ([term]) =>
        term.trim() &&
        !COMMON.has(term.toLowerCase()) &&
        !isShortWord(term) &&
        !/^\d{1,2}$/.test(term),
    )
    .sort((a, b) => b[0].length - a[0].length)
  return (text) => {
    let out = text
    for (const [pattern, placeholder] of PATTERNS)
      out = out.replace(pattern, placeholder)
    // Whole names only, so a short name never rewrites part of an ordinary word.
    for (const [term, placeholder] of terms)
      out = out.replace(
        new RegExp(
          `(?<![\\w-])${escapeRegExp(term)}(?![\\w-])`,
          term.length < 3 ? 'g' : 'gi',
        ),
        placeholder,
      )
    return out
  }
}

// The verdict rules start some reasons with an agent's name. These two shapes find it by position, so a
// name of any length or spelling is hidden (see compare_pair in workbench/verdict_rules.py).
const AGENT_REASONS = [
  /^(.+): (?=[+-][\d.]+ percentage points over )/s,
  /^(.+): (?=.+ pass rate fell by [\d.]+ points \(separate safety signal)/s,
]

// This one starts with a run's id instead.
const RUN_REASON = /^(.+): (?=\d+ of \d+ answers got no reply )/s

// Hides those names, and says which run or agent each line is about. One hider numbers the agents of
// every run it is used for.
export function agentHider(
  names: Record<string, string>,
  baseline: ExperimentConfig,
) {
  const numbers = new Map<string, number>()
  return (reason: string, config: ExperimentConfig) => {
    const run = RUN_REASON.exec(reason)?.[1]
    if (run) return `${names[run] ?? 'Another run'}${reason.slice(run.length)}`
    for (const shape of AGENT_REASONS) {
      const agent = shape.exec(reason)?.[1]
      if (!agent || agent === 'Overall') continue
      const rest = reason.slice(agent.length)
      if (agent === `${config.agent} vs ${baseline.agent}`)
        return `${names[config.id]} vs ${names[baseline.id]}${rest}`
      if (agent === config.agent && agent === baseline.agent)
        return `${HIDDEN.agent}${rest}`
      const number = numbers.get(agent) ?? numbers.size + 1
      numbers.set(agent, number)
      return `Agent group ${number}${rest}`
    }
    return reason
  }
}

// The same for the kinds of test the verdict rules name: one before "pass rate fell", or a list of
// them, capitalized, before "not measured".
const KIND_REASONS = [
  /^((?:Descriptive only: )?)(.+?)(?= pass rate fell from )/s,
  /^([^:]+: )(.+?)(?= pass rate fell by [\d.]+ points \(separate safety signal)/s,
]
const UNMEASURED_KINDS = /^[^:]+?(?= pass rates?: not measured )/

function kindHider(kinds: Map<string, string>): Scrub {
  const capitalized = new Map(
    [...kinds].map(([name, placeholder]) => [
      name.charAt(0).toUpperCase() + name.slice(1),
      placeholder,
    ]),
  )
  return (reason) => {
    let out = reason
    for (const shape of KIND_REASONS)
      out = out.replace(
        shape,
        (_, before: string, name: string) =>
          `${before}${kinds.get(name) ?? name}`,
      )
    return out.replace(UNMEASURED_KINDS, (list) =>
      list
        .split(/(, | and )/)
        .map((part) => kinds.get(part) ?? capitalized.get(part) ?? part)
        .join(''),
    )
  }
}

// The text after the last "@" of an agent can be any word, so only a plain version number is safe to show.
const plainVersion = (version: string | null) =>
  version && /^v?\d{1,4}(\.\d{1,4}){0,3}$/i.test(version) ? version : null

// Kinds of test the Lab names itself. Any other kind was named by whoever wrote the test set.
const LAB_CATEGORIES = new Set([
  ...Object.keys(categoryTitles),
  'Answer contains',
  'Answer present',
  'your questions',
])

// Custom kinds of test, numbered in the order the report lists them.
function customKinds(report: ExperimentReport): Map<string, string> {
  const kinds = new Map<string, string>()
  const add = (name: string) => {
    if (!LAB_CATEGORIES.has(name) && !kinds.has(name))
      kinds.set(name, `Kind ${kinds.size + 1}`)
  }
  Object.keys(report.dataset.categories).forEach(add)
  for (const result of report.results) {
    Object.keys(result.category_pass_rates).forEach(add)
    for (const item of result.failed_cases) add(item.category)
    for (const item of result.case_measurements ?? []) add(item.category)
  }
  return kinds
}

const splitVersion = (label: string) => {
  const at = label.lastIndexOf('@')
  if (at <= 0 || at === label.length - 1) return { name: label, version: null }
  return { name: label.slice(0, at), version: label.slice(at + 1) }
}

// The placeholder of each setup, by setup id.
function setupNames(
  report: ExperimentReport,
  setupId: string,
  setupPlaceholders: Record<string, string>,
): Record<string, string> {
  const single = report.configs.length === 1
  return Object.fromEntries(
    report.configs.map((config, index) => [
      config.id,
      setupPlaceholders[config.id] ??
        (single
          ? HIDDEN.agent
          : config.id === report.baseline_config_id
            ? 'Reference setup'
            : config.id === setupId
              ? 'Compared setup'
              : `Setup ${index + 1}`),
    ]),
  )
}

// Every name the report holds that could identify a customer, a person or a resource.
function sensitiveNames(
  report: ExperimentReport,
  agentLabels: Record<string, string>,
  setups: Record<string, string>,
  kinds: Map<string, string>,
): Map<string, string> {
  const names = new Map<string, string>()
  const add = (term: string | null | undefined, placeholder: string) => {
    if (term && !names.has(term)) names.set(term, placeholder)
  }
  for (const config of report.configs) {
    add(config.label, setups[config.id])
    if (!isQuickCheck(report)) add(config.id, setups[config.id])
  }
  for (const [name, placeholder] of kinds) add(name, placeholder)
  for (const config of report.configs) {
    add(splitVersion(config.label).name, HIDDEN.agent)
    add(config.agent, HIDDEN.agent)
    add(splitVersion(config.agent).name, HIDDEN.agent)
    add(agentLabels[config.agent], HIDDEN.agent)
    add(config.model, HIDDEN.model)
    for (const tool of config.tools) add(tool, HIDDEN.tool)
  }
  for (const label of Object.values(agentLabels)) add(label, HIDDEN.agent)
  add(report.dataset.id, HIDDEN.testSet)
  add(report.provenance?.runner, HIDDEN.person)
  for (const [config, models] of Object.entries(
    report.provenance?.models_reported ?? {},
  )) {
    add(config, HIDDEN.agent)
    for (const model of models) add(model, HIDDEN.model)
  }
  return names
}

const plural = (count: number, one: string, many = `${one}s`) =>
  `${count.toLocaleString('en-US')} ${count === 1 ? one : many}`

// The view model of the export. The page's own functions give every number and word.
export function buildExport(
  report: ExperimentReport,
  setupId = '',
  options: ExportOptions = {},
): ReportExport {
  const includeNames = options.includeNames ?? false
  const agentLabels = options.agentLabels ?? {}
  const subject = subjectOf(report, setupId)
  const kindNames = includeNames
    ? new Map<string, string>()
    : customKinds(report)
  const kindTitle = (name: string) =>
    kindNames.get(name) ?? categoryTitles[name] ?? name
  const { setup, reference, result, comparison } = subject
  const setups = setupNames(report, setup.id, options.setupPlaceholders ?? {})
  const scrub: Scrub = includeNames
    ? (text) => text
    : scrubber(sensitiveNames(report, agentLabels, setups, kindNames))
  const hideAgent = options.hideAgent ?? agentHider(setups, reference)
  const hideKind = kindHider(kindNames)
  const hideReason: Scrub = includeNames
    ? (line) => line
    : (line) => scrub(hideKind(hideAgent(line, setup)))
  const quickCheck = isQuickCheck(report)
  const evidence = report.evidence_class
  const unmeasured = isUnmeasured(evidence)
  const compared = setup.id !== reference.id

  // Target
  const shownName = quickCheck
    ? setup.label
    : agentName(setup, agentLabels, report.title)
  const { name: agentOnly, version } = splitVersion(
    quickCheck ? setup.label : setup.agent || shownName,
  )
  const target = {
    agent: includeNames ? (quickCheck ? agentOnly : shownName) : HIDDEN.agent,
    version: includeNames ? version : plainVersion(version),
    model: includeNames ? setup.model || 'Unknown' : 'Hidden',
    setup: compared ? (includeNames ? setup.label : 'Compared setup') : null,
    reference: compared
      ? includeNames
        ? reference.label
        : 'Reference setup'
      : null,
  }

  // Verdict: the same words as the scorecard. Quick Check is indicative only.
  const readiness = readinessFor(comparison?.verdict, evidence)
  const verdictNotes = [
    unmeasured ? null : storedVerdictNote(comparison),
    unmeasuredVerdictNote(comparison?.verdict, evidence),
    ...(!unmeasured && comparison ? comparison.reasons.map(hideReason) : []),
  ].filter((line): line is string => !!line)
  const verdict = quickCheck
    ? {
        label: 'Quick Check \u2014 indicative',
        sentence:
          'A small live check, not a release decision. Review the outcomes below. Investigate missing answers before changing the agent.',
        indicative: true,
        notes: verdictNotes,
      }
    : {
        label: readinessLabels[readiness],
        sentence: readinessSentence(readiness, compared, evidence),
        indicative: false,
        notes: verdictNotes,
      }

  // Pass rate with its denominator, from the same tiles and tallies as the page.
  const tileList = tiles(result, comparison, subject.referenceResult)
  const quality = tileList.find((tile) => tile.key === 'quality')!
  const speed = tileList.find((tile) => tile.key === 'speed')!
  const cost = tileList.find((tile) => tile.key === 'cost')!
  const errors = errorSummary(result)
  const confidence = confidenceFor(report, result)
  const counts = result?.outcome_counts ?? null
  const qcOutcomes = quickCheck ? quickCheckOutcomes(subject) : []
  const tally = quickCheckTally(qcOutcomes)
  const passed = quickCheck
    ? qcOutcomes.length
      ? tally.passed
      : (counts?.passed ?? null)
    : (counts?.passed ?? null)
  const denominator = quickCheck
    ? qcOutcomes.length
      ? tally.checked
      : (errors?.scored ?? null)
    : errors
      ? errors.scored
      : confidence.runs || null
  const denominatorLabel = quickCheck
    ? 'answers checked'
    : errors
      ? 'scored answers'
      : 'answers'
  const rateValue = quality.value ?? 'Not measured'
  const singular: Record<string, string> = {
    'answers checked': 'answer checked',
    'scored answers': 'scored answer',
    answers: 'answer',
  }
  const counted =
    denominator === null
      ? ''
      : `${denominator.toLocaleString('en-US')} ${denominator === 1 ? singular[denominatorLabel] : denominatorLabel}`
  const filterStops = result?.safety_filter_stops
  const safetySummary = safetyStoppedSummary(
    passed,
    denominator,
    filterStops,
    confidence.repeats,
  )
  const summary = safetySummary
    ? `${safetySummary}: ${rateValue}`
    : denominator === 0
      ? quickCheck
        ? 'No answers were checked, so there is no rate'
        : 'No answers were scored, so there is no rate'
      : passed !== null && denominator !== null
        ? `${passed.toLocaleString('en-US')} of ${counted} passed: ${rateValue}`
        : denominator !== null
          ? `${rateValue} of ${counted}`
          : rateValue
  const passRate = {
    value: rateValue,
    mean: result?.pass_rate?.mean ?? null,
    passed,
    ...(filterStops === undefined ? {} : { safety_filter_stops: filterStops }),
    denominator,
    denominator_label: denominatorLabel,
    summary,
    note: quickCheck ? tally.uncheckedNote || quality.note : quality.note,
    inconclusive:
      (errors?.inconclusive ||
        (compared && errorSummary(subject.referenceResult)?.inconclusive)) ??
      false,
  }

  const excluded = excludedOutcomes(result?.scoring_mode)
  const outcomes = counts
    ? OUTCOMES.map((key) => ({
        key,
        label: outcomeLabels[key],
        count: counts[key],
        in_pass_rate: !excluded.includes(key),
      }))
    : []

  // Measured, estimated and unavailable values, each labeled.
  const status = (value: number | null, kind: MetricStatus): MetricStatus =>
    value === null ? 'unavailable' : unmeasured ? 'unverified' : kind
  const latency = latencyRows(result, subject.referenceResult)
  const latencyBy = (key: string) => latency.find((row) => row.key === key)!
  const metrics: ExportMetric[] = [
    {
      key: 'pass_rate',
      label: quickCheck ? 'Checks passed' : 'Pass rate',
      value: rateValue,
      raw: passRate.mean,
      status: status(passRate.mean, 'measured'),
      change: quality.delta,
    },
    {
      key: 'latency_p50',
      label: 'Typical reply (p50)',
      value: seconds(latencyBy('typical').value),
      raw: latencyBy('typical').value,
      status: status(latencyBy('typical').value, 'measured'),
      change: speed.delta,
    },
    {
      key: 'latency_p95',
      label: 'Slow reply (p95)',
      value: seconds(latencyBy('slow').value),
      raw: latencyBy('slow').value,
      status: status(latencyBy('slow').value, 'measured'),
      change: null,
    },
    {
      key: 'first_reply_p50',
      label: 'First words (p50)',
      value: seconds(latencyBy('first').value),
      raw: latencyBy('first').value,
      status: status(latencyBy('first').value, 'measured'),
      change: null,
    },
    {
      key: 'cost_per_100',
      label: 'Cost per 100 conversations',
      value: cost.value ?? 'Not measured',
      raw: result?.cost_per_100_conversations_usd ?? null,
      status: status(
        result?.cost_per_100_conversations_usd ?? null,
        'estimated',
      ),
      change: cost.delta,
    },
  ]
  const tokens = result?.tokens
  if (tokens)
    metrics.push(
      {
        key: 'input_tokens_mean',
        label: 'Input tokens per answer (mean)',
        value: whole(tokens.input_mean),
        raw: tokens.input_mean,
        status: status(tokens.input_mean, 'measured'),
        change: null,
      },
      {
        key: 'output_tokens_mean',
        label: 'Output tokens per answer (mean)',
        value: whole(tokens.output_mean),
        raw: tokens.output_mean,
        status: status(tokens.output_mean, 'measured'),
        change: null,
      },
    )
  if (result?.judge_score?.mean != null)
    metrics.push({
      key: 'judge_score',
      label: 'Judge score',
      value: score(result.judge_score).value,
      raw: result.judge_score.mean,
      status: status(result.judge_score.mean, 'measured'),
      change: null,
    })
  if (result?.cold_start_s != null)
    metrics.push({
      key: 'cold_start',
      label: 'Cold start',
      value: seconds(result.cold_start_s),
      raw: result.cold_start_s,
      status: status(result.cold_start_s, 'measured'),
      change: null,
    })

  // The scorecard's Reliability panel, word for word. Its details are fixed text, so nothing here can carry a name.
  const reliability: ExportReliability[] = (reliabilityRows(result) ?? []).map(
    (row) => ({
      key: row.key,
      label: row.label,
      value: row.value ?? 'Not measured',
      status:
        row.value === null
          ? 'unavailable'
          : unmeasured
            ? 'unverified'
            : row.key === 'success'
              ? 'estimated'
              : 'measured',
      detail: row.detail,
    }),
  )

  // Custom kinds are already numbered, so their titles need no further hiding.
  const kinds = kindRows(
    report,
    result,
    subject.referenceResult,
    comparison,
  ).map((row) => ({
    title: includeNames ? row.title : kindTitle(row.name),
    cases: row.cases,
    pass_rate: percent(row.rate),
    rate: row.rate,
    not_passed: row.failedCases,
    errored: row.erroredCases,
  }))

  // Case IDs and outcomes only. The reason text can quote an expected answer, so it is never exported.
  const cases = quickCheck
    ? qcOutcomes.map((outcome) => ({
        id: outcome.label,
        kind: includeNames
          ? outcome.item.category
          : kindTitle(outcome.item.category),
        status: outcome.status,
      }))
    : caseOutcomes(result?.failed_cases ?? []).map((row, index) => ({
        id: includeNames ? row.caseId : `Case ${index + 1}`,
        kind: kindTitle(row.category),
        status: caseStatus(row, result?.repeats),
      }))

  const cases_count = result?.case_count || report.dataset.case_count
  const repeats = result?.repeats ?? 0
  const asked = repeats > 1 ? `${plural(repeats, 'time')} each` : 'once each'
  const method = [
    modeMeanings[report.mode],
    quickCheck
      ? `Quick Check asked the pinned agent version ${plural(cases_count, 'question')}, ${asked}, live.`
      : `Test set ${includeNames ? [builtInSetName(report.dataset.id), report.dataset.id].filter(Boolean).join(', ID ') : '(name hidden)'}: ${plural(cases_count, 'case')}${repeats ? `, each answered ${plural(repeats, 'time')}` : ''}.`,
    quickCheck
      ? 'Answer present checks for a reply. Answer contains checks for literal text, not correctness. Only returned answers are checked.'
      : 'Answers are scored by the checks in the test set.',
    'Pass rate is passed answers divided by scored answers. Timeouts, incomplete replies and an unreachable agent are not the agent\u2019s answer, so they are counted apart and left out of the rate. When they are too many, the result is inconclusive.',
    'Reply times are measured from the question being sent to the reply finishing. p50 is the typical reply; p95 is a slow one (1 in 20 takes longer).',
    'Cost is an estimate from reported token counts and list prices. It is not a bill.',
    ...(quickCheck
      ? ['Quick Check results are indicative. They are not a release decision.']
      : []),
  ]

  // A model may be named for a setup by its id, so the setups are named before the rows are written.
  // A model version is free text too: a redacted copy keeps only a version number or a date.
  const revision = report.provenance?.model_revision ?? null
  const recorded =
    report.provenance && !includeNames
      ? {
          ...report.provenance,
          model_revision:
            revision && /^\d{4}-\d{2}-\d{2}$/.test(revision)
              ? revision
              : plainVersion(revision),
          models_reported: Object.fromEntries(
            Object.entries(report.provenance.models_reported).map(
              ([config, models]) => [
                setups[config] ?? HIDDEN.agent,
                models.map(() => HIDDEN.model),
              ],
            ),
          ),
        }
      : report.provenance
  const provenance = [...provenanceRows(recorded), ...bootstrapRows(comparison)]
    .filter(
      (row) => includeNames || !['Run by', 'Run order'].includes(row.label),
    )
    .map((row) => ({ label: row.label, value: scrub(row.value) }))
  const prices = priceSummary(report.price_table)
    // A price file is often a local path, which can carry a person's name.
    .filter((part) => includeNames || !part.startsWith('File '))
    .map(scrub)
  if (prices.length)
    provenance.push({ label: 'Price list', value: prices.join('; ') })

  // The report's own notes and limits are free text, which can name a customer, a person or a
  // resource that no pattern can catch. A redacted copy leaves them out and gives the Lab's
  // standard limits instead.
  const leftOut = (count: number, what: string) =>
    `The report's own ${plural(count, what)} ${count === 1 ? 'is' : 'are'} left out of this redacted copy, because free text can name people, customers or resources. Turn on Include names and identifiers to include ${count === 1 ? 'it' : 'them'}.`
  const limits = includeNames
    ? report.limits
    : [
        ...(quickCheck
          ? [
              `A Quick Check asks a few questions, here ${asked}. Treat it as a first look, not a release decision.`,
            ]
          : []),
        'A small test set can hide or exaggerate a gap of a few points.',
        'Cost uses list prices, not your contract rates.',
        'Reply times depend on where and when they were measured.',
        ...(unmeasured
          ? [
              'These numbers were not measured live here, so they are not assessed.',
            ]
          : []),
        ...(report.limits.length
          ? [leftOut(report.limits.length, 'limit')]
          : []),
      ]
  const notes = includeNames
    ? report.notes
    : report.notes.length
      ? [leftOut(report.notes.length, 'note')]
      : []

  const redaction = includeNames
    ? [
        'Names are included: agent, model, test set and tool names, and who ran the report. The report\u2019s own notes and limits are included as written.',
        'Question and answer text, and the reason text of each case, are never included.',
      ]
    : [
        'Redacted: agent, model, setup, test set, tool and person names are hidden. Custom kinds of test and case IDs are replaced with numbers.',
        'The report\u2019s own notes and limits are left out, because free text can name people or customers. The limits shown are the Lab\u2019s standard ones.',
        'Links, email addresses, IDs, Azure resource names and price file paths are hidden.',
        'Question and answer text, and the reason text of each case, are never included.',
      ]

  const generated = options.generatedAt ?? new Date()
  return {
    schema: EXPORT_SCHEMA,
    schema_version: EXPORT_SCHEMA_VERSION,
    redacted: !includeNames,
    generated_at: generated.toISOString(),
    kind: quickCheck ? 'quick-check' : 'benchmark',
    title: quickCheck
      ? 'Quick Check report \u2014 indicative'
      : 'Agent benchmark report',
    target,
    run: {
      date: dateLabel(report.created_at),
      created_at: report.created_at,
      origin: options.origin ? originLabels[options.origin] : null,
      mode: modeWords[report.mode],
      evidence_class: evidence,
      evidence: evidence ? evidenceWords[evidence] : 'Not stated',
      evidence_meaning: evidence
        ? evidenceMeanings[evidence]
        : 'The report does not say how its numbers were obtained.',
    },
    verdict,
    pass_rate: passRate,
    outcomes,
    metrics,
    reliability,
    kinds,
    cases,
    confidence: confidence.lines,
    method,
    limits,
    notes,
    provenance,
    evidence_legend: (
      [
        'live_measured',
        'recorded_from_live',
        'transcribed',
        'illustrative',
      ] as const
    ).map((key) => ({
      key,
      label: evidenceWords[key],
      meaning: evidenceMeanings[key],
      applies: key === evidence,
    })),
    redaction,
  }
}

export const slug = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40)

export function exportFileName(doc: ReportExport, extension: string) {
  const day =
    doc.run.created_at.slice(0, 10).replace(/[^0-9-]/g, '') || 'undated'
  const who = doc.redacted ? 'redacted' : slug(doc.target.agent) || 'agent'
  return `${doc.kind}-report-${who}-${day}.${extension}`
}

export function toJson(doc: ReportExport) {
  return `${JSON.stringify(doc, null, 2)}\n`
}

const targetLine = (doc: ReportExport) =>
  `${doc.target.agent}${doc.target.version ? ` @ version ${doc.target.version}` : ''}`

const cell = (text: string | number | null) =>
  String(text ?? '\u2014')
    .replace(/\\/g, '\\\\')
    .replace(/\|/g, '\\|')
    .replace(/\r?\n/g, ' ')

export const mdTable = (
  head: string[],
  rows: (string | number | null)[][],
  numeric: number[] = [],
) =>
  [
    `| ${head.map(cell).join(' | ')} |`,
    `| ${head.map((_, index) => (numeric.includes(index) ? '---:' : '---')).join(' | ')} |`,
    ...rows.map((row) => `| ${row.map(cell).join(' | ')} |`),
  ].join('\n')

const NO_RELIABILITY =
  'Not measured: this report was made before errors, retries and first words were recorded.'

export const bullets = (lines: string[]) =>
  lines.map((line) => `- ${line}`).join('\n')

// The errors column only appears when there is an error to show.
function kindTable(doc: ReportExport) {
  const errors = doc.kinds.some((row) => row.errored > 0)
  return {
    columns: [
      'Kind',
      'Cases',
      'Pass rate',
      'Not passed',
      ...(errors ? ['Errors (not scored)'] : []),
    ],
    rows: doc.kinds.map((row) => [
      row.title,
      row.cases,
      row.pass_rate,
      row.not_passed,
      ...(errors ? [row.errored] : []),
    ]),
    numeric: errors ? [1, 2, 3, 4] : [1, 2, 3],
  }
}

const casesHeading = (doc: ReportExport) =>
  doc.cases.some((row) => row.status.includes(statusLabels.error))
    ? 'Cases that did not pass or had errors'
    : 'Cases that did not pass'

export function toMarkdown(doc: ReportExport) {
  const parts: string[] = [
    `# ${doc.title}`,
    mdTable(
      ['Item', 'Value'],
      [
        ['Agent', targetLine(doc)],
        ['Model', doc.target.model],
        ...(doc.target.setup
          ? [
              ['Setup', doc.target.setup],
              ['Compared with', doc.target.reference],
            ]
          : []),
        ['Run date', doc.run.date],
        ...evidenceFact(doc.run),
        ['Mode', doc.run.mode],
        ...(doc.run.origin ? [['Source', doc.run.origin]] : []),
        ['Redacted', doc.redacted ? 'Yes' : 'No'],
      ],
    ),
    `## Result: ${doc.verdict.label}`,
    doc.verdict.sentence,
    ...(doc.verdict.notes.length ? [bullets(doc.verdict.notes)] : []),
    `**Pass rate:** ${doc.pass_rate.summary}.${doc.pass_rate.note ? ` ${doc.pass_rate.note}.` : ''}`,
    '## Measures',
    mdTable(
      ['Measure', 'Value', 'Status', 'Change from reference'],
      doc.metrics.map((metric) => [
        metric.label,
        metric.value,
        metricStatusLabels[metric.status],
        metric.change,
      ]),
      [1],
    ),
  ]
  parts.push(
    '## Reliability',
    doc.reliability.length
      ? mdTable(
          ['Measure', 'Value', 'Status', 'What it means'],
          doc.reliability.map((row) => [
            row.label,
            row.value,
            metricStatusLabels[row.status],
            row.detail,
          ]),
          [1],
        )
      : NO_RELIABILITY,
  )
  if (doc.outcomes.length)
    parts.push(
      '## Outcomes',
      mdTable(
        ['Outcome', 'Count', 'In pass rate'],
        doc.outcomes.map((row) => [
          row.label,
          row.count,
          row.in_pass_rate ? 'Yes' : 'No, counted apart',
        ]),
        [1],
      ),
    )
  if (doc.kinds.length) {
    const { columns, rows, numeric } = kindTable(doc)
    parts.push('## Results by kind of test', mdTable(columns, rows, numeric))
  }
  if (doc.cases.length)
    parts.push(
      doc.kind === 'quick-check'
        ? '## Question outcomes'
        : `## ${casesHeading(doc)}`,
      mdTable(
        ['Case', 'Kind', 'Outcome'],
        doc.cases.map((row) => [row.id, row.kind, row.status]),
      ),
    )
  parts.push(
    '## How much the numbers rest on',
    bullets(doc.confidence),
    '## Method',
    bullets(doc.method),
    '## Limits',
    bullets(doc.limits.length ? doc.limits : ['The report lists no limits.']),
  )
  if (doc.notes.length) parts.push('## Notes', bullets(doc.notes))
  parts.push(
    '## Provenance',
    ...(doc.provenance.length
      ? [
          mdTable(
            ['Item', 'Value'],
            doc.provenance.map((row) => [row.label, row.value]),
          ),
        ]
      : []),
    '**Evidence classes**',
    bullets(
      doc.evidence_legend.map(
        (row) =>
          `${row.applies ? '**' : ''}${row.label}${row.applies ? ' (this report)**' : ''}: ${row.meaning}`,
      ),
    ),
    '## Redaction',
    bullets(doc.redaction),
    `_Generated ${doc.generated_at} by Foundry Agent Lab._`,
  )
  return `${parts.join('\n\n')}\n`
}

export const esc = (text: string | number | null | undefined) =>
  String(text ?? '\u2014')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')

export const htmlList = (lines: string[]) =>
  `<ul>${lines.map((line) => `<li>${esc(line)}</li>`).join('')}</ul>`

export const htmlTable = (
  caption: string,
  head: string[],
  rows: (string | number | null)[][],
  numeric: number[] = [],
) =>
  `<table><caption>${esc(caption)}</caption><thead><tr>${head
    .map(
      (name, index) =>
        `<th scope="col"${numeric.includes(index) ? ' class="rx-num"' : ''}>${esc(name)}</th>`,
    )
    .join('')}</tr></thead><tbody>${rows
    .map(
      (row) =>
        `<tr>${row
          .map((value, index) =>
            index === 0
              ? `<th scope="row">${esc(value)}</th>`
              : `<td${numeric.includes(index) ? ' class="rx-num"' : ''}>${esc(value)}</td>`,
          )
          .join('')}</tr>`,
    )
    .join('')}</tbody></table>`

const verdictTone = (doc: ReportExport) =>
  doc.verdict.indicative
    ? 'indicative'
    : ((
        {
          'Within limits': 'ok',
          'Outside limits': 'bad',
          'Not enough evidence': 'warn',
        } as Record<string, string>
      )[doc.verdict.label] ?? 'none')

// The report as an <article>. Shared by the downloaded HTML file and the in-app print view.
export function toHtmlArticle(doc: ReportExport) {
  const facts: [string, string][] = [
    ['Agent', targetLine(doc)],
    ['Model', doc.target.model],
    ...(doc.target.setup
      ? ([
          ['Setup', doc.target.setup],
          ['Compared with', doc.target.reference ?? ''],
        ] as [string, string][])
      : []),
    ['Run date', doc.run.date],
    ...evidenceFact(doc.run),
    ['Mode', doc.run.mode],
    ...(doc.run.origin
      ? ([['Source', doc.run.origin]] as [string, string][])
      : []),
  ]
  const tiles = doc.metrics
    .filter((metric) =>
      ['pass_rate', 'latency_p50', 'latency_p95', 'cost_per_100'].includes(
        metric.key,
      ),
    )
    .map(
      (metric) =>
        `<div class="rx-tile"><p class="rx-tile-label">${esc(metric.label)}</p><p class="rx-tile-value">${esc(
          metric.key === 'pass_rate' &&
            doc.kind === 'quick-check' &&
            doc.pass_rate.denominator
            ? `${doc.pass_rate.passed ?? '\u2014'} of ${doc.pass_rate.denominator}`
            : metric.value,
        )}</p><p class="rx-tile-status rx-status-${metric.status}">${esc(metricStatusLabels[metric.status])}</p></div>`,
    )
    .join('')
  const sections: string[] = [
    `<header class="rx-head"><p class="rx-eyebrow">Foundry Agent Lab${doc.redacted ? ' \u00b7 Redacted' : ''}</p><h1>${esc(doc.title)}</h1><dl class="rx-facts">${facts
      .map(
        ([label, value]) =>
          `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`,
      )
      .join('')}</dl></header>`,
    `<section class="rx-verdict rx-verdict-${verdictTone(doc)}" aria-labelledby="rx-verdict-title"><h2 id="rx-verdict-title">${esc(doc.verdict.label)}</h2><p>${esc(doc.verdict.sentence)}</p>${doc.verdict.notes.length ? htmlList(doc.verdict.notes) : ''}</section>`,
    `<section aria-label="Headline measures"><div class="rx-tiles">${tiles}</div><p class="rx-pass">Pass rate: <strong>${esc(doc.pass_rate.summary)}</strong>.${doc.pass_rate.note ? ` ${esc(doc.pass_rate.note)}.` : ''}</p></section>`,
    `<section aria-labelledby="rx-measures"><h2 id="rx-measures">Measures</h2>${htmlTable(
      'Every measure, with whether it was measured, estimated or unavailable',
      ['Measure', 'Value', 'Status', 'Change from reference'],
      doc.metrics.map((metric) => [
        metric.label,
        metric.value,
        metricStatusLabels[metric.status],
        metric.change,
      ]),
      [1],
    )}</section>`,
    `<section aria-labelledby="rx-reliability"><h2 id="rx-reliability">Reliability</h2>${
      doc.reliability.length
        ? htmlTable(
            'Errors, timeouts, retries, first words, agreement across repeats and cost per passed question',
            ['Measure', 'Value', 'Status', 'What it means'],
            doc.reliability.map((row) => [
              row.label,
              row.value,
              metricStatusLabels[row.status],
              row.detail,
            ]),
            [1],
          )
        : `<p>${esc(NO_RELIABILITY)}</p>`
    }</section>`,
  ]
  if (doc.outcomes.length)
    sections.push(
      `<section aria-labelledby="rx-outcomes"><h2 id="rx-outcomes">Outcomes</h2>${htmlTable(
        'What happened to every question asked',
        ['Outcome', 'Count', 'In pass rate'],
        doc.outcomes.map((row) => [
          row.label,
          row.count,
          row.in_pass_rate ? 'Yes' : 'No, counted apart',
        ]),
        [1],
      )}</section>`,
    )
  if (doc.kinds.length) {
    const { columns, rows, numeric } = kindTable(doc)
    sections.push(
      `<section aria-labelledby="rx-kinds"><h2 id="rx-kinds">Results by kind of test</h2>${htmlTable(
        'Pass rate for each kind of test',
        columns,
        rows,
        numeric,
      )}</section>`,
    )
  }
  if (doc.cases.length)
    sections.push(
      `<section aria-labelledby="rx-cases"><h2 id="rx-cases">${doc.kind === 'quick-check' ? 'Question outcomes' : casesHeading(doc)}</h2>${htmlTable(
        'Case outcomes, without question or answer text',
        ['Case', 'Kind', 'Outcome'],
        doc.cases.map((row) => [row.id, row.kind, row.status]),
      )}</section>`,
    )
  sections.push(
    `<section aria-labelledby="rx-confidence"><h2 id="rx-confidence">How much the numbers rest on</h2>${htmlList(doc.confidence)}</section>`,
    `<section aria-labelledby="rx-method"><h2 id="rx-method">Method</h2>${htmlList(doc.method)}</section>`,
    `<section aria-labelledby="rx-limits"><h2 id="rx-limits">Limits</h2>${htmlList(doc.limits.length ? doc.limits : ['The report lists no limits.'])}</section>`,
  )
  if (doc.notes.length)
    sections.push(
      `<section aria-labelledby="rx-notes"><h2 id="rx-notes">Notes</h2>${htmlList(doc.notes)}</section>`,
    )
  sections.push(
    `<section aria-labelledby="rx-provenance"><h2 id="rx-provenance">Provenance</h2>${
      doc.provenance.length
        ? htmlTable(
            'Where the report came from',
            ['Item', 'Value'],
            doc.provenance.map((row) => [row.label, row.value]),
          )
        : ''
    }<h3>Evidence classes</h3><ul class="rx-legend">${doc.evidence_legend
      .map(
        (row) =>
          `<li${row.applies ? ' class="rx-applies"' : ''}><strong>${esc(row.label)}${row.applies ? ' (this report)' : ''}</strong>: ${esc(row.meaning)}</li>`,
      )
      .join('')}</ul></section>`,
    `<section aria-labelledby="rx-redaction"><h2 id="rx-redaction">Redaction</h2>${htmlList(doc.redaction)}</section>`,
    `<footer class="rx-foot">Generated ${esc(doc.generated_at)} by Foundry Agent Lab.</footer>`,
  )
  return `<article class="rx-doc" lang="en">${sections.join('')}</article>`
}

// A standalone, print-ready HTML file. Its styles are inside the file, so it needs nothing else.
export const toHtml = (doc: ReportExport, css: string) =>
  htmlPage(doc.title, toHtmlArticle(doc), css)

export function htmlPage(title: string, article: string, css: string) {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>${esc(title)}</title>
<style>${css}</style>
</head>
<body class="rx-page">
${article}
</body>
</html>
`
}
