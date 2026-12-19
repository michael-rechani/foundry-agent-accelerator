import { useId, useState, type ReactNode } from 'react'
import { CircleAlert, CircleCheck, CircleDashed } from 'lucide-react'
import {
  CostChart,
  QualityChart,
  SpeedChart,
  TradeoffChart,
} from './ExperimentCharts'
import { useExperiments } from './experiments-client'
import {
  NOT_LISTED,
  NOT_MEASURED,
  categoryDelta,
  categoryNames,
  categoryTitles,
  change,
  chartRows,
  comparisonFor,
  dateLabel,
  dollars,
  failedCaseCount,
  groupFailures,
  isSafetyCategory,
  limitRows,
  minutes,
  modeMeanings,
  percent,
  perRunLabel,
  priceSummary,
  range,
  resultFor,
  routerRows,
  routerLabel,
  score,
  seconds,
  verdictLabels,
  verdictMeanings,
  whole,
  type Comparison,
  type ExperimentConfig,
  type ExperimentReport,
  type ExperimentResult,
  type Verdict,
} from './experiments'

const NOT_REPORTED = 'Not reported'

const verdictIcons = {
  ok: CircleCheck,
  regression: CircleAlert,
  inconclusive: CircleDashed,
}

function VerdictBadge({ verdict }: { verdict: Verdict }) {
  const Icon = verdictIcons[verdict]
  return (
    <span className={`exp-verdict exp-verdict-${verdict}`}>
      <Icon size={14} />
      {verdictLabels[verdict]}
    </span>
  )
}

const Missing = ({ text = NOT_MEASURED }: { text?: string }) => (
  <span className="exp-missing">{text}</span>
)

// A change from the baseline: an arrow, the size, and a word. Colour only adds to these.
function Delta({
  value,
  unit,
  better,
}: {
  value: number | null
  unit: 'points' | 'percent'
  better: 'higher' | 'lower'
}) {
  const shown = change(value, unit, better)
  if (!shown)
    return <span className="exp-delta exp-missing">Change not measured</span>
  return (
    <span className={`exp-delta exp-delta-${shown.tone}`}>
      <span aria-hidden="true">{shown.arrow}</span> {shown.text}
      {shown.word === 'no change' ? '' : `, ${shown.word}`}
    </span>
  )
}

type Column = {
  config: ExperimentConfig
  result: ExperimentResult | null
  comparison: Comparison | null
  baseline: boolean
}

function Stack({ children }: { children: ReactNode }) {
  return <div className="exp-stack">{children}</div>
}

const sub = (text: string) => <span className="exp-sub">{text}</span>

