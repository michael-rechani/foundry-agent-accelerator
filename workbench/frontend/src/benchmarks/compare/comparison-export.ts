// A shareable copy of a comparison: every compared run with its verdict, next to the baseline.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Each run's numbers and words come from buildExport, so they match the single-report export and
// follow the same redaction. Hidden runs are numbered in the order the page shows them.
import {
  dollars,
  type ExperimentReport,
  type PriceTable,
  type Verdict,
} from '../../experiments.ts'
import {
  agentHider,
  buildExport,
  bullets,
  esc,
  evidenceFact,
  htmlList,
  htmlPage,
  htmlTable,
  mdTable,
  metricStatusLabels,
  slug,
  type ExportOptions,
  type ReportExport,
} from '../../evaluate-report/report-export.ts'
import { caseOutcomes, subjectOf } from '../../evaluate-report/report-model.ts'
import {
  costExplanation,
  deltaRows,
  pairedSentence,
  priceBasis,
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
  original_price_basis: string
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
  cost_comparison: string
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
    hideAgent: agentHider(names, baselineConfig),
  }

  // Source paths and URLs can identify people. Keep known public lists and
  // assign stable labels to private sources so different lists stay distinct.
  const sources = new Map<string, number>()
  function publicBasis(table: PriceTable | null | undefined) {
    if (!table || includeNames) return table
    const key = JSON.stringify([table.file, table.source])
    if (!sources.has(key)) sources.set(key, sources.size + 1)
    const known =
      table.file === "The Lab's built-in price list" ||
      /^(?:workbench\/benchmark_core\/data\/)?model-prices-\d{4}-\d{2}\.json$/.test(
        table.file ?? '',
      )
    return {
      ...table,
      file:
        known &&
        (!table.source ||
          table.source === 'https://prices.azure.com/api/retail/prices')
          ? table.file
          : table.file || table.source
            ? `Price source ${sources.get(key)}`
            : null,
      source: null,
      retrieved_on: /^\d{4}-\d{2}-\d{2}$/.test(table.retrieved_on ?? '')
        ? table.retrieved_on
        : null,
      currency: table.currency === 'USD' ? 'USD' : null,
      unit: table.unit === 'per 1M tokens' ? table.unit : null,
      region: null,
      deployment_type: null,
    }
  }

  // The same hidden case gets the same number in every run.
  const caseNumbers = new Map<string, number>()
  const side = (from: ExperimentReport, id: string, doc: ReportExport) => {
    const { result, comparison } = subjectOf(from, id)
    const cost = comparison?.cost_comparison
    const cases = caseOutcomes(result?.failed_cases ?? []).map((row, index) => {
      const key = `${row.category}\u0000${row.caseId}`
      const number = caseNumbers.get(key) ?? caseNumbers.size + 1
      caseNumbers.set(key, number)
      return {
        id: includeNames ? row.caseId : `Case ${number}`,
        kind: doc.cases[index].kind,
        status: doc.cases[index].status,
      }
    })
    const config = report.configs.find((item) => item.id === id)!
    return {
      name: names[id],
      label: includeNames ? config.label : null,
      version: doc.target.version,
      model: doc.target.model,
      original_price_basis: priceBasis(publicBasis(result?.price_table)),
      pass_rate: { ...doc.pass_rate, note: repeatWords(doc.pass_rate.note) },
      outcomes: doc.outcomes,
      metrics: doc.metrics.map((metric) => ({
        ...metric,
        change:
          metric.key === 'cost_per_100' &&
          metric.change &&
          cost?.status === 'repriced'
            ? `Repriced: ${dollars(cost.baseline_per_100_usd)} to ${dollars(cost.candidate_per_100_usd)}; ${baselineWords(metric.change)}`
            : baselineWords(metric.change),
      })),
      reliability: doc.reliability,
      kinds: doc.kinds,
      cases,
      confidence: doc.confidence,
    }
  }

  // With only its own setup left, the baseline is read as a report about itself.
  const alone = { ...report, configs: [baselineConfig] }
  const baselineDoc = buildExport(alone, baselineConfig.id, shared)
  const baseline = side(alone, baselineConfig.id, baselineDoc)
  const docs = rows.map((row) => buildExport(report, row.id, shared))
  const compared = rows.map((row, index): ComparedRun => {
    const cost = row.comparison?.cost_comparison
    return {
      ...side(report, row.id, docs[index]),
      cost_comparison: costExplanation(
        cost && {
          ...cost,
          price_table: publicBasis(cost.price_table) ?? null,
        },
      ),
      verdict: {
        key: row.verdict,
        label: row.verdictLabel,
        meaning: verdictMeaning[row.verdict],
        notes: docs[index].verdict.notes,
      },
      paired: pairedSentence(row.paired),
    }
  })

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
  ...evidenceFact(doc.run),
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
          caption:
            'Original estimates use each run’s own price list. Cost changes use only comparable estimates.',
          head: ['Run', 'Original price list', 'Basis for the cost change'],
          rows: [
            [doc.baseline.name, doc.baseline.original_price_basis, 'Baseline'],
            ...doc.compared.map((run) => [
              run.name,
              run.original_price_basis,
              run.cost_comparison,
            ]),
          ],
        },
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
            (row) =>
              `${row.pass_rate} (${row.not_passed} not passed${row.errored ? `, ${row.errored} with errors` : ''})`,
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
