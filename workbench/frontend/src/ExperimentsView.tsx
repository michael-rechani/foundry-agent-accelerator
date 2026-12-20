import { Fragment, useId, useState, type ReactNode } from 'react'
import { CircleAlert, CircleCheck, CircleDashed } from 'lucide-react'
import { ExperimentChart } from './ExperimentChart'
import { useExperiments, type ReportList } from './experiments-client'
import {
  categoryDelta,
  categoryNames,
  categoryTitles,
  change,
  chartPoints,
  comparisonFor,
  dateLabel,
  dollars,
  groupFailures,
  headline,
  isSafetyCategory,
  isSampleReport,
  limitRows,
  minutes,
  modeMeanings,
  modeWords,
  percent,
  perRunLabel,
  priceSummary,
  range,
  reportAgents,
  resultFor,
  routerLabel,
  routerRows,
  score,
  seconds,
  verdictLabels,
  whole,
  type Comparison,
  type ExperimentConfig,
  type ExperimentReport,
  type ExperimentResult,
  type Verdict,
} from './experiments'

const verdictIcons = {
  ok: CircleCheck,
  improvement: CircleCheck,
  regression: CircleAlert,
  inconclusive: CircleDashed,
}

// Colour only adds to the icon and the words.
function VerdictChip({ verdict }: { verdict: Verdict }) {
  const Icon = verdictIcons[verdict]
  return (
    <span className={`exp-chip exp-chip-${verdict}`}>
      <Icon size={14} aria-hidden="true" />
      {verdictLabels[verdict]}
    </span>
  )
}

function Missing({ text = 'Not measured in this run' }: { text?: string }) {
  return (
    <span className="exp-missing" title={text}>
      <span aria-hidden="true">{'\u2014'}</span>
      <span className="visually-hidden">{text}</span>
    </span>
  )
}

const cell = (value: ReactNode, text?: string) =>
  value === null ? <Missing text={text} /> : value

const measured = (
  value: number | null | undefined,
  format: (v: number) => string,
) => (typeof value === 'number' ? format(value) : null)

type TableRow = { key: string; cells: ReactNode[] }

