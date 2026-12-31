import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { metricStatusLabels } from '../evaluate-report/report-export'
import {
  comparisonPresentationFor,
  presentationFor,
  type BenchmarkEvidence,
} from './benchmark-evidence'
import { ComparisonSlides, VerdictSummary } from './compare/ComparisonSlides'
import { HeatCell } from './HeatCell'

const slides = [
  'Overview',
  'Scorecard',
  'Comparison',
  'Pass rate by kind of check',
  'Next step',
]

function Overview({
  view,
}: {
  view: NonNullable<ReturnType<typeof presentationFor>>
}) {
  return (
    <>
      <p className="presenter-lede">What was tested</p>
      <ul>
        {view.method.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <p>
        {view.evidence}.{' '}
        {view.quickCheck
          ? 'Use this as a first look, not a release decision.'
          : 'The results apply to the tested cases and conditions, not to production readiness.'}
      </p>
    </>
  )
}

export function BenchmarkPresenter({
  evidence,
  onExit,
  onImprove,
}: {
  evidence: BenchmarkEvidence | null
  onExit: () => void
  onImprove: () => void
}) {
  const [slide, setSlide] = useState(0)
  const heading = useRef<HTMLHeadingElement>(null)
  const view = evidence && presentationFor(evidence)
  const comparison = evidence && comparisonPresentationFor(evidence)
  // With one compared run only the opening slide changes. The others keep the one-setup view.
  const runs = comparison && comparison.runs.length > 1 ? comparison : null
  const count = view ? slides.length : 1
  const move = (offset: number) =>
    setSlide((value) => Math.min(count - 1, Math.max(0, value + offset)))

  useEffect(() => {
    const previousTitle = document.title
    document.title = 'Benchmark briefing · Foundry Agent Lab'
    return () => {
      document.title = previousTitle
    }
  }, [])

  useEffect(() => {
    heading.current?.parentElement?.scrollTo({ top: 0 })
    heading.current?.focus()
  }, [slide])

  const onKeyDown = useEffectEvent((event: KeyboardEvent) => {
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    if (event.key === 'Escape') onExit()
    else if (event.key === 'ArrowLeft') move(-1)
    else if (event.key === 'ArrowRight') move(1)
    else return
    event.preventDefault()
  })

  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => onKeyDown(event)
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [])

  return (
    <main className="benchmark-presenter">
      <header className="presenter-header">
        <p>
          Benchmark briefing <span>Names and identifiers hidden</span>
        </p>
        <button className="eval-secondary" onClick={onExit}>
          Exit presenter view
        </button>
      </header>
      <section
        className={`presenter-slide${runs || (comparison && slide === 0) ? ' presenter-multi' : ''}`}
        aria-labelledby="presenter-heading"
      >
        <p className="presenter-kicker">
          {view?.quickCheck ? 'Quick Check · Indicative' : 'Benchmark evidence'}
          {view?.origin && ` · ${view.origin}`}
        </p>
        <h1 id="presenter-heading" tabIndex={-1} ref={heading}>
          {!view
            ? 'No result to present'
            : comparison && slide === 0
              ? comparison.headline
              : slides[slide]}
        </h1>
        {!view ? (
          <p>
            Exit presenter view and open a finished run or recorded scorecard.
          </p>
        ) : runs ? (
          <ComparisonSlides view={runs} slide={slide} onImprove={onImprove} />
        ) : slide === 0 ? (
          comparison ? (
            <VerdictSummary view={comparison}>
              <Overview view={view} />
            </VerdictSummary>
          ) : (
            <Overview view={view} />
          )
        ) : slide === 1 ? (
          <>
            <dl className="presenter-metrics">
              {view.metrics.map((metric) => (
                <div key={metric.key}>
                  <dt>{metric.label}</dt>
                  <dd>{metric.value}</dd>
                  <dd>{metricStatusLabels[metric.status]}</dd>
                </div>
              ))}
            </dl>
            <p>
              {view.pass.summary}.{' '}
              {view.pass.inconclusive &&
                'Too many errors to interpret the pass rate.'}
            </p>
            {!!view.outcomes.length && (
              <p>
                {view.outcomes
                  .map(({ label, count }) => `${label}: ${count}`)
                  .join(' · ')}
              </p>
            )}
            <p>
              Pass rate reflects configured checks, not correctness in
              production. Cost uses list prices, not a bill.
            </p>
            {comparison && (
              <p>
                Original price lists: baseline{' '}
                {comparison.baseline.original_price_basis}; compared run{' '}
                {comparison.runs[0].original_price_basis}.
              </p>
            )}
          </>
        ) : slide === 2 ? (
          view.compared && view.measured ? (
            <table className="presenter-table">
              <caption>Change from the baseline</caption>
              <thead>
                <tr>
                  <th scope="col">Metric</th>
                  <th scope="col">Change</th>
                  <th scope="col">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {view.metrics
                  .filter(({ key }) => key !== 'latency_p95')
                  .map((metric) => (
                    <tr key={metric.key}>
                      <th scope="row">{metric.label}</th>
                      <td>
                        {metric.change ?? 'Unavailable'}
                        {comparison && metric.key === 'cost_per_100' && (
                          <p>{comparison.runs[0].cost_comparison}</p>
                        )}
                      </td>
                      <td>
                        {metric.change
                          ? metricStatusLabels[metric.status]
                          : 'Unavailable'}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          ) : (
            <p>
              {view.compared
                ? 'Measured comparison evidence is unavailable.'
                : 'This report covers one setup. A comparison needs a baseline tested under the same conditions.'}
            </p>
          )
        ) : slide === 3 ? (
          view.heatmap.length ? (
            <table className="presenter-table">
              <caption>
                {view.measured ? 'Measured where available' : 'Not assessed'}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Kind of check</th>
                  <th scope="col">
                    {view.compared ? 'This run' : 'Tested setup'}
                  </th>
                  {view.compared && <th scope="col">Baseline</th>}
                </tr>
              </thead>
              <tbody>
                {view.heatmap.map((kind, index) => (
                  <tr key={index}>
                    <th scope="row">{kind.title}</th>
                    <HeatCell rate={kind.rate} />
                    {view.compared && <HeatCell rate={kind.reference} />}
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p>Per-category rates were not available in this report.</p>
          )
        ) : (
          <>
            <p>
              {view.measured
                ? 'Review the evidence behind the results before deciding what to change or retest.'
                : 'Collect measured evidence before using these results to recommend changes.'}
            </p>
            <button className="eval-secondary" onClick={onImprove}>
              Exit and open Improve
            </button>
          </>
        )}
      </section>
      {view && (
        <footer className="presenter-footer" aria-label="Slide controls">
          <button
            className="eval-secondary"
            disabled={slide === 0}
            onClick={() => move(-1)}
          >
            Previous slide
          </button>
          <p aria-live="polite">
            Slide {slide + 1} of {count} <span>Use ← and → to navigate</span>
          </p>
          <button
            className="eval-secondary"
            disabled={slide === count - 1}
            onClick={() => move(1)}
          >
            Next slide
          </button>
        </footer>
      )}
    </main>
  )
}
