// A shareable copy of a comparison: every compared run with its verdict, next to the baseline.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Each run's numbers and words come from buildExport, so they match the single-report export and
// follow the same redaction. Hidden runs are numbered in the order the page shows them.
import {
  INFRASTRUCTURE,
  outcomeLabels,
  type ExperimentConfig,
  type ExperimentReport,
  type FailedCase,
  type Verdict,
} from '../../experiments.ts'
import {
  buildExport,
  bullets,
  esc,
  htmlList,
  htmlPage,
  htmlTable,
  mdTable,
  metricStatusLabels,
  slug,
  type ExportOptions,
  type ReportExport,
} from '../../evaluate-report/report-export.ts'
import {
  caseOutcomes,
  failureOutcome,
  kindRows,
  statusLabels,
  subjectOf,
} from '../../evaluate-report/report-model.ts'
import {
  deltaRows,
  pairedSentence,
  verdictMeaning,
  type PairedEvidence,
} from './compare-model.ts'

export const COMPARISON_SCHEMA = 'foundry-agent-lab/benchmark-comparison-export'
export const COMPARISON_SCHEMA_VERSION = 1

export type ComparisonSide = {
  // "Baseline run" or "Compared run 2", whether or not names are included.
  name: string
  // The run's own label. Null in a redacted copy.
  label: string | null
  version: string | null
  model: string
} & Pick<
  ReportExport,
  | 'pass_rate'
  | 'outcomes'
  | 'metrics'
  | 'reliability'
  | 'kinds'
  | 'cases'
  | 'confidence'
>

export type ComparedRun = ComparisonSide & {
  verdict: { key: Verdict; label: string; meaning: string; notes: string[] }
  paired: string
}

export type ComparisonExport = {
  schema: typeof COMPARISON_SCHEMA
  schema_version: typeof COMPARISON_SCHEMA_VERSION
  redacted: boolean
  generated_at: string
  kind: 'comparison'
  title: string
  run: ReportExport['run']
  baseline: ComparisonSide
  compared: ComparedRun[]
} & Pick<
  ReportExport,
  'method' | 'limits' | 'notes' | 'provenance' | 'evidence_legend' | 'redaction'
>

// The report's own words call one round of answers a run and the baseline a reference setup.
// Here a run is a whole report, so those words would mislead.
const repeatWords = (note: string | null) =>
  note
    ?.replace('Same in every run', 'Same in every repeat')
    .replace(/\bRuns (ranged|differed)\b/, 'Repeats $1') ?? null
const baselineWords = (text: string | null) =>
  text?.replaceAll('the reference setup', 'the baseline') ?? null

// The verdict rules start some reasons with an agent's name. These two shapes find it by position, so a
// name of any length or spelling is hidden (see compare_pair in workbench/verdict_rules.py).
const AGENT_REASONS = [
  /^(.+): (?=[+-][\d.]+ percentage points over )/s,
  /^(.+): (?=.+ pass rate fell by [\d.]+ points \(separate safety signal)/s,
]

// This one starts with a run's id instead.
const RUN_REASON = /^(.+): (?=\d+ of \d+ answers got no reply )/s

// Hides those names, and says which run or agent each line is about.
function agentHider(names: Record<string, string>, baseline: ExperimentConfig) {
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
        return `Target agent${rest}`
      const number = numbers.get(agent) ?? numbers.size + 1
      numbers.set(agent, number)
      return `Agent group ${number}${rest}`
    }
    return reason
  }
}

// The text after the last "@" of an agent can be any word, so only a plain version number is safe to show.
const plainVersion = (version: string | null) =>
  version && /^v?\d{1,4}(\.\d{1,4}){0,3}$/i.test(version) ? version : null

// A timeout, an incomplete reply or an unreachable agent is not the agent's answer, so it is no failed check.
const isError = (failure: FailedCase) =>
  INFRASTRUCTURE.includes(failureOutcome(failure))

// The status of each case, with errors named apart from failed checks.
function caseStatus(failures: FailedCase[]) {
  const errors = [
    ...new Set(
      failures
        .filter(isError)
        .map((failure) => outcomeLabels[failureOutcome(failure)]),
    ),
  ]
  const [scored] = caseOutcomes(failures.filter((item) => !isError(item)))
  return [
    ...(scored ? [statusLabels[scored.status]] : []),
    ...(errors.length ? [`Not scored: ${errors.join(', ')}`] : []),
  ].join('; ')
}

// Lines that are not true of every run come first and say whose they are.
function linesByRun(sides: { name: string; lines: string[] }[]) {
  const everywhere = (line: string) =>
    sides.every(({ lines }) => lines.includes(line))
  return [
    ...sides.flatMap(({ name, lines }) =>
      lines
        .filter((line) => !everywhere(line))
        .map((line) => `${name}: ${line}`),
    ),
    ...sides[0].lines.filter(everywhere),
  ]
}

