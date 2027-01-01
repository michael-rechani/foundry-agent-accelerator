import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from 'react'
import { CircleAlert, Copy, Network, RefreshCw, X } from 'lucide-react'
import type { ChatFailure } from './chat-failure'

export type TraceInspectHandler = (referenceOrId?: string) => void
// Whether a reply's request was measured in this tab, so the Live map can show that exact request.
export type TraceAvailability = (reference?: string) => boolean

const TraceInspectContext = createContext<TraceInspectHandler | undefined>(
  undefined,
)
const TraceAvailabilityContext = createContext<TraceAvailability | undefined>(
  undefined,
)

export function TraceInspectProvider({
  value,
  available,
  children,
}: {
  value?: TraceInspectHandler
  available?: TraceAvailability
  children: ReactNode
}) {
  return (
    <TraceInspectContext.Provider value={value}>
      <TraceAvailabilityContext.Provider value={available}>
        {children}
      </TraceAvailabilityContext.Provider>
    </TraceInspectContext.Provider>
  )
}

export function TraceInspectConsumer({
  children,
}: {
  children: (
    onInspectTrace?: TraceInspectHandler,
    available?: TraceAvailability,
  ) => ReactNode
}) {
  return (
    <>
      {children(
        useContext(TraceInspectContext),
        useContext(TraceAvailabilityContext),
      )}
    </>
  )
}

// The message that appears when a send fails: what happened, what to do, and
// the technical reference kept in its own small line.
export function ChatError({
  failure,
  onRetry,
  onDismiss,
  onCopy,
  onInspectTrace,
}: {
  failure: ChatFailure
  onRetry?: () => void
  onDismiss: () => void
  onCopy: (text: string, done?: string) => void
  onInspectTrace?: TraceInspectHandler
}) {
  const inheritedInspectTrace = useContext(TraceInspectContext)
  const inspectTrace = onInspectTrace ?? inheritedInspectTrace
  const [deadline] = useState(
    () => Date.now() + (failure.retryAfter ?? 0) * 1000,
  )
  const [remaining, setRemaining] = useState(failure.retryAfter ?? 0)
  useEffect(() => {
    if (!failure.retryAfter) return
    const timer = window.setInterval(() => {
      const left = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
      setRemaining(left)
      if (!left) window.clearInterval(timer)
    }, 500)
    return () => window.clearInterval(timer)
  }, [deadline, failure.retryAfter])
  return (
    <div className="chat-error" role="alert">
      <CircleAlert size={19} aria-hidden="true" />
      <div className="chat-error-body">
        <p>{failure.message}</p>
        {failure.reference && (
          <div className="chat-error-meta">
            <details className="chat-error-details">
              <summary>Technical details</summary>
              <p className="chat-error-reference">
                Reference: <code>{failure.reference}</code>
              </p>
            </details>
          </div>
        )}
        <div className="chat-error-actions">
          {onRetry && (
            <button
              type="button"
              className="chat-error-retry"
              aria-label="Retry"
              disabled={remaining > 0}
              onClick={onRetry}
            >
              <RefreshCw size={14} aria-hidden="true" /> Retry
              {remaining > 0 && (
                <span aria-hidden="true"> in {remaining}s</span>
              )}
            </button>
          )}
          {inspectTrace && (
            <button
              type="button"
              className="chat-error-diagnose"
              onClick={() => inspectTrace(failure.reference)}
            >
              <Network size={13} aria-hidden="true" /> Diagnose on live map
            </button>
          )}
          <button
            type="button"
            className="chat-error-copy"
            onClick={() => onCopy(failure.details, 'Error details copied.')}
          >
            <Copy size={12} aria-hidden="true" /> Copy details
          </button>
        </div>
      </div>
      <button
        type="button"
        className="chat-icon"
        aria-label="Dismiss error"
        onClick={onDismiss}
      >
        <X size={16} aria-hidden="true" />
      </button>
    </div>
  )
}
