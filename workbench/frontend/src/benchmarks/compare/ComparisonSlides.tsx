// Presenter slides for a comparison: the verdicts that open it and, with three or four runs, every run's numbers.
import type { ReactNode } from 'react'
import { metricStatusLabels } from '../../evaluate-report/report-export'
import type { ComparisonPresentation } from '../benchmark-evidence'
import { HeatCell } from '../HeatCell'
import { VerdictBadge } from './parts'
import './compare.css'

type Side = ComparisonPresentation['baseline']

const metricOf = (side: Side, key: string) =>
  side.metrics.find((metric) => metric.key === key)

// The opening slide: each compared run's verdict, then the sample size and what the caller adds.
export function VerdictSummary({
  view,
  children,
}: {
  view: ComparisonPresentation
  children: ReactNode
}) {
  return (
    <>
      <ul
        className="presenter-verdicts"
        aria-label="Verdict for each compared run"
      >
        {view.runs.map((run) => (
          <li key={run.name}>
            <VerdictBadge verdict={run.verdict.key} label={run.verdict.label} />
            <div>
              <p>
                {view.runs.length > 1 &&
                  (run.verdict.key === 'inconclusive' ||
                    run.verdict.key === 'ok') && <strong>{run.name}. </strong>}
                {run.verdict.key === 'inconclusive'
                  ? run.next
                  : run.verdict.key === 'ok'
                    ? run.verdict.meaning
                    : run.headline}
              </p>
            </div>
          </li>
        ))}
      </ul>
      <p>{view.sample}</p>
      {children}
      {view.notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
    </>
  )
}

export function ComparisonSlides({
  view,
  slide,
  onImprove,
}: {
  view: ComparisonPresentation
  slide: number
  onImprove: () => void
}) {
  const { baseline, runs } = view
  const sides: Side[] = [baseline, ...runs]
  if (slide === 0)
    return (
      <VerdictSummary view={view}>
        <p>
          {view.evidence}. The results apply to the tested cases and conditions,
          not to production readiness.
        </p>
      </VerdictSummary>
    )
  if (slide === 1) {
    const outcomes = [
      ...new Map(
        sides.flatMap((side) =>
          side.outcomes
            .filter((row) => row.count > 0)
            .map((row) => [row.key, row] as const),
        ),
      ).values(),
    ]
    return (
      <>
        <RunTable caption="Every run in this comparison" sides={sides}>
          <tr>
            <th scope="row">Verdict</th>
            <td>Baseline</td>
            {runs.map((run) => (
              <td key={run.name}>
                <VerdictBadge
                  verdict={run.verdict.key}
                  label={run.verdict.label}
                />
              </td>
            ))}
          </tr>
          {['pass_rate', 'latency_p50', 'latency_p95', 'cost_per_100'].map(
            (key) => (
              <tr key={key}>
                <th scope="row">{metricOf(baseline, key)?.label}</th>
                {sides.map((side) => {
                  const metric = metricOf(side, key)
                  return (
                    <td key={side.name}>
                      <strong>{metric?.value ?? 'Unavailable'}</strong>
                      {metric && (
                        <span>{metricStatusLabels[metric.status]}</span>
                      )}
                      {key === 'cost_per_100' && (
                        <span>Original: {side.original_price_basis}</span>
                      )}
                      {key === 'pass_rate' && side.pass_rate.inconclusive && (
                        <span>Too many errors to interpret the pass rate.</span>
                      )}
                    </td>
                  )
                })}
              </tr>
            ),
          )}
          {outcomes.map((outcome) => (
            <tr key={outcome.key} className="presenter-outcome">
              <th scope="row">
                {outcome.label}
                {!outcome.in_pass_rate && <span>Not in the pass rate</span>}
              </th>
              {sides.map((side) => (
                <td key={side.name}>
                  {side.outcomes.find((row) => row.key === outcome.key)
                    ?.count ?? 'Unavailable'}
                </td>
              ))}
            </tr>
          ))}
        </RunTable>
        <p>
          {view.sample} Pass rate reflects configured checks, not correctness in
          production. Cost uses list prices, not a bill.
        </p>
      </>
    )
  }
  if (slide === 2)
    return view.measured ? (
      <>
        <RunTable
          caption="Change from the baseline run"
          sides={runs}
          className="presenter-runs-change"
        >
          {(
            [
              ['pass_rate', 'Pass rate'],
              ['latency_p50', 'Typical reply time'],
              ['cost_per_100', 'Cost per 100 conversations'],
            ] as const
          ).map(([key, label]) => (
            <tr key={key}>
              <th scope="row">{label}</th>
              {runs.map((run) => {
                const metric = metricOf(run, key)
                return (
                  <td key={run.name}>
                    <strong>{metric?.change ?? 'Unavailable'}</strong>
                    {metric?.change && (
                      <span>{metricStatusLabels[metric.status]}</span>
                    )}
                    {key === 'cost_per_100' && (
                      <span>{run.cost_comparison}</span>
                    )}
                  </td>
                )
              })}
            </tr>
          ))}
          <tr>
            <th scope="row">How sure</th>
            {runs.map((run) => (
              <td key={run.name}>
                <span>{run.paired}</span>
              </td>
            ))}
          </tr>
        </RunTable>
        <p>{view.sample}</p>
      </>
    ) : (
      <p>Measured comparison evidence is unavailable.</p>
    )
  if (slide === 3) {
    const kinds = [
      ...new Set(sides.flatMap((side) => side.kinds.map((row) => row.title))),
    ]
    return kinds.length ? (
      <RunTable
        caption={view.measured ? 'Measured where available' : 'Not assessed'}
        sides={sides}
        head="Kind of check"
      >
        {kinds.map((title) => (
          <tr key={title}>
            <th scope="row">{title}</th>
            {sides.map((side) => (
              <HeatCell
                key={side.name}
                rate={
                  side.kinds.find((row) => row.title === title)?.rate ?? null
                }
              />
            ))}
          </tr>
        ))}
      </RunTable>
    ) : (
      <p>Per-category rates were not available in this report.</p>
    )
  }
  return (
    <>
      {view.measured ? (
        <ul>
          {runs.map((run) => (
            <li key={run.name}>{run.next}</li>
          ))}
        </ul>
      ) : (
        <p>
          Collect measured evidence before using these results to recommend
          changes.
        </p>
      )}
      <button className="eval-secondary" onClick={onImprove}>
        Exit and open Improve
      </button>
    </>
  )
}

function RunTable({
  caption,
  sides,
  head = 'Measure',
  className = '',
  children,
}: {
  caption: string
  sides: Side[]
  head?: string
  className?: string
  children: ReactNode
}) {
  return (
    <table className={`presenter-table presenter-runs ${className}`}>
      <caption>{caption}</caption>
      <thead>
        <tr>
          <th scope="col">{head}</th>
          {sides.map((side) => (
            <th scope="col" key={side.name}>
              {side.name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  )
}
