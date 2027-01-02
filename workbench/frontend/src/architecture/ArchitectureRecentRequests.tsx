import { MessageSquare } from 'lucide-react'
import { useMemo } from 'react'
import { formatTurnTimings, type Measurement } from '../performance-stats'
import type { ArchMode } from './topology'
import { diagnoseMeasurement, isIssueMeasurement } from './troubleshooting'

export type ArchitectureRecentRequestsProps = {
  measurements: Measurement[]
  effectiveMode: ArchMode
  selectedMeasurementId: string | null
  onInspectRequest: (measurement: Measurement) => void
  onTryAgent?: () => void
}

export function ArchitectureRecentRequests({
  measurements,
  effectiveMode,
  selectedMeasurementId,
  onInspectRequest,
  onTryAgent,
}: ArchitectureRecentRequestsProps) {
  const recentRequests = useMemo(
    () => [...measurements].reverse().slice(0, 6),
    [measurements],
  )
  const issueCountThisTab = useMemo(
    () => measurements.filter(isIssueMeasurement).length,
    [measurements],
  )
  const avgLatencyMs = useMemo(() => {
    if (!measurements.length) return null
    const sum = measurements.reduce((acc, item) => acc + item.duration, 0)
    return sum / measurements.length
  }, [measurements])

  return (
    <section className="arch-panel" aria-label="Live request traces">
      <div className="arch-panel-head">
        <h2 className="arch-panel-title">Recent Requests (This Tab)</h2>
        <span className="arch-orient-tag">
          {measurements.length}{' '}
          {measurements.length === 1 ? 'request' : 'requests'}
        </span>
      </div>
      {measurements.length > 0 && (
        <div className="arch-stat-strip">
          <div className="arch-stat-box">
            <div className="arch-stat-num">{measurements.length}</div>
            <div className="arch-stat-lbl">Requests</div>
          </div>
          <div className="arch-stat-box">
            <div
              className="arch-stat-num"
              data-health={
                issueCountThisTab > 0
                  ? measurements.some(
                      (m) =>
                        m.outcome === 'failed' || m.outcome === 'timed-out',
                    )
                    ? 'error'
                    : 'warning'
                  : 'healthy'
              }
            >
              {issueCountThisTab}
            </div>
            <div className="arch-stat-lbl">Issues</div>
          </div>
          <div className="arch-stat-box">
            <div className="arch-stat-num">
              {avgLatencyMs === null ? (
                <>
                  <span aria-hidden="true">{'\u2014'}</span>
                  <span className="visually-hidden">Not reported</span>
                </>
              ) : (
                `${(avgLatencyMs / 1000).toFixed(1)}s`
              )}
            </div>
            <div className="arch-stat-lbl">Avg time</div>
          </div>
        </div>
      )}
      {recentRequests.length === 0 ? (
        <div className="arch-trace-empty">
          <p>Send a message in Chat to trace live hops and timings here.</p>
          {onTryAgent && (
            <button
              type="button"
              className="arch-btn arch-btn-primary arch-try-cta"
              onClick={onTryAgent}
            >
              <MessageSquare size={12} aria-hidden="true" />
              <span>Open Chat to capture a real trace</span>
            </button>
          )}
        </div>
      ) : (
        <ul className="arch-trace-list" aria-label="Traceable requests">
          {recentRequests.map((item) => {
            const diag = diagnoseMeasurement(item, effectiveMode)
            const isPicked = selectedMeasurementId === item.id
            const stageTiming = formatTurnTimings(item.timings)
            return (
              <li key={item.id}>
                <button
                  type="button"
                  className={
                    isPicked ? 'arch-trace-item is-selected' : 'arch-trace-item'
                  }
                  data-health={diag.status}
                  aria-pressed={isPicked}
                  aria-label={`Trace ${item.agent} (${diag.badge}, ${(item.duration / 1000).toFixed(1)}s)`}
                  onClick={() => onInspectRequest(item)}
                >
                  <span
                    className="arch-service-dot"
                    data-health={diag.status}
                    aria-hidden="true"
                  />
                  <span className="arch-trace-copy">
                    <span className="arch-trace-title">
                      {item.agent}
                      <small>{(item.duration / 1000).toFixed(1)}s</small>
                    </span>
                    <span className="arch-trace-sub">{diag.badge}</span>
                    {stageTiming && (
                      <span className="arch-trace-timings">{stageTiming}</span>
                    )}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
