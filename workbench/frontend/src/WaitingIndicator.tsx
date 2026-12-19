import { ChevronRight, CircleAlert, GitBranch, Route } from 'lucide-react'
import { routingStatusLabel, type RoutingStatus } from './auto-route'
import { waitingHint } from './latency-expectations'
import { useElapsedSeconds } from './use-elapsed-seconds'

export function WaitingIndicator({
  label,
  expects,
  delegates,
  followUp = false,
  activity,
  routing,
  startedAt = null,
}: {
  label?: string
  expects?: string
  // True when the agent hands the work to specialist agents, which takes longer.
  delegates?: boolean
  // True when the chat already has an answer, so the agent session is warm.
  followUp?: boolean
  // Live tool or specialist activity announced over SSE before text arrives.
  activity?: string
  routing?: RoutingStatus
  startedAt?: number | null
}) {
  const elapsed = useElapsedSeconds(startedAt)
  const hint = waitingHint({
    elapsed,
    followUp,
    delegates: !!delegates,
  })
  return (
    <div className="assistant-waiting">
      <div className="assistant-heading">
        <span className="agent-avatar">
          <GitBranch size={16} />
        </span>
        <strong>{label}</strong>
        {routing?.phase === 'routed' && (
          <span
            className={`routing-pill${routing.fallback ? ' is-fallback' : ''}`}
          >
            {routing.fallback ? (
              <CircleAlert size={12} aria-hidden="true" />
            ) : (
              <Route size={12} aria-hidden="true" />
            )}
            <span>{routingStatusLabel(routing)}</span>
          </span>
        )}
      </div>
      <div className="chat-waiting" role="status" aria-live="polite">
        <div className="turn-activity is-working">
          <span className="turn-activity-pulse" aria-hidden="true" />
          <span className="turn-activity-text">
            {activity ?? `${label ?? 'Agent'} is working on your request…`}
          </span>
          <span className="turn-activity-elapsed" aria-hidden="true">
            {elapsed}s
          </span>
        </div>
        {/* Always rendered, with its line height reserved in CSS, so the
            hint appearing does not move the content below it. */}
        <p className="turn-waiting-slow">{hint}</p>
        {(expects || delegates) && (
          <details className="turn-waiting-details">
            <summary>
              <ChevronRight
                className="answer-steps-chevron"
                size={12}
                aria-hidden="true"
              />
              <span>What to expect</span>
            </summary>
            {expects && (
              <p className="chat-waiting-note">
                <strong>You&apos;ll get:</strong> {expects}
              </p>
            )}
            {delegates && (
              <p className="chat-waiting-note">
                <strong>What&apos;s happening:</strong> {label ?? 'This agent'}{' '}
                hands the detailed check to a specialist agent and brings back
                the answer — usually 30 to 60 seconds.
              </p>
            )}
          </details>
        )}
      </div>
    </div>
  )
}
