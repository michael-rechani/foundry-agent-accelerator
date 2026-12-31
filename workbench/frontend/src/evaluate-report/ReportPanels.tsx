import type { ReactNode } from 'react'
import { ExperimentChart } from '../ExperimentChart'
import {
  NOT_MEASURED,
  bootstrapRows,
  chartPoints,
  change,
  comparisonFor,
  dollars,
  evidenceMeanings,
  limitRows,
  minutes,
  modeMeanings,
  percent,
  perRunLabel,
  priceSummary,
  provenanceRows,
  range,
  resultFor,
  routerLabel,
  score,
  seconds,
  whole,
  type ExperimentConfig,
  type Comparison,
  type ExperimentReport,
  type ExperimentResult,
} from '../experiments'
import { BarList } from './charts'
import {
  isExternal,
  qualityStatusWords,
  qualitySpendText,
  scoreText,
  type EvaluatorScore,
  type RunQuality,
} from '../quality-scores'
import {
  readinessFor,
  readinessLabels,
  setupRows,
  type KindRow,
  type SetupRow,
  type Subject,
} from './report-model'

const Missing = () => <span className="ev-missing">{NOT_MEASURED}</span>
const value = (text: string | null | undefined): ReactNode =>
  text == null || text === NOT_MEASURED ? <Missing /> : text

function Panel({
  title,
  hint,
  open = false,
  children,
}: {
  title: string
  hint?: string
  open?: boolean
  children: ReactNode
}) {
  return (
    <details className="ev-panel" open={open}>
      <summary>
        <span className="ev-panel-title">{title}</span>
        {hint && <span className="ev-panel-hint">{hint}</span>}
      </summary>
      <div className="ev-panel-body">{children}</div>
    </details>
  )
}

