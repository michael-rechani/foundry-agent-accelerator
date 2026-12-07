import { useEffect, useMemo, useState } from 'react'
import type { Turn } from './conversation-types'
import {
  cacheHitRate,
  estimateCost,
  formatCompactTokens,
  formatEstimatedCost,
  formatTokens,
  loadRates,
  subscribeRates,
  totalUsage,
} from './token-usage'
import type { Config } from './workspace-config'

function formatCurrencyEstimate(cost: number) {
  const formatted = formatEstimatedCost(cost)
  return formatted.startsWith('<')
    ? `~<$${formatted.slice(1)}`
    : `~$${formatted}`
}

// Always-visible monochrome session telemetry strip beneath the chat composer.
export function SessionMeter({
  config,
  turns,
  turnCount,
  characters,
  requestBytes,
  contextUsage,
  saveState,
  onOpenRates,
}: {
  config: Config | null
  turns: Turn[]
  turnCount: number
  characters: number
  requestBytes: number
  contextUsage: number
  saveState: string
  onOpenRates?: () => void
}) {
  const [rates, setRates] = useState(() => loadRates())
  useEffect(() => subscribeRates(() => setRates(loadRates())), [])

  const totals = useMemo(
    () => totalUsage(turns.map((turn) => turn.result.usage ?? null)),
    [turns],
  )
  const localPreview = config?.mode === 'preview'
  const showUsage = !localPreview && totals.measured > 0
  const hitRate = showUsage ? cacheHitRate(totals) : null
  const cachedPct = hitRate !== null ? Math.round(hitRate * 100) : null
  const costLabel =
    showUsage && rates
      ? formatCurrencyEstimate(estimateCost(totals, rates))
      : null
  const lastElapsedMs =
    turns.length > 0 ? turns[turns.length - 1].result.elapsed_ms : null

  const contextPct = Math.round(contextUsage * 100)
  const budgetState =
    contextUsage >= 0.9
      ? ' near-limit'
      : contextUsage >= 0.75
        ? ' warn-limit'
        : ''

  const tokenTitle = showUsage
    ? `${formatTokens(totals.input)} in · ${formatTokens(totals.cached)} cached · ${formatTokens(totals.output)} out · ${formatTokens(totals.reasoning)} reasoning (${formatTokens(totals.total)} total across ${totals.measured} ${totals.measured === 1 ? 'reply' : 'replies'}${totals.missing ? `; ${totals.missing} without complete counts` : ''})`
    : undefined

  return (
    <div className="composer-details session-meter">
      <div className="session-meter-metrics">
        {config && (
          <details
            className={`context-budget${budgetState}`}
            id="context-budget"
          >
            <summary>
              <span>{contextPct}% context</span>
            </summary>
            <dl>
              <div>
                <dt>Characters</dt>
                <dd>
                  {characters.toLocaleString()} /{' '}
                  {config.max_characters.toLocaleString()}
                </dd>
              </div>
              <div>
                <dt>Request bytes</dt>
                <dd>
                  {requestBytes.toLocaleString()} /{' '}
                  {config.max_request_bytes.toLocaleString()}
                </dd>
              </div>
              <div className="reply-limit">
                <dt>Reply limit</dt>
                <dd>
                  {turnCount} of {config.max_history_turns + 1} replies used
                </dd>
              </div>
            </dl>
          </details>
        )}
        {showUsage && (
          <>
            {config && (
              <span className="session-meter-sep" aria-hidden="true">
                ·
              </span>
            )}
            <span
              className="session-meter-item session-meter-tokens"
              title={tokenTitle}
            >
              {formatCompactTokens(totals.total)} tokens
              {cachedPct !== null ? ` (${cachedPct}% cached)` : ''}
            </span>
          </>
        )}
        {showUsage && (costLabel || onOpenRates) && (
          <>
            <span className="session-meter-sep" aria-hidden="true">
              ·
            </span>
            {costLabel ? (
              <span
                className="session-meter-item session-meter-cost"
                title="Estimated at your configured rates (not invoiced spend)"
              >
                {costLabel}
              </span>
            ) : (
              <button
                type="button"
                className="session-meter-link"
                onClick={onOpenRates}
                title="Configure token rates on the Performance page"
              >
                Set rates
              </button>
            )}
          </>
        )}
        {lastElapsedMs !== null && (
          <>
            {(config || showUsage) && (
              <span className="session-meter-sep" aria-hidden="true">
                ·
              </span>
            )}
            <span className="session-meter-item session-meter-last">
              {(lastElapsedMs / 1000).toFixed(1)}s last
            </span>
          </>
        )}
      </div>
      <span className="save-state">{saveState}</span>
    </div>
  )
}