export function buildComparisonExport(
  report: ExperimentReport,
  paired: Record<string, PairedEvidence>,
  options: Omit<ExportOptions, 'setupPlaceholders' | 'agentLabels'> = {},
): ComparisonExport {
  const includeNames = options.includeNames ?? false
  const rows = deltaRows(report, paired)
  const baselineConfig = report.configs.find(
    (config) => config.id === report.baseline_config_id,
  )!
  const names: Record<string, string> = { [baselineConfig.id]: 'Baseline run' }
  rows.forEach((row, index) => {
    names[row.id] = `Compared run ${index + 1}`
  })
  const shared = {
    ...options,
    generatedAt: options.generatedAt ?? new Date(),
    setupPlaceholders: names,
  }
  const hideAgent = agentHider(names, baselineConfig)
  const source: ExperimentReport = includeNames
    ? report
    : {
        ...report,
        comparisons: report.comparisons.map((item) => {
          const config = report.configs.find(
            (other) => other.id === item.config_id,
          )
          return config
            ? {
                ...item,
                reasons: item.reasons.map((line) => hideAgent(line, config)),
              }
            : item
        }),
      }

  // The same hidden case gets the same number in every run.
  const caseNumbers = new Map<string, number>()
  const side = (from: ExperimentReport, id: string, doc: ReportExport) => {
    const { result } = subjectOf(from, id)
    const failed = result?.failed_cases ?? []
    const cases = caseOutcomes(failed).map((row, index) => {
      const key = `${row.category}\u0000${row.caseId}`
      const number = caseNumbers.get(key) ?? caseNumbers.size + 1
      caseNumbers.set(key, number)
      return {
        id: includeNames ? row.caseId : `Case ${number}`,
        kind: doc.cases[index].kind,
        status: caseStatus(
          failed.filter(
            (item) =>
              item.case_id === row.caseId && item.category === row.category,
          ),
        ),
      }
    })
    const scoredKinds = kindRows(
      from,
      result && {
        ...result,
        failed_cases: failed.filter((item) => !isError(item)),
      },
      null,
      null,
    )
    const config = report.configs.find((item) => item.id === id)!
    return {
      name: names[id],
      label: includeNames ? config.label : null,
      version: includeNames
        ? doc.target.version
        : plainVersion(doc.target.version),
      model: doc.target.model,
      pass_rate: { ...doc.pass_rate, note: repeatWords(doc.pass_rate.note) },
      outcomes: doc.outcomes,
      metrics: doc.metrics.map((metric) => ({
        ...metric,
        change: baselineWords(metric.change),
      })),
      reliability: doc.reliability,
      kinds: doc.kinds.map((kind, index) => ({
        ...kind,
        not_passed: scoredKinds[index].failedCases,
      })),
      cases,
      confidence: doc.confidence,
    }
  }

  // With only its own setup left, the baseline is read as a report about itself.
  const alone = { ...report, configs: [baselineConfig] }
  const baselineDoc = buildExport(alone, baselineConfig.id, shared)
  const baseline = side(alone, baselineConfig.id, baselineDoc)
  const docs = rows.map((row) => buildExport(source, row.id, shared))
  const compared = rows.map((row, index): ComparedRun => ({
    ...side(source, row.id, docs[index]),
    verdict: {
      key: row.verdict,
      label: row.verdictLabel,
      meaning: verdictMeaning[row.verdict],
      notes: docs[index].verdict.notes,
    },
    paired: pairedSentence(row.paired),
  }))

  const inEveryRun = (row: { label: string; value: string }) =>
    docs.every((doc) =>
      doc.provenance.some(
        (item) => item.label === row.label && item.value === row.value,
      ),
    )
  const first = docs[0] ?? baselineDoc
  return {
    schema: COMPARISON_SCHEMA,
    schema_version: COMPARISON_SCHEMA_VERSION,
    redacted: !includeNames,
    generated_at: first.generated_at,
    kind: 'comparison',
    title: 'Agent benchmark comparison',
    run: first.run,
    baseline,
    compared,
    method: linesByRun([
      { name: baseline.name, lines: baselineDoc.method },
      ...docs.map((doc, index) => ({
        name: compared[index].name,
        lines: doc.method,
      })),
    ]),
    limits: first.limits,
    notes: first.notes,
    provenance: [
      ...first.provenance.filter(inEveryRun),
      ...docs.flatMap((doc, index) =>
        doc.provenance
          .filter((row) => !inEveryRun(row))
          .map((row) => ({
            label: `${compared[index].name}: ${row.label}`,
            value: row.value,
          })),
      ),
    ],
    evidence_legend: first.evidence_legend,
    redaction: first.redaction,
  }
}

