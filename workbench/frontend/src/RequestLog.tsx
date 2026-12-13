import { Copy, Network, ScrollText } from 'lucide-react'
import type { TraceInspectHandler } from './ChatError'
import { FoundryLink } from './FoundryLink'
import { formatTurnTimings, type Measurement } from './performance-stats'
import { usageLabel } from './token-usage'

const outcomes: Record<Measurement['outcome'], string> = {
  completed: 'Completed',
  failed: 'Failed',
  stopped: 'Stopped',
  'timed-out': 'Timed out',
}

export function RequestLog({
  measurements,
  preview,
  foundryPortal,
  onCopy,
  onInspectTrace,
}: {
  measurements: Measurement[]
  preview: boolean
  foundryPortal?: string | null
  onCopy: (text: string) => void
  onInspectTrace?: TraceInspectHandler
}) {
  const entries = [...measurements].reverse()
  return (
    <main className="secondary-view">
      <div className="section-heading">
        <h1>Request log</h1>
        <p>
          Live agent requests from this browser tab (newest first; clears on
          reload). Copy a reference ID to share with an operator — message text
          isn&apos;t stored here.
        </p>
      </div>
      {foundryPortal && (
        <p className="foundry-note">
          For the full trace of every request, including other browsers and
          earlier sessions,{' '}
          <FoundryLink href={foundryPortal}>
            open the project in Foundry
          </FoundryLink>
          .
        </p>
      )}
      {entries.length ? (
        <div className="request-table-wrap">
          <table className="request-table request-log" aria-label="Request log">
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Agent</th>
                <th scope="col">Outcome</th>
                <th scope="col">Elapsed</th>
                <th scope="col">Tokens</th>
                <th scope="col">Reference</th>
                <th scope="col">Details</th>
                {onInspectTrace && (
                  <th scope="col" className="log-trace-col">
                    Trace
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {entries.map((item) => {
                const timingText = formatTurnTimings(item.timings, {
                  includeSlowest: true,
                })
                return (
                  <tr key={item.id} data-outcome={item.outcome}>
                    <td>
                      <time dateTime={new Date(item.at).toISOString()}>
                        {new Date(item.at).toLocaleTimeString()}
                      </time>
                    </td>
                    <td>{item.agent}</td>
                    <td>
                      <span className={`log-outcome ${item.outcome}`}>
                        {outcomes[item.outcome]}
                      </span>
                    </td>
                    <td>
                      <div>{(item.duration / 1000).toFixed(1)}s</div>
                      {timingText && (
                        <div className="log-timings">{timingText}</div>
                      )}
                    </td>
                    <td>
                      {item.outcome === 'completed'
                        ? (usageLabel(item.usage ?? null) ?? '—')
                        : '—'}
                    </td>
                    <td>
                      {item.reference ? (
                        <button
                          type="button"
                          className="log-reference"
                          title="Copy reference"
                          aria-label={`Copy reference ${item.reference}`}
                          onClick={() => onCopy(item.reference!)}
                        >
                          <code>{item.reference}</code>
                          <Copy size={13} aria-hidden="true" />
                        </button>
                      ) : (
                        '—'
                      )}
                    </td>
                    <td>{item.message || '—'}</td>
                    {onInspectTrace && (
                      <td className="log-trace-cell">
                        <button
                          type="button"
                          className="log-trace-btn"
                          title={`Trace ${item.agent} on live map`}
                          onClick={() => onInspectTrace(item.id)}
                        >
                          <Network size={12} aria-hidden="true" />
                          <span>Trace</span>
                        </button>
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="metrics-empty">
          <ScrollText size={30} strokeWidth={1.2} />
          <h2>No requests logged yet</h2>
          <span>
            {preview
              ? 'Local preview makes no model calls, so nothing is logged.'
              : 'Requests appear here after you send a message in Chat.'}
          </span>
        </div>
      )}
    </main>
  )
}