// The one table. The first cell of a row is its header; the rest carry their column
// name so a narrow window can stack each row.
function DataTable({
  columns,
  subs,
  rows,
  caption,
  hideCaption = false,
}: {
  columns: string[]
  subs?: (string | undefined)[]
  rows: TableRow[]
  caption: string
  hideCaption?: boolean
}) {
  return (
    <div className="request-table-wrap">
      <table
        className={`request-table exp-table${columns.length <= 3 ? ' exp-table-pair' : ''}`}
      >
        <caption className={hideCaption ? 'visually-hidden' : undefined}>
          {caption}
        </caption>
        <thead>
          <tr>
            {columns.map((name, index) => (
              <th key={index} scope="col">
                {name || <span className="visually-hidden">Measure</span>}
                {subs?.[index] && (
                  <span className="exp-sub">{subs[index]}</span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              {row.cells.map((item, index) =>
                index === 0 ? (
                  <th key={index} scope="row">
                    {item}
                  </th>
                ) : (
                  <td key={index} data-label={columns[index]}>
                    {item}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

type Ctx = {
  report: ExperimentReport
  baseline: ExperimentConfig
  candidate: ExperimentConfig | null
  base: ExperimentResult | null
  own: ExperimentResult | null
  comparison: Comparison | null
}

type Measure<T> = {
  label: string
  sub?: string
  get: (item: T) => ReactNode
  // The change from the baseline, shown next to the picked setup's value.
  delta?: {
    of: (comparison: Comparison) => number | null | undefined
    unit: 'points' | 'percent'
    better: 'higher' | 'lower'
  }
}

// Each measure is a row: baseline, then the picked setup with its change.
// A change shows an arrow, the size and a word, so colour is never the only signal.
function Measures<T>({
  measures,
  base,
  own,
  ctx,
  caption,
  hideEmpty = false,
  missing,
}: {
  measures: Measure<T>[]
  base: T | null
  own: T | null
  ctx: Ctx
  caption: string
  hideEmpty?: boolean
  missing?: string
}) {
  const rows = measures.flatMap((measure): TableRow[] => {
    const was = base ? measure.get(base) : null
    const now = own ? measure.get(own) : null
    if (hideEmpty && was === null && now === null) return []
    const shown =
      ctx.comparison && measure.delta
        ? change(
            measure.delta.of(ctx.comparison) ?? null,
            measure.delta.unit,
            measure.delta.better,
          )
        : null
    return [
      {
        key: measure.label,
        cells: [
          <>
            {measure.label}
            {measure.sub && <span className="exp-sub">{measure.sub}</span>}
          </>,
          cell(was, missing),
          ...(ctx.candidate
            ? [
                <span key="own">
                  {cell(now, missing)}
                  {shown && (
                    <>
                      {' '}
                      <span className={`exp-delta exp-delta-${shown.tone}`}>
                        <span aria-hidden="true">{shown.arrow}</span>{' '}
                        {shown.text}
                        {shown.word === 'no change' ? '' : `, ${shown.word}`}
                      </span>
                    </>
                  )}
                </span>,
              ]
            : []),
        ],
      },
    ]
  })
  return (
    <DataTable
      columns={[
        '',
        ctx.baseline.label,
        ...(ctx.candidate ? [ctx.candidate.label] : []),
      ]}
      subs={['', 'Baseline', ...(ctx.candidate ? [''] : [])]}
      rows={rows}
      caption={caption}
      hideCaption
    />
  )
}

const threeNumbers: Measure<ExperimentResult>[] = [
  {
    label: 'Quality',
    sub: 'Pass rate',
    get: (result) => measured(result.pass_rate?.mean, percent),
    delta: { of: (c) => c.pass_rate_delta, unit: 'points', better: 'higher' },
  },
  {
    label: 'Speed',
    sub: 'Typical reply time',
    get: (result) => measured(result.latency_s?.p50, seconds),
    delta: {
      of: (c) => c.latency_p50_delta_pct,
      unit: 'percent',
      better: 'lower',
    },
  },
  {
    label: 'Slow replies',
    sub: '95th percentile',
    get: (result) => measured(result.latency_s?.p95, seconds),
  },
  {
    label: 'Cost',
    sub: 'Per 100 conversations',
    get: (result) => measured(result.cost_per_100_conversations_usd, dollars),
    delta: { of: (c) => c.cost_delta_pct, unit: 'percent', better: 'lower' },
  },
]

const moreMeasures: Measure<ExperimentResult>[] = [
  {
    label: 'First reply',
    get: (result) => measured(result.latency_s?.first_reply_p50, seconds),
  },
  {
    label: 'Cold start',
    get: (result) => measured(result.cold_start_s, seconds),
    delta: {
      of: (c) => c.cold_start_delta_pct,
      unit: 'percent',
      better: 'lower',
    },
  },
  {
    label: 'Judge score',
    get: ({ judge_score }) => {
      if (!judge_score || judge_score.mean === null) return null
      const shown = score(judge_score)
      return shown.detail ? `${shown.value} (${shown.detail})` : shown.value
    },
  },
  {
    label: 'Tokens per case',
    sub: 'In and out',
    get: ({ tokens }) => {
      const parts = [
        tokens?.input_mean != null ? `${whole(tokens.input_mean)} in` : null,
        tokens?.output_mean != null ? `${whole(tokens.output_mean)} out` : null,
      ].filter((part) => part !== null)
      return parts.length ? parts.join(', ') : null
    },
  },
  {
    label: 'Lowest to highest run',
    get: ({ pass_rate }) =>
      range(pass_rate?.min ?? null, pass_rate?.max ?? null),
  },
  {
    label: 'Pass rate of each run',
    get: ({ pass_rate }) => perRunLabel(pass_rate?.per_repeat),
  },
  {
    label: 'Runs',
    get: ({ repeats, case_count }) =>
      `${repeats} runs, ${case_count} cases each`,
  },
]

const setupFacts: Measure<ExperimentConfig>[] = [
  {
    label: 'Model',
    get: (config) =>
      config.model ? <code className="model-code">{config.model}</code> : null,
  },
  {
    label: 'Router',
    get: (config) => (config.router ? routerLabel(config.router) : 'Not used'),
  },
  { label: 'Thinking effort', get: (config) => config.reasoning_effort },
  {
    label: 'Instructions version',
    get: (config) => config.instructions_version,
  },
  {
    label: 'Tools',
    get: (config) => (config.tools.length ? config.tools.join(', ') : 'None'),
  },
  {
    label: 'Snapshots',
    get: ({ snapshots }) =>
      typeof snapshots === 'boolean' ? (snapshots ? 'On' : 'Off') : null,
  },
  {
    label: 'Idle timeout',
    get: (config) => measured(config.idle_timeout_minutes, minutes),
  },
]

const firstReason = (comparison: Comparison | null | undefined) =>
  comparison?.reasons[0] ?? null

function AllSetups({ ctx }: { ctx: Ctx }) {
  const { report } = ctx
  return (
    <section className="exp-all">
      <h2>All setups</h2>
      <DataTable
        columns={[
          'Setup',
          'Pass rate',
          'Median',
          'Slow replies (p95)',
          'Cost per 100',
          'Verdict',
        ]}
        caption="Every setup in this report"
        hideCaption
        rows={report.configs.map((config) => {
          const result = resultFor(report, config.id)
          const comparison = comparisonFor(report, config.id)
          const reason = firstReason(comparison)
          return {
            key: config.id,
            cells: [
              <Fragment key="setup">
                {config.label}
                {config.id === report.baseline_config_id && (
                  <span className="exp-sub">Baseline</span>
                )}
              </Fragment>,
              cell(measured(result?.pass_rate?.mean, percent)),
              cell(measured(result?.latency_s?.p50, seconds)),
              cell(measured(result?.latency_s?.p95, seconds)),
              cell(measured(result?.cost_per_100_conversations_usd, dollars)),
              config.id === report.baseline_config_id ? (
                <Missing key="verdict" text="The baseline has no verdict" />
              ) : comparison ? (
                <Fragment key="verdict">
                  <VerdictChip verdict={comparison.verdict} />
                  {reason && <span className="exp-sub">{reason}</span>}
                </Fragment>
              ) : (
                <Missing key="verdict" text="No verdict in this report" />
              ),
            ],
          }
        })}
      />
    </section>
  )
}

function SetupChart({
  report,
  selectedId,
}: {
  report: ExperimentReport
  selectedId: string
}) {
  const points = chartPoints(report)
  if (points.length < 3) return null
  return (
    <section>
      <h2>Quality and speed</h2>
      <ExperimentChart
        points={points}
        baselineId={report.baseline_config_id}
        selectedId={selectedId}
      />
    </section>
  )
}
function Failures({ ctx }: { ctx: Ctx }) {
  const rows = [
    { config: ctx.baseline, result: ctx.base },
    ...(ctx.candidate ? [{ config: ctx.candidate, result: ctx.own }] : []),
  ].flatMap(({ config, result }) =>
    groupFailures(result?.failed_cases ?? []).map((group): TableRow => ({
      key: `${config.id}/${group.category}/${group.case_id}`,
      cells: [
        config.label,
        <Fragment key="case">
          <code className="model-code">{group.case_id}</code>
          <span className="exp-sub">
            {categoryTitles[group.category] ?? group.category}
          </span>
        </Fragment>,
        group.repeats.length ? (
          group.repeats.join(', ')
        ) : (
          <Missing key="repeats" text="Not reported" />
        ),
        group.reasons.length ? (
          group.reasons.join(' ')
        ) : (
          <Missing key="reasons" text="Not reported" />
        ),
      ],
    })),
  )
  return (
    <section>
      <h2>Failed cases</h2>
      {rows.length ? (
        <DataTable
          columns={['Setup', 'Case', 'Runs that failed', 'Why']}
          rows={rows}
          caption="Cases that failed in at least one run"
          hideCaption
        />
      ) : (
        <p className="exp-quiet">This report lists no failed cases.</p>
      )}
    </section>
  )
}

function RouterPicks({ ctx }: { ctx: Ctx }) {
  const sides = [
    { config: ctx.baseline, result: ctx.base },
    ...(ctx.candidate ? [{ config: ctx.candidate, result: ctx.own }] : []),
  ].filter(({ result }) => routerRows(result?.router_picks ?? null).length)
  if (!sides.length) return null
  return (
    <section>
      <h2>Models the router picked</h2>
      {sides.map(({ config, result }) => (
        <DataTable
          key={config.id}
          columns={['Model', 'Cases', 'Share']}
          caption={config.label}
          rows={routerRows(result?.router_picks ?? null).map((row) => ({
            key: row.model,
            cells: [
              <code key="m" className="model-code">
                {row.model}
              </code>,
              whole(row.count),
              percent(row.share),
            ],
          }))}
        />
      ))}
    </section>
  )
}

// What the numbers cannot show, and the rules behind a verdict, in one place.
function LimitsAndMethod({ report }: { report: ExperimentReport }) {
  const rules = limitRows(report.thresholds)
  return (
    <details className="configuration-guide exp-limits">
      <summary>Limits and method</summary>
      <h3>What this report does not show</h3>
      {report.limits.length ? (
        <ul>
          {report.limits.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : (
        <p>This report lists no limits. That does not mean there are none.</p>
      )}
      {rules.length > 0 && (
        <>
          <h3>How the verdict is decided</h3>
          <dl className="exp-rules">
            {rules.map((rule) => (
              <div key={rule.label}>
                <dt>{rule.label}</dt>
                <dd>{rule.value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </details>
  )
}

function HowToRun() {
  return (
    <section>
      <h2>How to run an experiment</h2>
      <ul className="exp-steps">
        <li>
          An experiment runs several setups of an agent on the same test cases,
          then compares each one with a baseline.
        </li>
        <li>
          Preview the plan and its cost offline with{' '}
          <code>
            python evaluations/experiments.py plan {'<experiment file>'}
          </code>
          . Nothing is sent.
        </li>
        <li>
          A live run costs money and needs approval. The steps are in{' '}
          <code>docs/experiments.md</code>.
        </li>
      </ul>
    </section>
  )
}

function About({ report }: { report: ExperimentReport }) {
  const prices = priceSummary(report.price_table)
  return (
    <section className="exp-about">
      <h2>About this report</h2>
      <p>
        {modeMeanings[report.mode]} Test set: <code>{report.dataset.id}</code>,
        with {report.dataset.case_count} cases.
      </p>
      {report.notes.length > 0 && (
        <ul>
          {report.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      {prices.length > 0 && <p>{prices.join('. ')}.</p>}
      {report.sources.length > 0 && (
        <>
          <h3>Where the numbers came from</h3>
          <ul>
            {report.sources.map((source) => (
              <li key={`${source.kind}/${source.ref}`}>
                {source.kind && `${source.kind}: `}
                {source.ref}
                {source.note && ` \u2013 ${source.note}`}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  )
}

function Report({
  report,
  candidate,
  failuresFirst = false,
}: {
  report: ExperimentReport
  candidate: ExperimentConfig | null
  // Show the failed cases beside the answer instead of under Details.
  failuresFirst?: boolean
}) {
  const baseline =
    report.configs.find((config) => config.id === report.baseline_config_id) ??
    report.configs[0]
  const shown = candidate ?? baseline
  const ctx: Ctx = {
    report,
    baseline,
    candidate,
    base: resultFor(report, baseline.id),
    own: candidate ? resultFor(report, candidate.id) : null,
    comparison: candidate ? comparisonFor(report, candidate.id) : null,
  }
  const { base, own, comparison } = ctx
  const runs = (base ?? own)?.repeats ?? 0
  const cases = report.dataset.case_count
  const kinds = categoryNames(report).map(
    (name): Measure<ExperimentResult> => ({
      label: categoryTitles[name] ?? name,
      sub: isSafetyCategory(name, report.thresholds?.safety_categories)
        ? 'Safety check'
        : undefined,
      get: (result) => measured(result.category_pass_rates[name], percent),
      delta: {
        of: (c) =>
          categoryDelta(
            c,
            name,
            own?.category_pass_rates[name] ?? null,
            base?.category_pass_rates[name] ?? null,
          ),
        unit: 'points',
        better: 'higher',
      },
    }),
  )
  const reasons = comparison?.reasons ?? []
  return (
    <>
      <section className="exp-answer" aria-labelledby="exp-headline">
        <h2 id="exp-headline" className="exp-headline">
          {headline(
            shown.label,
            comparison,
            own ?? base,
            candidate ? baseline.label : undefined,
          )}
        </h2>
        <div className="exp-verdict">
          {comparison ? (
            <VerdictChip verdict={comparison.verdict} />
          ) : (
            <span className="exp-quiet-inline">
              {candidate
                ? 'No verdict in this report.'
                : 'Only one setup, so nothing to compare.'}
            </span>
          )}
          {reasons[0] && <span>{reasons[0]}</span>}
        </div>
        {reasons.length > 1 && (
          <ul className="exp-reasons">
            {reasons.slice(1).map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        )}
        <p className="exp-provenance">
          {modeWords[report.mode]}
          {` \u00b7 ${cases} ${cases === 1 ? 'test case' : 'test cases'}`}
          {runs > 0 && ` \u00b7 ${runs} ${runs === 1 ? 'run' : 'runs'} each`}
          {` \u00b7 ${dateLabel(report.created_at)}`}
        </p>
        {isSampleReport(report.experiment_id) && (
          <p className="exp-notice">
            Made-up sample data. These numbers do not describe a real run.
          </p>
        )}
        <Measures
          measures={threeNumbers}
          base={base}
          own={own}
          ctx={ctx}
          caption={`Quality, speed and cost for ${shown.label}`}
        />
      </section>
      {report.configs.length > 2 && <AllSetups ctx={ctx} />}
      {failuresFirst && <Failures ctx={ctx} />}
      <LimitsAndMethod report={report} />
      <details className="exp-details">
        <summary>Details</summary>
        <div className="exp-details-body">
          <SetupChart report={report} selectedId={shown.id} />
          <section>
            <h2>More measurements</h2>
            <Measures
              measures={moreMeasures}
              base={base}
              own={own}
              ctx={ctx}
              caption="More measurements"
              hideEmpty
            />
          </section>
          {kinds.length > 0 && (
            <section>
              <h2>Kinds of case</h2>
              <Measures
                measures={kinds}
                base={base}
                own={own}
                ctx={ctx}
                caption="Pass rate for each kind of case"
                hideEmpty
              />
            </section>
          )}
          {!failuresFirst && <Failures ctx={ctx} />}
          <RouterPicks ctx={ctx} />
          <section>
            <h2>How the setups differ</h2>
            <Measures
              measures={setupFacts}
              base={baseline}
              own={candidate}
              ctx={ctx}
              caption="Settings of each setup"
              missing="Not reported"
              hideEmpty
            />
          </section>
          <About report={report} />
          <HowToRun />
        </div>
      </details>
    </>
  )
}

// A report from a run in this Lab, shown with the same parts as a committed report.
export function LabRunReport({ report }: { report: ExperimentReport }) {
  const candidates = report.configs.filter(
    (config) => config.id !== report.baseline_config_id,
  )
  const candidate =
    candidates.find((config) => comparisonFor(report, config.id)) ??
    candidates[0] ??
    null
  return <Report report={report} candidate={candidate} failuresFirst />
}

export function ExperimentsView({
  list,
  requestedReport = '',
  requestedAgent = '',
  agentLabels = {},
}: {
  list: ReportList
  requestedReport?: string
  requestedAgent?: string
  // Display names for agent slugs; a slug with no name is shown as it is.
  agentLabels?: Record<string, string>
}) {
  const reportId = useId()
  const setupId = useId()
  const agentId = useId()
  const [pickedAgent, setPickedAgent] = useState(requestedAgent)
  const agents = reportAgents(list.reports ?? [])
  const agent = agents.includes(pickedAgent) ? pickedAgent : ''
  const experiments = useExperiments(list, requestedReport, agent)
  const { reports, visible, listError, selectedId, report, reportError } =
    experiments
  const [pickedSetup, setPickedSetup] = useState('')
  const candidates =
    report?.configs.filter(
      (config) => config.id !== report.baseline_config_id,
    ) ?? []
  const candidate =
    candidates.find((config) => config.id === pickedSetup) ??
    candidates.find((config) => report && comparisonFor(report, config.id)) ??
    candidates[0] ??
    null
  const problem = listError || reportError
  const announcement = problem
    ? ''
    : !reports || (reports.length > 0 && !report)
      ? 'Loading reports'
      : report
        ? `Showing ${report.title}`
        : 'No reports yet'
  return (
    <main className="secondary-view experiments-view">
      <div className="section-heading">
        <h1>Evaluate</h1>
        <p>
          Compare agent setups on quality, speed and cost, using saved test
          runs.
        </p>
      </div>
      <p role="status" className="visually-hidden">
        {announcement}
      </p>
      {listError ? null : !reports ? (
        <p className="exp-quiet">Loading reports&hellip;</p>
      ) : !reports.length ? (
        <p className="exp-quiet">
          No reports yet. They appear here once they are added to the Lab image.
        </p>
      ) : agents.length > 1 || visible.length > 1 || candidates.length > 1 ? (
        <div className="exp-controls">
          {agents.length > 1 && (
            <label htmlFor={agentId}>
              Agent
              <select
                id={agentId}
                aria-label="Agent"
                value={agent}
                onChange={(event) => setPickedAgent(event.target.value)}
              >
                <option value="">All agents</option>
                {agents.map((slug) => (
                  <option key={slug} value={slug}>
                    {agentLabels[slug] ?? slug}
                  </option>
                ))}
              </select>
            </label>
          )}
          {visible.length > 1 && (
            <label htmlFor={reportId}>
              Report
              <select
                id={reportId}
                value={selectedId}
                onChange={(event) => experiments.select(event.target.value)}
              >
                {visible.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title} ({dateLabel(item.created_at)})
                  </option>
                ))}
              </select>
            </label>
          )}
          {candidates.length > 1 && (
            <label htmlFor={setupId}>
              Setup to compare
              <select
                id={setupId}
                value={candidate?.id ?? ''}
                onChange={(event) => setPickedSetup(event.target.value)}
              >
                {candidates.map((config) => (
                  <option key={config.id} value={config.id}>
                    {config.label}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      ) : null}
      {problem ? (
        <div role="alert" className="exp-problem">
          <p>{problem}</p>
          <button
            type="button"
            className="exp-retry"
            onClick={experiments.retry}
          >
            Try again
          </button>
        </div>
      ) : report ? (
        <Report report={report} candidate={candidate} />
      ) : (
        !!reports?.length && (
          <p className="exp-quiet">Loading the report&hellip;</p>
        )
      )}
    </main>
  )
}
