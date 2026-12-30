// The pieces of one attempt's evidence, shared by the heatmap's case drawer and Compare.
import { checkLabels } from '../experiments'
import type { Kept } from './kept-text'
import type { HeatmapCell, HeatmapOutcome, ReportOrigin } from './report-model'
import './failure-heatmap.css'

const symbols: Record<HeatmapOutcome, string> = {
  passed: '✓',
  failed_check: '×',
  blocked_content_filter: '■',
  unanswered: '○',
  error_timeout: 'T',
  error_incomplete: 'I',
  error_unreachable: 'U',
  not_checked: '–',
}

export function Mark({ outcome }: { outcome: HeatmapOutcome }) {
  return (
    <span className={`ev-heat-mark ev-heat-${outcome}`} aria-hidden="true">
      {symbols[outcome]}
    </span>
  )
}

export function CaseChecks({ cell }: { cell: HeatmapCell }) {
  const { outcome, measurement } = cell
  return (
    <>
      {cell.reason && <p className="ev-heat-reason">{cell.reason}</p>}
      {measurement?.checks ? (
        <ul className="ev-heat-checks">
          {measurement.checks.map((item) => (
            <li key={item.check}>
              <Mark outcome={item.passed ? 'passed' : 'failed_check'} />{' '}
              {checkLabels[item.check]}:{' '}
              {item.passed ? 'passed' : 'did not pass'}
            </li>
          ))}
        </ul>
      ) : (
        <p className="ev-quiet">
          {outcome === 'passed'
            ? 'Passed the recorded checks. Individual check results were not recorded.'
            : 'Individual check results were not recorded.'}
        </p>
      )}
      {measurement?.output_limited && (
        <p>The reply reached the output limit.</p>
      )}
    </>
  )
}

export function KeptCaseText({
  caseId,
  repeat,
  kept,
  onDelete,
  onRetry,
}: {
  caseId: string
  repeat: number | null
  kept: Kept
  onDelete: () => void
  onRetry: () => void
}) {
  if (kept.state === 'loading')
    return <p className="ev-quiet">Loading your kept text…</p>
  if (kept.state === 'error')
    return (
      <p className="ev-quiet">
        Your kept text did not load.{' '}
        <button type="button" className="ev-button" onClick={onRetry}>
          Try again
        </button>
      </p>
    )
  if (kept.state === 'deleted')
    return <p className="ev-quiet">You deleted the kept text for this run.</p>
  if (kept.state === 'gone')
    return (
      <p className="ev-quiet">
        Text not available. Kept text is shown only to the person who ran the
        check, and is dropped when it expires, is deleted or the Lab restarts.
      </p>
    )
  // With repeats, each cell is one attempt: match its repeat as well as its case.
  const found = kept.text.cases.find(
    (item) => item.caseId === caseId && item.repeat === (repeat ?? 1),
  )
  const until = new Date(kept.text.expiresAt).toLocaleString()
  return (
    <>
      {found ? (
        <dl className="ev-heat-evidence">
          <dt>Question</dt>
          <dd>{found.question ?? 'No question text was kept'}</dd>
          <dt>Answer</dt>
          <dd>{found.answer ?? 'No answer came back'}</dd>
        </dl>
      ) : (
        <p className="ev-quiet">No text was kept for this case.</p>
      )}
      <p className="ev-quiet ev-heat-kept-note">
        Only you can see this text. It is kept in memory until {until} and is
        never saved, exported or shown in presentations.
      </p>
      {kept.removal === 'failed' && (
        <p role="alert" className="ev-quiet">
          The Lab did not confirm the deletion, so the text may still be kept.
          Try again.
        </p>
      )}
      <button
        type="button"
        className="ev-button"
        aria-disabled={kept.removal === 'pending'}
        onClick={onDelete}
      >
        {kept.removal === 'pending' ? 'Deleting…' : 'Delete kept text'}
      </button>
    </>
  )
}

// Text a reference report was published with. A Lab run's report never has any.
export function RecordedCaseText({
  cell,
  origin,
}: {
  cell: HeatmapCell
  origin: ReportOrigin | null
}) {
  const text =
    origin === 'reference' ? cell.measurement?.recordedText : undefined
  return text ? (
    <dl className="ev-heat-evidence">
      <dt>Question</dt>
      <dd>{text.question ?? 'Question text not in this report'}</dd>
      <dt>Answer</dt>
      <dd>{text.answer ?? 'Answer text not in this report'}</dd>
    </dl>
  ) : (
    <p className="ev-quiet">
      {origin === 'lab'
        ? 'Text not stored for privacy'
        : 'Question and answer text are not in this report.'}
    </p>
  )
}