function Grid({
  caption,
  columns,
  rows,
}: {
  caption: string
  columns: string[]
  rows: { key: string; cells: ReactNode[] }[]
}) {
  return (
    <div className="ev-table-wrap">
      <table className="ev-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            {columns.map((name, index) => (
              <th key={name} scope="col" className={index ? 'ev-num' : ''}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key}>
              {row.cells.map((cell, index) =>
                index === 0 ? (
                  <th key={index} scope="row">
                    {cell}
                  </th>
                ) : (
                  <td key={index} className="ev-num">
                    {cell}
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

const changeText = (
  delta: number | null | undefined,
  unit: 'points' | 'percent',
) => (delta == null ? null : (change(delta, unit, 'higher')?.text ?? null))

// The reference setup and this one side by side, for anyone who wants the full comparison.
function CompareWithReference({
  report,
  subject,
  kinds,
}: {
  report: ExperimentReport
  subject: Subject
  kinds: KindRow[]
}) {
  const { reference, setup, referenceResult: ref, result: own } = subject
  const comparison = subject.comparison!
  const pairs: {
    label: string
    pick: (result: ExperimentResult) => string | null
    delta: string | null
  }[] = [
    {
      label: 'Pass rate',
      pick: (result) => percent(result.pass_rate?.mean ?? null),
      delta: changeText(comparison.pass_rate_delta, 'points'),
    },
    {
      label: 'Typical reply',
      pick: (result) => seconds(result.latency_s?.p50 ?? null),
      delta: changeText(comparison.latency_p50_delta_pct, 'percent'),
    },
    {
      label: 'Slow replies',
      pick: (result) => seconds(result.latency_s?.p95 ?? null),
      delta: null,
    },
    {
      label: 'Estimated cost per 100 conversations',
      pick: (result) => dollars(result.cost_per_100_conversations_usd),
      delta: changeText(comparison.cost_delta_pct, 'percent'),
    },
    ...kinds.map((kind) => ({
      label: `${kind.title} pass rate`,
      pick: (result: ExperimentResult) =>
        percent(result.category_pass_rates[kind.name] ?? null),
      delta: kind.delta,
    })),
  ]
  const others = report.configs.length > 2
  const points = chartPoints(report)
  const setups = setupRows(report)
  const setupBars = [
    {
      key: 'pass',
      title: 'Pass rate',
      pick: (row: SetupRow) => row.passRate,
      text: (value: number | null) => percent(value),
      max: 1,
    },
    {
      key: 'typical',
      title: 'Typical reply',
      pick: (row: SetupRow) => row.typical,
      text: (value: number | null) => seconds(value),
    },
    {
      key: 'cost',
      title: 'Estimated cost per 100 conversations',
      pick: (row: SetupRow) => row.cost,
      text: (value: number | null) => dollars(value),
    },
  ]
  return (
    <Panel
      title="Compare with the reference setup"
      hint={`${setup.label} against ${reference.label}`}
    >
      <div className="ev-setup-charts">
        {setupBars.map((bars) => (
          <div key={bars.key} className="ev-setup-chart">
            <h4>{bars.title}</h4>
            <BarList
              label={`${bars.title} for each setup`}
              max={bars.max}
              items={setups.map((row) => ({
                key: row.id,
                label: row.label,
                detail: row.reference
                  ? 'Reference'
                  : row.id === setup.id
                    ? 'Shown above'
                    : null,
                value: bars.pick(row),
                valueText: bars.text(bars.pick(row)),
                tone: row.id === setup.id ? 'teal' : 'blue',
              }))}
            />
          </div>
        ))}
      </div>
      <Grid
        caption="This setup next to the reference setup"
        columns={['Measure', reference.label, setup.label, 'Difference']}
        rows={pairs.map((pair) => ({
          key: pair.label,
          cells: [
            pair.label,
            ref ? value(pair.pick(ref)) : <Missing key="ref" />,
            own ? value(pair.pick(own)) : <Missing key="own" />,
            pair.delta ?? (
              <span key="delta" className="ev-missing">
                &ndash;
              </span>
            ),
          ],
        }))}
      />
      {others && (
        <>
          <h4>All setups in this report</h4>
          <Grid
            caption="Every setup in this report"
            columns={[
              'Setup',
              'Pass rate',
              'Typical reply',
              'Cost',
              'Readiness',
            ]}
            rows={report.configs.map((config) => {
              const result = resultFor(report, config.id)
              const verdict = comparisonFor(report, config.id)?.verdict
              return {
                key: config.id,
                cells: [
                  config.id === reference.id
                    ? `${config.label} (reference)`
                    : config.label,
                  value(percent(result?.pass_rate?.mean ?? null)),
                  value(seconds(result?.latency_s?.p50 ?? null)),
                  value(
                    dollars(result?.cost_per_100_conversations_usd ?? null),
                  ),
                  config.id === reference.id
                    ? 'Reference'
                    : readinessLabels[
                        readinessFor(verdict, report.evidence_class)
                      ],
                ],
              }
            })}
          />
        </>
      )}
      {points.length >= 3 && (
        <>
          <h4>Quality and speed</h4>
          <ExperimentChart
            points={points}
            baselineId={report.baseline_config_id}
            selectedId={setup.id}
          />
        </>
      )}
    </Panel>
  )
}

const facts: { label: string; get: (c: ExperimentConfig) => ReactNode }[] = [
  {
    label: 'Model',
    get: (c) =>
      c.model ? <code className="model-code">{c.model}</code> : null,
  },
  {
    label: 'Router',
    get: (c) => (c.router ? routerLabel(c.router) : 'Not used'),
  },
  { label: 'Thinking effort', get: (c) => c.reasoning_effort },
  { label: 'Instructions version', get: (c) => c.instructions_version },
  {
    label: 'Tools',
    get: (c) => (c.tools.length ? c.tools.join(', ') : 'None'),
  },
  {
    label: 'Snapshots',
    get: (c) =>
      typeof c.snapshots === 'boolean' ? (c.snapshots ? 'On' : 'Off') : null,
  },
  {
    label: 'Idle timeout',
    get: (c) =>
      c.idle_timeout_minutes == null ? null : minutes(c.idle_timeout_minutes),
  },
]

function measurements(result: ExperimentResult): [string, string | null][] {
  const judge = result.judge_score
  const shown = judge && judge.mean !== null ? score(judge) : null
  const tokens = result.tokens
  const parts = [
    tokens?.input_mean != null ? `${whole(tokens.input_mean)} in` : null,
    tokens?.output_mean != null ? `${whole(tokens.output_mean)} out` : null,
  ].filter((part) => part !== null)
  return [
    [
      'First reply',
      result.latency_s?.first_reply_p50 == null
        ? null
        : seconds(result.latency_s.first_reply_p50),
    ],
    [
      'Cold start',
      result.cold_start_s == null ? null : seconds(result.cold_start_s),
    ],
    [
      'Judge score',
      shown
        ? shown.detail
          ? `${shown.value} (${shown.detail})`
          : shown.value
        : null,
    ],
    ['Tokens per case', parts.length ? parts.join(', ') : null],
    [
      'Lowest to highest repeat',
      range(result.pass_rate?.min ?? null, result.pass_rate?.max ?? null),
    ],
    ['Pass rate of each repeat', perRunLabel(result.pass_rate?.per_repeat)],
  ]
}

function MoreMeasurements({ subject }: { subject: Subject }) {
  const { setup, result } = subject
  const rows = result ? measurements(result) : []
  return (
    <Panel title="More measurements and setup" hint={setup.label}>
      {rows.length > 0 && (
        <dl className="ev-facts">
          {rows.map(([label, text]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>{value(text)}</dd>
            </div>
          ))}
        </dl>
      )}
      <h4>Setup</h4>
      <dl className="ev-facts">
        {facts.map(({ label, get }) => {
          const shown = get(setup)
          return (
            <div key={label}>
              <dt>{label}</dt>
              <dd>
                {shown == null || shown === '' ? (
                  <span className="ev-missing">Not reported</span>
                ) : (
                  shown
                )}
              </dd>
            </div>
          )
        })}
      </dl>
    </Panel>
  )
}

function MethodAndLimits({
  report,
  comparison,
}: {
  report: ExperimentReport
  comparison: Comparison | null
}) {
  const rules = limitRows(report.thresholds)
  const prices = priceSummary(report.price_table)
  const provenance = [
    ...provenanceRows(report.provenance),
    ...bootstrapRows(comparison),
  ]
  return (
    <Panel
      title="Method and limits"
      hint="What this report does not show and how readiness is decided"
    >
      <h4>What this report does not show</h4>
      {report.limits.length ? (
        <ul className="ev-list">
          {report.limits.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : (
        <p>This report lists no limits. That does not mean there are none.</p>
      )}
      {rules.length > 0 && (
        <>
          <h4>How readiness is decided</h4>
          <dl className="ev-facts">
            {rules.map((rule) => (
              <div key={rule.label}>
                <dt>{rule.label}</dt>
                <dd>{rule.value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
      <h4>Where the numbers came from</h4>
      <p>{modeMeanings[report.mode]}</p>
      <p>
        {report.evidence_class
          ? evidenceMeanings[report.evidence_class]
          : 'This report does not say how its numbers were obtained.'}
      </p>
      {provenance.length > 0 && (
        <dl className="ev-facts">
          {provenance.map((fact) => (
            <div key={fact.label}>
              <dt>{fact.label}</dt>
              <dd>{fact.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {report.notes.length > 0 && (
        <ul className="ev-list">
          {report.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      {prices.length > 0 && <p>{prices.join('. ')}.</p>}
      {report.sources.length > 0 && (
        <ul className="ev-list">
          {report.sources.map((source) => (
            <li key={`${source.kind}/${source.ref}`}>
              {source.kind && `${source.kind}: `}
              {source.ref}
              {source.note && ` \u2013 ${source.note}`}
            </li>
          ))}
        </ul>
      )}
      <h4>Run your own evaluation</h4>
      <p>
        Preview the plan and its cost offline with{' '}
        <code>
          python evaluations/experiments.py plan {'<experiment file>'}
        </code>
        . Nothing is sent. A live run costs money and needs approval. The steps
        are in <code>docs/experiments.md</code>.
      </p>
    </Panel>
  )
}

const unique = (items: string[]) => [...new Set(items.filter(Boolean))]

// Evaluator scores for this setup, from Foundry or the user's own code. Advisory: they never change pass/fail or readiness.
function QualityScores({
  scores,
  quality,
}: {
  scores: Record<string, EvaluatorScore>
  quality?: RunQuality
}) {
  const entries = Object.entries(scores)
  const judges = unique(entries.map(([, score]) => score.judgeDeployment))
  const sources = unique(entries.map(([, score]) => score.source))
  const external = sources.some(isExternal)
  const foundry = sources.some((source) => !isExternal(source))
  const kind = !external
    ? 'Foundry evaluators'
    : foundry
      ? 'Foundry and external evaluators'
      : 'external evaluators'
  return (
    <Panel
      title={`Quality (${kind})`}
      hint="Advisory scores; they don't change pass or fail"
      open
    >
      <div className="ev-table-wrap">
        <table className="ev-table ev-quality-table">
          <caption className="visually-hidden">
            Quality scores from {kind}
          </caption>
          <thead>
            <tr>
              <th scope="col">Evaluator</th>
              <th scope="col">Status</th>
              <th scope="col" className="ev-num">
                Score
              </th>
              <th scope="col" className="ev-num">
                Answers scored
              </th>
              <th scope="col">Note</th>
            </tr>
          </thead>
          <tbody>
            {entries.map(([key, score]) => {
              const shown = scoreText(score)
              return (
                <tr key={key}>
                  <th scope="row">
                    {score.label}
                    {isExternal(score.source) && (
                      <span className="ev-quality-source">{score.source}</span>
                    )}
                  </th>
                  <td>{qualityStatusWords[score.status]}</td>
                  <td className="ev-num">
                    {shown ?? (
                      <span className="ev-missing">
                        {score.status === 'measured'
                          ? NOT_MEASURED
                          : 'No score'}
                      </span>
                    )}
                  </td>
                  <td className="ev-num">
                    {score.sent ? `${score.scored} of ${score.sent}` : '–'}
                  </td>
                  <td className="ev-quality-note">{score.reason || '–'}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <dl className="ev-facts">
        {judges.length > 0 && (
          <div>
            <dt>Judge deployment</dt>
            <dd>{judges.join(', ')}</dd>
          </div>
        )}
        {sources.length > 0 && (
          <div>
            <dt>Source</dt>
            <dd>{sources.join(', ')}</dd>
          </div>
        )}
      </dl>
      {quality && (
        <p>{qualitySpendText(quality, (amount) => dollars(amount, 4))}</p>
      )}
      <p className="ev-quiet">
        These scores are advisory. They don&rsquo;t change pass or fail,
        readiness or any verdict. Scores of 1 to 5{external && ' or 0 to 1'} are
        means across the answers scored; pass or fail scores show the share of
        answers that passed.
        {external &&
          ' An evaluator marked External is your own code, not a Foundry evaluator.'}
      </p>
    </Panel>
  )
}

export function ReportPanels({
  report,
  subject,
  kinds,
  quality,
}: {
  report: ExperimentReport
  subject: Subject
  kinds: KindRow[]
  quality?: RunQuality
}) {
  const scores = subject.result?.evaluator_scores
  return (
    <div className="ev-panels">
      {scores && <QualityScores scores={scores} quality={quality} />}
      {subject.comparison && (
        <CompareWithReference report={report} subject={subject} kinds={kinds} />
      )}
      <MoreMeasurements subject={subject} />
      <MethodAndLimits report={report} comparison={subject.comparison} />
    </div>
  )
}
