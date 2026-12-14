import { ChevronRight, CircleAlert, GitBranch, Route } from 'lucide-react'
import { routingStatusLabel, type RoutingStatus } from './auto-route'
import { useElapsedSeconds } from './use-elapsed-seconds'

const slowAfterSeconds = 20

export function WaitingIndicator({
  label,
  expects,
  delegates,
  activity,
  routing,
  startedAt = null,
}: {
  label?: string
  expects?: string
  // True when the agent hands the work to specialist agents, which takes longer.
  delegates?: boolean
  // Live tool or specialist activity announced over SSE before text arrives.
  activity?: string
  routing?: RoutingStatus
  startedAt?: number | null
}) {
  const elapsed = useElapsedSeconds(startedAt)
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
      <div className="chat-waiting" role="status">
        <div className="turn-activity is-working">
          <span className="turn-activity-pulse" aria-hidden="true" />
          <span className="turn-activity-text">
            {activity ?? `${label ?? 'Agent'} is working on your request…`}
          </span>
          <span className="turn-activity-elapsed" aria-hidden="true">
            {elapsed}s
          </span>
        </div>
        {elapsed >= slowAfterSeconds && (
          <p className="turn-waiting-slow">
            Still working — the first reply in a new chat takes a little longer,
            and follow-ups are much faster.
          </p>
        )}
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
