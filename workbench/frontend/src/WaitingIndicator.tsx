import { ChevronRight, GitBranch, Route } from 'lucide-react'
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
            <Route size={12} aria-hidden="true" />
            <span>{routingStatusLabel(routing)}</span>
          </span>
        )}
      </div>
      <div className="chat-waiting" role="status">
        <div className="turn-activity is-working">
          <span className="turn-activity-pulse" aria-hidden="true" />
          <span className="turn-activity-text">
            Working… · {activity ?? `Asking ${label ?? 'the agent'}…`}
          </span>
          <span className="turn-activity-elapsed" aria-hidden="true">
            {elapsed}s
          </span>
        </div>
        {elapsed >= slowAfterSeconds && (
          <p className="turn-waiting-slow">
            Still working. The first answer in a new chat is the slowest.
            Follow-up questions usually take a few seconds.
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
                reads your request, hands it to a specialist agent that does the
                detailed check, then returns that answer to you. That usually
                takes 30 to 60 seconds.
              </p>
            )}
          </details>
        )}
      </div>
    </div>
  )
}