const tableRows: {
  key: string
  label: string
  cell: (column: Column) => ReactNode
}[] = [
  {
    key: 'verdict',
    label: 'Verdict',
    cell: ({ baseline, comparison }) =>
      baseline ? (
        <span className="exp-baseline-tag">Baseline</span>
      ) : comparison ? (
        <VerdictBadge verdict={comparison.verdict} />
      ) : (
        <Missing text="No verdict" />
      ),
  },
  {
    key: 'model',
    label: 'Model',
    cell: ({ config }) => (
      <Stack>
        <code className="model-code">{config.model || NOT_REPORTED}</code>
        {config.router && sub(`Router: ${routerLabel(config.router)}`)}
      </Stack>
    ),
  },
  {
    key: 'pass-rate',
    label: 'Pass rate',
    cell: ({ result, comparison, baseline }) => {
      const rate = result?.pass_rate
      if (!rate || rate.mean === null) return <Missing />
      const spread = range(rate.min, rate.max)
      const perRun = perRunLabel(rate.per_repeat)
      return (
        <Stack>
          <strong>{percent(rate.mean)}</strong>
          {spread && sub(`Lowest to highest run: ${spread}`)}
          {perRun && sub(`Each run: ${perRun}`)}
          {!baseline && (
            <Delta
              value={comparison?.pass_rate_delta ?? null}
              unit="points"
              better="higher"
            />
          )}
        </Stack>
      )
    },
  },
  {
    key: 'judge',
    label: 'Judge score',
    cell: ({ result }) => {
      const judge = score(result?.judge_score ?? null)
      return judge.detail ? (
        <Stack>
          <strong>{judge.value}</strong>
          {sub(judge.detail)}
        </Stack>
      ) : judge.value === NOT_MEASURED ? (
        <Missing />
      ) : (
        <strong>{judge.value}</strong>
      )
    },
  },
  {
    key: 'p50',
    label: 'Typical reply time (p50)',
    cell: ({ result, comparison, baseline }) => {
      const value = result?.latency_s?.p50 ?? null
      if (value === null) return <Missing />
      return (
        <Stack>
          <strong>{seconds(value)}</strong>
          {!baseline && (
            <Delta
              value={comparison?.latency_p50_delta_pct ?? null}
              unit="percent"
              better="lower"
            />
          )}
        </Stack>
      )
    },
  },
  {
    key: 'p95',
    label: 'Slow replies (p95)',
    cell: ({ result }) =>
      result?.latency_s?.p95 == null ? (
        <Missing />
      ) : (
        seconds(result.latency_s.p95)
      ),
  },
  {
    key: 'first-reply',
    label: 'First reply (p50)',
    cell: ({ result }) =>
      result?.latency_s?.first_reply_p50 == null ? (
        <Missing />
      ) : (
        seconds(result.latency_s.first_reply_p50)
      ),
  },
  {
    key: 'cold-start',
    label: 'Cold start',
    cell: ({ result, comparison, baseline }) => {
      const value = result?.cold_start_s ?? null
      if (value === null) return <Missing />
      return (
        <Stack>
          <strong>{seconds(value)}</strong>
          {!baseline && comparison?.cold_start_delta_pct !== undefined && (
            <Delta
              value={comparison?.cold_start_delta_pct ?? null}
              unit="percent"
              better="lower"
            />
          )}
        </Stack>
      )
    },
  },
  {
    key: 'cost',
    label: 'Cost per 100 conversations',
    cell: ({ result, comparison, baseline }) => {
      const value = result?.cost_per_100_conversations_usd ?? null
      if (value === null) return <Missing />
      return (
        <Stack>
          <strong>{dollars(value)}</strong>
          {!baseline && (
            <Delta
              value={comparison?.cost_delta_pct ?? null}
              unit="percent"
              better="lower"
            />
          )}
        </Stack>
      )
    },
  },
  {
    key: 'tokens',
    label: 'Tokens per reply',
    cell: ({ result }) => {
      const tokens = result?.tokens
      if (
        !tokens ||
        (tokens.input_mean === null && tokens.output_mean === null)
      )
        return <Missing />
      return `${whole(tokens.input_mean)} in, ${whole(tokens.output_mean)} out`
    },
  },
  {
    key: 'runs',
    label: 'Runs',
    cell: ({ result }) =>
      result ? (
        `${result.repeats} ${result.repeats === 1 ? 'run' : 'runs'} of ${result.case_count} cases`
      ) : (
        <Missing />
      ),
  },
  {
    key: 'failed',
    label: 'Cases that failed',
    cell: ({ result }) => {
      const failed = failedCaseCount(result)
      if (!result) return <Missing />
      return failed === null ? (
        <Missing text={NOT_LISTED} />
      ) : (
        `${failed} of ${result.case_count}`
      )
    },
  },
]

function columnsFor(report: ExperimentReport): Column[] {
  return report.configs.map((config) => ({
    config,
    result: resultFor(report, config.id),
    comparison: comparisonFor(report, config.id),
    baseline: config.id === report.baseline_config_id,
  }))
}

