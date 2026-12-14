import { CircleAlert, GitBranch, LoaderCircle, Route } from 'lucide-react'
import { useEffect, useState } from 'react'
import { liveToolLabel } from './answer-steps'
import { routingStatusLabel, type RoutingStatus } from './auto-route'
import { loadedMarkdown, preloadMarkdown } from './markdown-loader'
import { useElapsedSeconds } from './use-elapsed-seconds'

// Live assistant reply rendered token-by-token while an SSE stream is open.
export function StreamingMessage({
  label,
  text,
  tool,
  routing,
  startedAt = null,
  draftingSpec = false,
}: {
  label?: string
  text: string
  tool?: string
  routing?: RoutingStatus
  startedAt?: number | null
  draftingSpec?: boolean
}) {
  const [Formatter, setFormatter] = useState(loadedMarkdown)
  const elapsed = useElapsedSeconds(startedAt)
  useEffect(() => {
    if (Formatter) return
    let active = true
    void preloadMarkdown().then((found) => {
      if (active && found) setFormatter(() => found)
    })
    return () => {
      active = false
    }
  }, [Formatter])

  const statusText = tool
    ? liveToolLabel(tool)
    : draftingSpec
      ? 'Updating agent blueprint…'
      : 'Writing reply…'
  const typing = Boolean(text) && !tool && !draftingSpec

  return (
    <article
      className="assistant-message is-streaming"
      aria-busy="true"
      aria-label="Live reply"
    >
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
      <div className="turn-activity is-working" role="status">
        <span className="turn-activity-pulse" aria-hidden="true" />
        <span className="turn-activity-text">{statusText}</span>
        <span className="turn-activity-elapsed" aria-hidden="true">
          {elapsed}s
        </span>
      </div>
      {text && (
        <div
          className={`message-markdown streaming-markdown${typing ? ' is-typing' : ''}`}
        >
          {Formatter ? (
            <Formatter text={text} />
          ) : (
            <p className="streaming-plain">{text}</p>
          )}
        </div>
      )}
      {draftingSpec && (
        <p className="streaming-spec-note" role="status">
          <LoaderCircle size={14} className="spin" aria-hidden="true" />
          Updating the agent blueprint…
        </p>
      )}
    </article>
  )
}