type Cell = string | number | null
type Block =
  | { text: string }
  | { list: string[] }
  | { caption: string; head: string[]; rows: Cell[][] }
type Section = { title: string; tone?: string; blocks: Block[] }

const shownName = (side: ComparisonSide) =>
  side.label ? `${side.name}: ${side.label}` : side.name

const tones: Record<Verdict, string> = {
  ok: 'none',
  improvement: 'ok',
  regression: 'bad',
  inconclusive: 'warn',
}

const facts = (doc: ComparisonExport): [string, string][] => [
  ['Baseline', doc.baseline.label ?? doc.baseline.name],
  ['Compared runs', String(doc.compared.length)],
  ['Latest run date', doc.run.date],
  ['Evidence', doc.run.evidence],
  ['Mode', doc.run.mode],
  ...(doc.run.origin
    ? ([['Source', doc.run.origin]] as [string, string][])
    : []),
  ['Redacted', doc.redacted ? 'Yes' : 'No'],
]

// One row per item and one column per run, in the order the runs list them.
function byRun<T>(
  sides: ComparisonSide[],
  items: (side: ComparisonSide) => T[],
  key: (item: T) => string,
  head: (item: T) => Cell[],
  value: (item: T) => Cell,
): Cell[][] {
  const found = new Map<string, T>()
  for (const side of sides)
    for (const item of items(side))
      if (!found.has(key(item))) found.set(key(item), item)
  return [...found].map(([id, item]) => [
    ...head(item),
    ...sides.map((side) => {
      const own = items(side).find((other) => key(other) === id)
      return own ? value(own) : null
    }),
  ])
}

// Every part of the copy after its heading, for both Markdown and HTML.
function sections(doc: ComparisonExport): Section[] {
  const sides: ComparisonSide[] = [doc.baseline, ...doc.compared]
  const runNames = sides.map((side) => side.name)
  const out: Section[] = [
    {
      title: 'Verdicts',
      blocks: [
        {
          caption: 'Every run in this comparison, with its verdict',
          head: ['Run', 'Verdict', 'Pass rate', 'Version', 'Model'],
          rows: [
            [
              shownName(doc.baseline),
              'Baseline',
              doc.baseline.pass_rate.value,
              doc.baseline.version,
              doc.baseline.model,
            ],
            ...doc.compared.map((run) => [
              shownName(run),
              run.verdict.label,
              run.pass_rate.value,
              run.version,
              run.model,
            ]),
          ],
        },
      ],
    },
    ...doc.compared.map((run) => ({
      title: `${shownName(run)}: ${run.verdict.label}`,
      tone: tones[run.verdict.key],
      blocks: [
        { text: run.verdict.meaning },
        {
          text: `Pass rate: ${run.pass_rate.summary}.${run.pass_rate.note ? ` ${run.pass_rate.note}.` : ''}`,
        },
        { text: run.paired },
        { list: run.verdict.notes },
      ],
    })),
    {
      title: 'Measures',
      blocks: [
        {
          caption: 'Every measure by run, with its change from the baseline',
          head: ['Measure', ...runNames],
          rows: byRun(
            sides,
            (side) => side.metrics,
            (metric) => metric.key,
            (metric) => [metric.label],
            (metric) =>
              `${metric.value} (${[metricStatusLabels[metric.status], metric.change].filter(Boolean).join('; ')})`,
          ),
        },
      ],
    },
  ]
  if (sides.some((side) => side.reliability.length))
    out.push({
      title: 'Reliability',
      blocks: [
        {
          caption:
            'Errors, timeouts, retries, first words, agreement across repeats and cost per passed question',
          head: ['Measure', ...runNames],
          rows: byRun(
            sides,
            (side) => side.reliability,
            (row) => row.key,
            (row) => [row.label],
            (row) => `${row.value} (${metricStatusLabels[row.status]})`,
          ),
        },
      ],
    })
  if (sides.some((side) => side.outcomes.length))
    out.push({
      title: 'Outcomes',
      blocks: [
        {
          caption: 'What happened to every question asked',
          head: ['Outcome', 'In pass rate', ...runNames],
          rows: byRun(
            sides,
            (side) => side.outcomes,
            (row) => row.key,
            (row) => [
              row.label,
              row.in_pass_rate ? 'Yes' : 'No, counted apart',
            ],
            (row) => row.count,
          ),
        },
      ],
    })
  if (sides.some((side) => side.kinds.length))
    out.push({
      title: 'Results by kind of test',
      blocks: [
        {
          caption: 'Pass rate for each kind of test',
          head: ['Kind', ...runNames],
          rows: byRun(
            sides,
            (side) => side.kinds,
            (row) => row.title,
            (row) => [row.title],
            (row) => `${row.pass_rate} (${row.not_passed} not passed)`,
          ),
        },
      ],
    })
  if (sides.some((side) => side.cases.length))
    out.push({
      title: 'Cases that did not pass or had errors',
      blocks: [
        {
          caption:
            'Case outcomes, without question or answer text. Answers that were not scored are left out of the pass rate. A dash means the run lists no failure or error for that case.',
          head: ['Case', 'Kind', ...runNames],
          rows: byRun(
            sides,
            (side) => side.cases,
            (row) => `${row.kind}\u0000${row.id}`,
            (row) => [row.id, row.kind],
            (row) => row.status,
          ),
        },
      ],
    })
  out.push(
    {
      title: 'How much the numbers rest on',
      blocks: [
        {
          list: linesByRun(
            sides.map(({ name, confidence }) => ({ name, lines: confidence })),
          ),
        },
      ],
    },
    { title: 'Method', blocks: [{ list: doc.method }] },
    {
      title: 'Limits',
      blocks: [
        {
          list: doc.limits.length ? doc.limits : ['The runs list no limits.'],
        },
      ],
    },
  )
  if (doc.notes.length)
    out.push({ title: 'Notes', blocks: [{ list: doc.notes }] })
  if (doc.provenance.length)
    out.push({
      title: 'Provenance',
      blocks: [
        {
          caption: 'Where the comparison came from',
          head: ['Item', 'Value'],
          rows: doc.provenance.map((row) => [row.label, row.value]),
        },
      ],
    })
  out.push(
    {
      title: 'Evidence classes',
      blocks: [
        {
          list: doc.evidence_legend.map(
            (row) =>
              `${row.label}${row.applies ? ' (this comparison)' : ''}: ${row.meaning}`,
          ),
        },
      ],
    },
    { title: 'Redaction', blocks: [{ list: doc.redaction }] },
  )
  return out
}

