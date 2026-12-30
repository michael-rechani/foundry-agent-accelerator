import { Pencil } from 'lucide-react'
import { viewHashes } from '../navigation'

export type SummaryTarget = { id: string; label: string; baseline: boolean }

// What Configure set up, shown on the Run step above the cost and Start. Changes happen in Configure.
export function RunSummary({
  loading,
  targets,
  questions,
  runType,
  note,
  problem,
  onRetry,
}: {
  loading: boolean
  targets: SummaryTarget[]
  questions: string
  runType: string
  note: string
  problem: string
  // When the problem is a failed read, it can be tried again here.
  onRetry?: () => void
}) {
  return (
    <section
      className="eval-step eval-summary"
      aria-labelledby="eval-step-summary"
    >
      <h2 id="eval-step-summary">
        <span className="eval-number" aria-hidden="true">
          1
        </span>
        What will run
      </h2>
      {loading ? (
        <p className="exp-quiet" role="status">
          Loading your configuration&hellip;
        </p>
      ) : (
        <dl className="eval-summary-list">
          <div>
            <dt>{targets.length > 1 ? 'Targets' : 'Target'}</dt>
            <dd>
              {!targets.length ? (
                'None chosen'
              ) : targets.length === 1 ? (
                targets[0].label
              ) : (
                <ul>
                  {targets.map((target) => (
                    <li key={target.id}>
                      {target.label}
                      {target.baseline && (
                        <span className="eval-comparison-baseline">
                          Baseline
                        </span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </dd>
          </div>
          <div>
            <dt>Questions</dt>
            <dd>{questions || 'None chosen'}</dd>
          </div>
          <div>
            <dt>How it runs</dt>
            <dd>{runType}</dd>
          </div>
        </dl>
      )}
      {note && <p className="eval-hint">{note}</p>}
      {problem &&
        (onRetry ? (
          <p className="eval-hint eval-hint-bad" role="alert">
            {problem}{' '}
            <button type="button" className="ev-button" onClick={onRetry}>
              Try again
            </button>
          </p>
        ) : (
          <p className="eval-hint eval-hint-bad" role="status">
            {problem}
          </p>
        ))}
      <a className="eval-edit-configuration" href={viewHashes.configure}>
        <Pencil size={14} aria-hidden="true" />
        Edit configuration
      </a>
    </section>
  )
}
