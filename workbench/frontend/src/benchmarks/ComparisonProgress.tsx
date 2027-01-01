import { useEffect, useRef, useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import {
  problemText,
  stopComparison,
  useEvaluateComparison,
  useEvaluateRun,
} from '../evaluate-client'
import {
  comparisonSelection,
  isFinal,
  progressSentence,
  repeatCount,
  stateWords,
  usd,
} from '../evaluate'
import { agentDisplayName, suiteDisplayName } from '../agent-names'

export type ComparisonOpen = { picked: string[]; baseline: string }

// One Benchmark over several targets, followed until every target has run. It then opens in Compare on the
// baseline chosen at start.
export function ComparisonProgress({
  comparisonId,
  onBack,
  onOpenCompare,
}: {
  comparisonId: string
  onBack: () => void
  onOpenCompare: (selection: ComparisonOpen) => void
}) {
  const { comparison, error, retry } = useEvaluateComparison(comparisonId)
  const current = comparison?.targets.find(
    (target) =>
      target.runId && (target.state === 'queued' || target.state === 'running'),
  )
  const { run } = useEvaluateRun(current?.runId ?? null)
  const [stopping, setStopping] = useState(false)
  const [stopError, setStopError] = useState('')
  const live = !!comparison && !isFinal(comparison.state)
  const selection = comparison ? comparisonSelection(comparison) : null
  const titleRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    titleRef.current?.focus({ preventScroll: true })
  }, [comparisonId])

  const stop = () => {
    setStopping(true)
    setStopError('')
    void stopComparison(comparisonId)
      .then(retry)
      .catch((problem) =>
        setStopError(problemText(problem, 'The comparison did not stop.')),
      )
      .finally(() => setStopping(false))
  }

  return (
    <section className="eval-run" aria-labelledby="eval-comparison-title">
      <button type="button" className="eval-back" onClick={onBack}>
        <ArrowLeft size={14} aria-hidden="true" />
        Back to Run
      </button>
      <h2 id="eval-comparison-title" ref={titleRef} tabIndex={-1}>
        {comparison
          ? `Comparison of ${comparison.targets.length} targets`
          : 'Comparison'}
      </h2>
      {!comparison && !error && (
        <p className="eval-hint" role="status">
          Loading the comparison&hellip;
        </p>
      )}
      {error && (
        <p role="alert">
          {error}{' '}
          <button type="button" className="ev-button" onClick={retry}>
            Try again
          </button>
        </p>
      )}
      {comparison && (
        <>
          <p className="eval-run-meta">
            <span>{stateWords[comparison.state]}</span>
            {comparison.testSetLabel && (
              <span>{suiteDisplayName(comparison.testSetLabel)}</span>
            )}
            <span>Benchmark · {repeatCount(comparison.repeats)}</span>
            {comparison.spentUsd !== null && (
              <span>
                Spent about {usd(comparison.spentUsd)}
                {comparison.capUsd !== null &&
                  ` of the ${usd(comparison.capUsd)} cap`}
              </span>
            )}
          </p>
          <p className="eval-hint">
            The targets run one after another on the same questions, so each one
            becomes an ordinary saved run. The cap covers all of them.
          </p>
          <ol className="eval-comparison-targets" aria-live="polite">
            {comparison.targets.map((target) => (
              <li key={target.agent}>
                <span className="eval-comparison-name" title={target.agent}>
                  {agentDisplayName(target.label || target.agent)}
                  {target.agent === comparison.baseline && (
                    <span className="eval-comparison-baseline">Baseline</span>
                  )}
                </span>
                <span className="eval-comparison-state">
                  {target.state
                    ? target === current && run
                      ? progressSentence(run)
                      : stateWords[target.state]
                    : live
                      ? 'Waiting for the target before it'
                      : 'Not run'}
                </span>
              </li>
            ))}
          </ol>
          {live && (
            <button
              type="button"
              className="eval-secondary"
              onClick={stop}
              disabled={stopping}
            >
              {stopping ? 'Stopping…' : 'Stop the comparison'}
            </button>
          )}
          {stopError && <p role="alert">{stopError}</p>}
          {!live && (
            <div className="eval-comparison-done">
              {comparison.stopNote && <p>{comparison.stopNote}</p>}
              {comparison.error && <p role="alert">{comparison.error}</p>}
              {selection ? (
                <>
                  {selection.picked.length < comparison.targets.length && (
                    <p className="eval-hint">
                      Only the targets that finished open in Compare.
                    </p>
                  )}
                  <button
                    type="button"
                    className="eval-primary"
                    onClick={() => onOpenCompare(selection)}
                  >
                    Open in Compare
                  </button>
                </>
              ) : (
                <p className="eval-hint">
                  Compare needs at least two targets that finished. Their saved
                  runs are still listed under Runs in this Lab.
                </p>
              )}
            </div>
          )}
        </>
      )}
    </section>
  )
}