export function comparisonFileName(doc: ComparisonExport, extension: string) {
  const day =
    doc.run.created_at.slice(0, 10).replace(/[^0-9-]/g, '') || 'undated'
  const who = doc.redacted
    ? 'redacted'
    : slug(doc.baseline.label ?? '') || 'runs'
  return `comparison-report-${who}-${day}.${extension}`
}

export const comparisonToJson = (doc: ComparisonExport) =>
  `${JSON.stringify(doc, null, 2)}\n`

const markdownBlock = (block: Block) =>
  'text' in block
    ? [block.text]
    : 'list' in block
      ? block.list.length
        ? [bullets(block.list)]
        : []
      : [mdTable(block.head, block.rows)]

export function comparisonToMarkdown(doc: ComparisonExport) {
  const parts = [
    `# ${doc.title}`,
    mdTable(['Item', 'Value'], facts(doc)),
    ...sections(doc).flatMap((section) => [
      `## ${section.title}`,
      ...section.blocks.flatMap(markdownBlock),
    ]),
    `_Generated ${doc.generated_at} by Foundry Agent Lab._`,
  ]
  return `${parts.join('\n\n')}\n`
}

const htmlBlock = (block: Block) =>
  'text' in block
    ? `<p>${esc(block.text)}</p>`
    : 'list' in block
      ? block.list.length
        ? htmlList(block.list)
        : ''
      : htmlTable(block.caption, block.head, block.rows)

export function comparisonToHtmlArticle(doc: ComparisonExport) {
  const head = `<header class="rx-head"><p class="rx-eyebrow">Foundry Agent Lab${doc.redacted ? ' \u00b7 Redacted' : ''}</p><h1>${esc(doc.title)}</h1><dl class="rx-facts">${facts(
    doc,
  )
    .map(
      ([label, value]) =>
        `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`,
    )
    .join('')}</dl></header>`
  const body = sections(doc)
    .map(
      (section, index) =>
        `<section${section.tone ? ` class="rx-verdict rx-verdict-${section.tone}"` : ''} aria-labelledby="rx-section-${index}"><h2 id="rx-section-${index}">${esc(section.title)}</h2>${section.blocks.map(htmlBlock).join('')}</section>`,
    )
    .join('')
  return `<article class="rx-doc" lang="en">${head}${body}<footer class="rx-foot">Generated ${esc(doc.generated_at)} by Foundry Agent Lab.</footer></article>`
}

export const comparisonToHtml = (doc: ComparisonExport, css: string) =>
  htmlPage(doc.title, comparisonToHtmlArticle(doc), css)