function Verdicts({ columns }: { columns: Column[] }) {
  const id = useId()
  const baseline = columns.find((column) => column.baseline)
  return (
    <section aria-labelledby={`${id}-heading`}>
      <h2 className="request-heading" id={`${id}-heading`}>
        What changed compared with the baseline
      </h2>
      <p className="table-note">
        The baseline is <strong>{baseline?.config.label}</strong>. Each verdict
        compares one config with it.
      </p>
      <ul className="exp-verdicts">
        {columns
          .filter((column) => !column.baseline)
          .map(({ config, comparison }) => (
            <li
              key={config.id}
              className={`exp-verdict-card exp-card-${comparison?.verdict ?? 'none'}`}
            >
              <div className="exp-verdict-head">
                <h3>{config.label}</h3>
                {comparison ? (
                  <VerdictBadge verdict={comparison.verdict} />
                ) : (
                  <Missing text="No verdict" />
                )}
              </div>
              {comparison ? (
                <>
                  <p className="exp-verdict-meaning">
                    {verdictMeanings[comparison.verdict]}
                  </p>
                  <ul className="exp-changes">
                    <li>
                      Pass rate:{' '}
                      <Delta
                        value={comparison.pass_rate_delta}
                        unit="points"
                        better="higher"
                      />
                    </li>
                    <li>
                      Typical reply time:{' '}
                      <Delta
                        value={comparison.latency_p50_delta_pct}
                        unit="percent"
                        better="lower"
                      />
                    </li>
                    <li>
                      Cost:{' '}
                      <Delta
                        value={comparison.cost_delta_pct}
                        unit="percent"
                        better="lower"
                      />
                    </li>
                  </ul>
                  {comparison.reasons.length ? (
                    <ul
                      className="exp-reasons"
                      aria-label={`Why: ${config.label}`}
                    >
                      {comparison.reasons.map((reason, index) => (
                        <li key={index}>{reason}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="table-note">The report gives no reasons.</p>
                  )}
                </>
              ) : (
                <p className="table-note">
                  The report has no verdict for this config.
                </p>
              )}
            </li>
          ))}
      </ul>
      {columns.length === 1 && (
        <p className="table-note">This report has only the baseline.</p>
      )}
    </section>
  )
}

function Statements({
  heading,
  lead,
  items,
  empty,
  tone,
}: {
  heading: string
  lead: string
  items: string[]
  empty: string
  tone: 'notes' | 'limits'
}) {
  const id = useId()
  return (
    <section
      className={`exp-statements exp-${tone}`}
      aria-labelledby={`${id}-heading`}
    >
      <h2 className="request-heading" id={`${id}-heading`}>
        {heading}
      </h2>
      <p className="table-note">{lead}</p>
      {items.length ? (
        <ul>
          {items.map((item, index) => (
            <li key={index}>{item}</li>
          ))}
        </ul>
      ) : (
        <p className="table-note">{empty}</p>
      )}
    </section>
  )
}

function ComparisonTable({ columns }: { columns: Column[] }) {
  const id = useId()
  return (
    <section aria-labelledby={`${id}-heading`}>
      <h2 className="request-heading" id={`${id}-heading`}>
        Side by side
      </h2>
      <p className="table-note">
        The baseline column is shaded. Arrows show the change from the baseline,
        and the words say if it is better or worse.
      </p>
      <div className="request-table-wrap">
        <table
          className="request-table exp-table"
          aria-labelledby={`${id}-heading`}
        >
          <thead>
            <tr>
              <th scope="col">
                <span className="visually-hidden">Measure</span>
              </th>
              {columns.map(({ config, baseline }) => (
                <th
                  key={config.id}
                  scope="col"
                  className={baseline ? 'exp-baseline-col' : undefined}
                >
                  <span className="exp-col-name">{config.label}</span>
                  {baseline && (
                    <span className="exp-baseline-tag">Baseline</span>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {tableRows.map((row) => (
              <tr key={row.key}>
                <th scope="row">{row.label}</th>
                {columns.map((column) => (
                  <td
                    key={column.config.id}
                    className={column.baseline ? 'exp-baseline-col' : undefined}
                  >
                    {row.cell(column)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="table-note">
        {NOT_MEASURED} means the run did not record this value. It does not mean
        zero.
      </p>
    </section>
  )
}

function Charts({ report }: { report: ExperimentReport }) {
  const id = useId()
  const rows = chartRows(report)
  return (
    <section aria-labelledby={`${id}-heading`}>
      <h2 className="request-heading" id={`${id}-heading`}>
        Charts
      </h2>
      <p className="table-note">
        Blue is the baseline (a diamond in the dot charts). Green is OK, red is
        a regression and amber is inconclusive. Every value is also written next
        to its row.
      </p>
      <div className="exp-charts">
        <figure className="exp-figure">
          <figcaption>
            <h3>Quality, cost and speed together</h3>
            <p>
              Up is better quality, left is cheaper, a bigger circle is slower.
            </p>
          </figcaption>
          <TradeoffChart rows={rows} />
        </figure>
        <figure className="exp-figure">
          <figcaption>
            <h3>Pass rate</h3>
            <p>
              The dot is the average. The line runs from the lowest to the
              highest run.
            </p>
          </figcaption>
          <QualityChart rows={rows} />
        </figure>
        <figure className="exp-figure">
          <figcaption>
            <h3>Cost per 100 conversations</h3>
            <p>Shorter is cheaper.</p>
          </figcaption>
          <CostChart rows={rows} />
        </figure>
        <figure className="exp-figure">
          <figcaption>
            <h3>Reply time</h3>
            <p>
              The bar is the typical reply. The line reaches the slow replies.
            </p>
          </figcaption>
          <SpeedChart rows={rows} />
        </figure>
      </div>
    </section>
  )
}

function Categories({
  report,
  columns,
}: {
  report: ExperimentReport
  columns: Column[]
}) {
  const id = useId()
  const names = categoryNames(report)
  const baseline = columns.find((column) => column.baseline)
  return (
    <section aria-labelledby={`${id}-heading`}>
      <h2 className="request-heading" id={`${id}-heading`}>
        Pass rate by kind of case
      </h2>
      <p className="table-note">
        Safety checks are marked. A drop there matters more than the overall
        number.
      </p>
      {names.length ? (
        <div className="request-table-wrap">
          <table
            className="request-table exp-table"
            aria-labelledby={`${id}-heading`}
          >
            <thead>
              <tr>
                <th scope="col">Kind of case</th>
                {columns.map(({ config, baseline: isBaseline }) => (
                  <th
                    key={config.id}
                    scope="col"
                    className={isBaseline ? 'exp-baseline-col' : undefined}
                  >
                    {config.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {names.map((name) => {
                const base = baseline?.result?.category_pass_rates[name] ?? null
                return (
                  <tr key={name}>
                    <th scope="row">
                      <Stack>
                        <span>{categoryTitles[name] ?? name}</span>
                        <span className="exp-sub">
                          <code className="model-code">{name}</code>
                          {report.dataset.categories[name] !== undefined &&
                            ` \u00b7 ${report.dataset.categories[name]} cases`}
                        </span>
                        {isSafetyCategory(
                          name,
                          report.thresholds?.safety_categories,
                        ) && (
                          <span className="exp-safety-tag">Safety check</span>
                        )}
                      </Stack>
                    </th>
                    {columns.map((column) => {
                      const rate =
                        column.result?.category_pass_rates[name] ?? null
                      const shift = column.baseline
                        ? null
                        : categoryDelta(column.comparison, name, rate, base)
                      return (
                        <td
                          key={column.config.id}
                          className={
                            column.baseline ? 'exp-baseline-col' : undefined
                          }
                        >
                          {rate === null ? (
                            <Missing />
                          ) : (
                            <Stack>
                              <strong>{percent(rate)}</strong>
                              {shift !== null && (
                                <Delta
                                  value={shift}
                                  unit="points"
                                  better="higher"
                                />
                              )}
                            </Stack>
                          )}
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="no-data">This report has no categories.</p>
      )}
    </section>
  )
}

function FailedCases({ report }: { report: ExperimentReport }) {
  const id = useId()
  const names = categoryNames(report)
  const firstWithFailures = report.configs.find(
    (config) => (failedCaseCount(resultFor(report, config.id)) ?? 0) > 0,
  )
  const [configId, setConfigId] = useState(
    (firstWithFailures ?? report.configs[0]).id,
  )
  const [category, setCategory] = useState('')
  const config =
    report.configs.find((item) => item.id === configId) ?? report.configs[0]
  const result = resultFor(report, config.id)
  const listed = failedCaseCount(result)
  const groups = result ? groupFailures(result.failed_cases, category) : []
  return (
    <section aria-labelledby={`${id}-heading`}>
      <h2 className="request-heading" id={`${id}-heading`}>
        Failed cases
      </h2>
      <p className="table-note">
        Pick a config to see the cases it got wrong and why.
      </p>
      <div className="exp-controls">
        <label>
          Config
          <select
            value={config.id}
            onChange={(event) => setConfigId(event.target.value)}
          >
            {report.configs.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Kind of case
          <select
            value={category}
            onChange={(event) => setCategory(event.target.value)}
          >
            <option value="">All kinds</option>
            {names.map((name) => (
              <option key={name} value={name}>
                {categoryTitles[name] ?? name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div role="status" className="exp-failed-summary">
        {!result
          ? 'This config has no results.'
          : listed === null
            ? 'The report does not list the failed cases for this config.'
            : `${listed} of ${result.case_count} cases failed in at least one run.`}
      </div>
      {groups.length ? (
        <div className="request-table-wrap">
          <table
            className="request-table exp-table exp-failed-table"
            aria-labelledby={`${id}-heading`}
          >
            <thead>
              <tr>
                <th scope="col">Case</th>
                <th scope="col">Kind of case</th>
                <th scope="col">Failed in run</th>
                <th scope="col">Why</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((group) => (
                <tr key={`${group.category}/${group.case_id}`}>
                  <th scope="row">
                    <code className="model-code">{group.case_id}</code>
                  </th>
                  <td>
                    {categoryTitles[group.category] ?? group.category}
                    {isSafetyCategory(
                      group.category,
                      report.thresholds?.safety_categories,
                    ) && <span className="exp-safety-tag">Safety check</span>}
                  </td>
                  <td className="model-numeric">
                    {group.repeats.length ? (
                      group.repeats.join(', ')
                    ) : (
                      <Missing text="Not recorded" />
                    )}
                  </td>
                  <td>
                    {group.reasons.length ? (
                      group.reasons.map((reason, index) => (
                        <p key={index} className="exp-reason">
                          {reason}
                        </p>
                      ))
                    ) : (
                      <Missing text="No reason given" />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        result &&
        listed !== null && (
          <p className="no-data">
            {category
              ? 'No failed cases of this kind.'
              : 'No cases failed for this config.'}
          </p>
        )
      )}
    </section>
  )
}

function RouterPicks({ report }: { report: ExperimentReport }) {
  const id = useId()
  const routed = report.configs.filter(
    (config) =>
      config.router !== null ||
      resultFor(report, config.id)?.router_picks != null,
  )
  return (
    <section aria-labelledby={`${id}-heading`}>
      <h2 className="request-heading" id={`${id}-heading`}>
        Which model the router picked
      </h2>
      <p className="table-note">
        For configs that use the model router: how often it sent a case to each
        model.
      </p>
      {routed.length ? (
        <div className="exp-router">
          {routed.map((config) => {
            const rows = routerRows(
              resultFor(report, config.id)?.router_picks ?? null,
            )
            return (
              <div key={config.id} className="exp-router-block">
                <h3>{config.label}</h3>
                {rows.length ? (
                  <div className="request-table-wrap">
                    <table
                      className="request-table exp-table"
                      aria-label={`Router picks: ${config.label}`}
                    >
                      <thead>
                        <tr>
                          <th scope="col">Model</th>
                          <th scope="col">Picks</th>
                          <th scope="col">Share</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((row) => (
                          <tr key={row.model}>
                            <th scope="row">
                              <code className="model-code">{row.model}</code>
                            </th>
                            <td className="model-numeric">
                              {whole(row.count)}
                            </td>
                            <td className="exp-share">
                              <svg
                                className="exp-share-bar"
                                viewBox="0 0 100 8"
                                preserveAspectRatio="none"
                                aria-hidden="true"
                              >
                                <rect
                                  className="exp-share-track"
                                  x={0}
                                  y={0}
                                  width={100}
                                  height={8}
                                />
                                <rect
                                  className="exp-share-fill"
                                  x={0}
                                  y={0}
                                  width={row.share * 100}
                                  height={8}
                                />
                              </svg>
                              <span className="model-numeric">
                                {percent(row.share)}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="table-note">
                    The report does not record the router&apos;s picks for this
                    config.
                  </p>
                )}
              </div>
            )
          })}
        </div>
      ) : (
        <p className="no-data">No config in this report used a router.</p>
      )}
    </section>
  )
}

function Settings({ report }: { report: ExperimentReport }) {
  const id = useId()
  const text = (value: string | null) =>
    value ? (
      <code className="model-code">{value}</code>
    ) : (
      <Missing text={NOT_REPORTED} />
    )
  return (
    <section aria-labelledby={`${id}-heading`}>
      <h2 className="request-heading" id={`${id}-heading`}>
        How each config was set up
      </h2>
      <div className="request-table-wrap">
        <table
          className="request-table exp-table"
          aria-labelledby={`${id}-heading`}
        >
          <thead>
            <tr>
              <th scope="col">Config</th>
              <th scope="col">Agent</th>
              <th scope="col">Model</th>
              <th scope="col">Router</th>
              <th scope="col">Reasoning effort</th>
              <th scope="col">Instructions</th>
              <th scope="col">Tools</th>
              <th scope="col">Snapshots</th>
              <th scope="col">Idle timeout</th>
            </tr>
          </thead>
          <tbody>
            {report.configs.map((config) => (
              <tr key={config.id}>
                <th scope="row">{config.label}</th>
                <td>{text(config.agent)}</td>
                <td>{text(config.model)}</td>
                <td>
                  {config.router ? (
                    routerLabel(config.router)
                  ) : (
                    <span className="model-muted">No router</span>
                  )}
                </td>
                <td>
                  {config.reasoning_effort ?? <Missing text={NOT_REPORTED} />}
                </td>
                <td>{text(config.instructions_version)}</td>
                <td>
                  {config.tools.length ? (
                    config.tools.join(', ')
                  ) : (
                    <span className="model-muted">None</span>
                  )}
                </td>
                <td>
                  {config.snapshots === null ? (
                    <Missing text={NOT_REPORTED} />
                  ) : config.snapshots ? (
                    'On'
                  ) : (
                    'Off'
                  )}
                </td>
                <td>
                  {config.idle_timeout_minutes === null ? (
                    <Missing text={NOT_REPORTED} />
                  ) : (
                    minutes(config.idle_timeout_minutes)
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

// What the verdicts were based on. Each part appears only when the report has it.
function Basis({ report }: { report: ExperimentReport }) {
  const id = useId()
  const limits = limitRows(report.thresholds)
  const prices = priceSummary(report.price_table)
  if (!limits.length && !prices.length && !report.sources.length) return null
  return (
    <section aria-labelledby={`${id}-heading`} className="exp-basis">
      <h2 className="request-heading" id={`${id}-heading`}>
        What the verdicts are based on
      </h2>
      <div className="exp-basis-grid">
        {limits.length > 0 && (
          <div className="exp-statements">
            <h3>Limits for a verdict</h3>
            <p className="table-note">
              A config is marked as a regression when it goes past one of these,
              compared with the baseline.
            </p>
            <dl className="exp-limit-list">
              {limits.map((row) => (
                <div key={row.label}>
                  <dt>{row.label}</dt>
                  <dd>{row.value}</dd>
                </div>
              ))}
            </dl>
          </div>
        )}
        {prices.length > 0 && (
          <div className="exp-statements">
            <h3>Prices used for cost</h3>
            <p className="table-note">List prices, not your contract rates.</p>
            <ul>
              {prices.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}
        {report.sources.length > 0 && (
          <div className="exp-statements">
            <h3>Sources</h3>
            <p className="table-note">Where the numbers were taken from.</p>
            <ul>
              {report.sources.map((source, index) => (
                <li key={index}>
                  {source.kind && <strong>{source.kind}: </strong>}
                  <code className="model-code">{source.ref}</code>
                  {source.note && ` \u2013 ${source.note}`}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  )
}

function HowToRead() {
  return (
    <details className="configuration-guide exp-help">
      <summary>How to read this page</summary>
      <dl>
        <div>
          <dt>Baseline</dt>
          <dd>The setup the others are compared with.</dd>
        </div>
        <div>
          <dt>Pass rate</dt>
          <dd>
            The share of test cases a config got right, averaged over the runs.
            The range runs from the lowest to the highest run.
          </dd>
        </div>
        <div>
          <dt>p50 and p95</dt>
          <dd>
            p50 is a typical reply time. p95 is a slow one: 95 in 100 replies
            were faster.
          </dd>
        </div>
        <div>
          <dt>Cost per 100 conversations</dt>
          <dd>
            An estimate from token counts and list prices. It is not a bill.
          </dd>
        </div>
        <div>
          <dt>Judge score</dt>
          <dd>
            A score from a model that grades the answers. Read it with care.
          </dd>
        </div>
        <div>
          <dt>Verdicts</dt>
          <dd>
            OK: {verdictMeanings.ok} Regression: {verdictMeanings.regression}{' '}
            Inconclusive: {verdictMeanings.inconclusive}
          </dd>
        </div>
        <div>
          <dt>{NOT_MEASURED}</dt>
          <dd>The run did not record the value. It does not mean zero.</dd>
        </div>
      </dl>
    </details>
  )
}

function Report({ report }: { report: ExperimentReport }) {
  const columns = columnsFor(report)
  return (
    <>
      <dl className="exp-meta">
        <div>
          <dt>Run</dt>
          <dd>{dateLabel(report.created_at)}</dd>
        </div>
        <div>
          <dt>Where the numbers come from</dt>
          <dd>{modeMeanings[report.mode]}</dd>
        </div>
        <div>
          <dt>Test cases</dt>
          <dd>
            {report.dataset.case_count} cases in{' '}
            <code className="model-code">{report.dataset.id}</code>
          </dd>
        </div>
      </dl>
      <Verdicts columns={columns} />
      <div className="exp-statement-grid">
        <Statements
          heading="Notes"
          lead="About how this report was made."
          items={report.notes}
          empty="This report has no notes."
          tone="notes"
        />
        <Statements
          heading="Limits"
          lead="What these numbers cannot tell you. Read this before you trust a verdict."
          items={report.limits}
          empty="This report lists no limits. That does not mean there are none."
          tone="limits"
        />
      </div>
      <ComparisonTable columns={columns} />
      <Basis report={report} />
      <Charts report={report} />
      <Categories report={report} columns={columns} />
      <FailedCases key={report.experiment_id} report={report} />
      <RouterPicks report={report} />
      <Settings report={report} />
    </>
  )
}

export function ExperimentsView({ preview }: { preview: boolean }) {
  const pickerId = useId()
  const experiments = useExperiments(true, preview)
  const { reports, listError, selectedId, report, reportError } = experiments
  return (
    <main className="secondary-view experiments-view">
      <div className="section-heading">
        <h1>Experiments</h1>
        <p>
          Compare saved test runs side by side: quality, speed and cost, with a
          plain verdict for each setup.{' '}
          {preview
            ? 'Preview mode opens on a sample report with made-up data.'
            : 'These reports are read-only files bundled with this Lab.'}{' '}
          This page never calls Azure or runs a test.
        </p>
      </div>
      <HowToRead />
      {listError ? (
        <div role="alert" className="exp-problem">
          <p>{listError}</p>
          <button
            type="button"
            className="exp-retry"
            onClick={experiments.retry}
          >
            Try again
          </button>
        </div>
      ) : !reports ? (
        <p role="status" className="no-data">
          Loading reports…
        </p>
      ) : !reports.length ? (
        <div className="metrics-empty">
          <h2>No reports yet</h2>
          <span>Reports appear here when they are added to the Lab image.</span>
        </div>
      ) : (
        <>
          <div className="exp-controls">
            <label htmlFor={pickerId}>
              Report
              <select
                id={pickerId}
                value={selectedId}
                onChange={(event) => experiments.select(event.target.value)}
              >
                {reports.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.title} ({dateLabel(item.created_at)})
                  </option>
                ))}
              </select>
            </label>
          </div>
          {reportError ? (
            <div role="alert" className="exp-problem">
              <p>{reportError}</p>
              <button
                type="button"
                className="exp-retry"
                onClick={experiments.retry}
              >
                Try again
              </button>
            </div>
          ) : report ? (
            <Report report={report} />
          ) : (
            <p role="status" className="no-data">
              Loading the report…
            </p>
          )}
        </>
      )}
    </main>
  )
}
