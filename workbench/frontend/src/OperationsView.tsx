import { useEffect, useMemo, useState } from 'react'
import {
  ArrowRight,
  Bot,
  Coins,
  HeartPulse,
  Network,
  ScrollText,
} from 'lucide-react'
import {
  isCosmosProbeSlow,
  isFoundryAgentSlow,
  isFoundryProbeSlow,
  isMcpProbeSlow,
  slowFoundryAgents,
} from './architecture/troubleshooting'
import { FoundryLink } from './FoundryLink'
import {
  effectiveCheckedAtMs,
  type DependencyHealthSnapshot,
  type DependencyStatus,
  type FoundryAgentProbe,
} from './dependency-health'
import { formatTurnTimings, type Measurement } from './performance-stats'
import {
  estimateCost,
  formatEstimatedCost,
  formatTokens,
  loadRates,
  subscribeRates,
  totalUsage,
  usageLabel,
} from './token-usage'
import './operations.css'

const outcomeLabels: Record<Measurement['outcome'], string> = {
  completed: 'Completed',
  failed: 'Failed',
  stopped: 'Stopped',
  'timed-out': 'Timed out',
}

const seconds = (value: number) => `${(value / 1000).toFixed(1)}s`

function checkedAtLabel(value: number) {
  return new Date(value).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

function serviceLabel(status: DependencyStatus) {
  switch (status) {
    case 'ready':
      return 'Ready'
    case 'degraded':
      return 'Needs attention'
    case 'starting':
      return 'Starting'
    case 'disabled':
      return 'Off'
    default:
      return "Couldn't check"
  }
}

function statusTone(status: DependencyStatus | 'slow' | 'failed') {
  switch (status) {
    case 'ready':
      return 'ready'
    case 'slow':
      return 'slow'
    case 'starting':
      return 'starting'
    case 'disabled':
      return 'off'
    case 'degraded':
      return 'attention'
    default:
      return 'failed'
  }
}

function overallLabel(
  health: DependencyHealthSnapshot | null,
  anyProbeSlow: boolean,
) {
  if (
    !health ||
    (health.loading && !health.data && !health.error && !health.authExpired)
  )
    return 'Checking...'
  if (health.authExpired) return 'Sign-in expired'
  if (health.error) return "Couldn't check"
  switch (health.data?.status) {
    case 'ready':
      return anyProbeSlow ? 'Slow' : 'Ready'
    case 'starting':
      return 'Starting'
    case 'disabled':
      return 'Preview only'
    default:
      return 'Needs attention'
  }
}

export function OperationsView({
  measurements,
  sampleCount,
  readyCount,
  createdCount,
  foundryPortal,
  health,
  onRefreshHealth,
  onLog,
  onArchitecture,
}: {
  measurements: Measurement[]
  sampleCount?: number
  readyCount: number
  createdCount: number
  foundryPortal?: string | null
  health: DependencyHealthSnapshot | null
  onRefreshHealth: () => void
  onLog: () => void
  onArchitecture: () => void
}) {
  const totals = useMemo(
    () => totalUsage(measurements.map((item) => item.usage ?? null)),
    [measurements],
  )
  const [rates, setRates] = useState(() => loadRates())
  useEffect(() => subscribeRates(() => setRates(loadRates())), [])
  const recent = [...measurements].reverse().slice(0, 5)
  const authExpired = Boolean(health?.authExpired)
  const checkingServices =
    !health ||
    (health.loading &&
      !health.checkedAt &&
      !health.data &&
      !health.error &&
      !health.authExpired)
  const outcomes = {
    completed: measurements.filter((item) => item.outcome === 'completed')
      .length,
    failed: measurements.filter((item) => item.outcome === 'failed').length,
    stopped: measurements.filter((item) => item.outcome === 'stopped').length,
    'timed-out': measurements.filter((item) => item.outcome === 'timed-out')
      .length,
  }
  const checkedAtMs = effectiveCheckedAtMs(health)
  const foundryDetail = health?.data?.foundryDetail
  const cosmosDetail = health?.data?.cosmosDetail
  const mcpDetail = health?.data?.mcpDetail
  const foundryMetaParts: string[] = []
  if (foundryDetail?.elapsedMs !== undefined) {
    foundryMetaParts.push(`${Math.round(foundryDetail.elapsedMs)}ms total`)
  }
  if (foundryDetail?.tokenMs !== undefined) {
    foundryMetaParts.push(`token ${Math.round(foundryDetail.tokenMs)}ms`)
  }
  if (foundryDetail?.readMs !== undefined) {
    foundryMetaParts.push(`read ${Math.round(foundryDetail.readMs)}ms`)
  }
  if (foundryDetail?.errorType) {
    foundryMetaParts.push(`error: ${foundryDetail.errorType}`)
  }

  const cosmosMetaParts: string[] = []
  if (cosmosDetail?.elapsedMs !== undefined) {
    cosmosMetaParts.push(`${Math.round(cosmosDetail.elapsedMs)}ms probe`)
  }
  if (cosmosDetail?.errorType) {
    cosmosMetaParts.push(`error: ${cosmosDetail.errorType}`)
  }

  const mcpStatus: DependencyStatus | 'unreported' = checkingServices
    ? 'unknown'
    : health?.error
      ? 'unknown'
      : health?.data?.mcp !== undefined
        ? health.data.mcp
        : health?.data?.status === 'starting' ||
            health?.data?.status === 'disabled'
          ? health.data.status
          : 'unreported'

  const mcpMetaParts: string[] = []
  if (mcpDetail?.toolCount !== undefined) {
    mcpMetaParts.push(
      `${mcpDetail.toolCount} ${mcpDetail.toolCount === 1 ? 'tool' : 'tools'}`,
    )
  }
  if (mcpDetail?.elapsedMs !== undefined) {
    mcpMetaParts.push(`${Math.round(mcpDetail.elapsedMs)}ms probe`)
  }
  if (mcpDetail?.knowledgeMode) {
    mcpMetaParts.push(
      mcpDetail.knowledgeMode === 'azure_ai_search'
        ? 'Azure AI Search'
        : mcpDetail.knowledgeMode === 'curated'
          ? 'curated corpus'
          : mcpDetail.knowledgeMode,
    )
  }
  if (mcpDetail?.searchStatus && mcpDetail.searchStatus !== 'disabled') {
    mcpMetaParts.push(
      mcpDetail.searchMs !== undefined
        ? `search ${mcpDetail.searchStatus} (${Math.round(mcpDetail.searchMs)}ms)`
        : `search ${mcpDetail.searchStatus}`,
    )
  }
  if (mcpDetail?.errorType) {
    mcpMetaParts.push(`error: ${mcpDetail.errorType}`)
  }

  const foundrySlow =
    !checkingServices &&
    !health?.error &&
    isFoundryProbeSlow(health?.data?.foundry, foundryDetail)
  const cosmosSlow =
    !checkingServices &&
    !health?.error &&
    isCosmosProbeSlow(health?.data?.cosmos, cosmosDetail)
  const mcpSlow =
    !checkingServices &&
    !health?.error &&
    mcpStatus !== 'unreported' &&
    isMcpProbeSlow(mcpStatus, mcpDetail)
  const anyProbeSlow = foundrySlow || cosmosSlow || mcpSlow

  const foundrySlowMs = foundrySlow
    ? (foundryDetail?.elapsedMs ??
      Math.max(
        ...slowFoundryAgents(foundryDetail).map((a) => a.elapsedMs ?? 0),
      ))
    : undefined

  const services: Array<{
    name: string
    status: DependencyStatus | 'slow'
    label: string
    detail: string
    meta?: string
    agentProbes?: FoundryAgentProbe[]
  }> = [
    {
      name: 'Lab',
      status: authExpired ? 'slow' : 'ready',
      label: authExpired ? 'Sign-in expired' : 'Ready',
      detail: authExpired
        ? 'Your Microsoft Entra sign-in session expired. Refresh the page to sign in again and resume live probes.'
        : 'Inferred from this browser session — this page loaded normally (not an external synthetic probe).',
    },
    {
      name: 'Foundry connection',
      status: checkingServices
        ? 'unknown'
        : authExpired
          ? 'disabled'
          : health?.error
            ? 'unknown'
            : foundrySlow
              ? 'slow'
              : (health?.data?.foundry ?? 'unknown'),
      label: checkingServices
        ? 'Checking...'
        : authExpired
          ? 'Unchecked'
          : health?.error
            ? "Couldn't check"
            : foundrySlow && foundrySlowMs !== undefined
              ? `Slow · ${Math.round(foundrySlowMs)}ms`
              : serviceLabel(health?.data?.foundry ?? 'unknown'),
      detail:
        'Live Managed Identity + per-agent Foundry probe over Private Endpoint.',
      meta: foundryMetaParts.length ? foundryMetaParts.join(' · ') : undefined,
      agentProbes: foundryDetail?.agents?.length
        ? foundryDetail.agents
        : undefined,
    },
    {
      name: 'History store',
      status: checkingServices
        ? 'unknown'
        : authExpired
          ? 'disabled'
          : health?.error
            ? 'unknown'
            : cosmosSlow
              ? 'slow'
              : (health?.data?.cosmos ?? 'unknown'),
      label: checkingServices
        ? 'Checking...'
        : authExpired
          ? 'Unchecked'
          : health?.error
            ? "Couldn't check"
            : cosmosSlow && cosmosDetail?.elapsedMs !== undefined
              ? `Slow · ${Math.round(cosmosDetail.elapsedMs)}ms`
              : serviceLabel(health?.data?.cosmos ?? 'unknown'),
      detail: 'Live Cosmos DB private probe for saved Lab conversations.',
      meta: cosmosMetaParts.length ? cosmosMetaParts.join(' · ') : undefined,
    },
    {
      name: 'MCP tool plane',
      status: authExpired
        ? 'disabled'
        : mcpStatus === 'unreported'
          ? 'disabled'
          : mcpSlow
            ? 'slow'
            : mcpStatus,
      label: checkingServices
        ? 'Checking...'
        : authExpired
          ? 'Unchecked'
          : health?.error
            ? "Couldn't check"
            : mcpStatus === 'unreported'
              ? 'Not reported'
              : mcpSlow && mcpDetail?.elapsedMs !== undefined
                ? `Slow · ${Math.round(mcpDetail.elapsedMs)}ms`
                : serviceLabel(mcpStatus),
      detail:
        'Private /api/mcp tool catalog and grounded knowledge search check.',
      meta: mcpMetaParts.length ? mcpMetaParts.join(' · ') : undefined,
    },
  ]

  return (
    <main className="secondary-view operations-view">
      <div className="section-heading">
        <h1>Operations</h1>
        <p>
          Live health checks, activity in this browser tab, and quick links into
          Microsoft Foundry.
        </p>
      </div>

      {authExpired && (
        <div className="operations-auth-banner" role="status">
          <p>
            Your Microsoft Entra sign-in session expired. Refresh the page to
            sign in again.
          </p>
          <button
            type="button"
            className="operations-arch-btn"
            onClick={() => window.location.reload()}
          >
            Refresh
          </button>
        </div>
      )}

      <div className="metric-strip metric-strip-4">
        <div>
          <HeartPulse size={18} />
          <span>Lab status</span>
          <strong>{overallLabel(health, anyProbeSlow)}</strong>
          <small>
            {checkedAtMs
              ? `Status as of ${checkedAtLabel(checkedAtMs)}`
              : 'Checking the live setup now.'}
          </small>
        </div>
        <div>
          <Bot size={18} />
          <span>Agents</span>
          <strong>
            {sampleCount === undefined
              ? 'Templates loading...'
              : `${sampleCount} templates`}
          </strong>
          <small>
            {readyCount} ready to chat, {createdCount} made here
          </small>
        </div>
        <div>
          <ScrollText size={18} />
          <span>Requests this tab</span>
          <strong>{measurements.length}</strong>
          <small>
            {outcomes.completed} completed, {outcomes.failed} failed,{' '}
            {outcomes.stopped} stopped, {outcomes['timed-out']} timed out
          </small>
        </div>
        <div>
          <Coins size={18} />
          <span>Tokens this tab</span>
          <strong>
            {totals.measured === 0 && totals.missing > 0
              ? 'Unavailable'
              : formatTokens(totals.total)}
          </strong>
          <small>
            {rates && totals.measured > 0
              ? `Estimated at your rates for all models: ${formatEstimatedCost(
                  estimateCost(totals, rates),
                )}`
              : rates
                ? 'No complete token totals to estimate'
                : 'Add your prices on the Performance page to see an estimate'}
          </small>
          {totals.missing > 0 && (
            <small>
              {totals.missing} {totals.missing === 1 ? 'request' : 'requests'}{' '}
              without complete counts
            </small>
          )}
        </div>
      </div>

      <section
        className="operations-section"
        aria-labelledby="services-heading"
      >
        <div className="operations-heading-row">
          <h2 className="request-heading" id="services-heading">
            Services
          </h2>
          <div className="operations-actions">
            <span className="micro-label">
              {checkedAtMs
                ? `Status as of ${checkedAtLabel(checkedAtMs)}`
                : 'Checking...'}
            </span>
            <button
              type="button"
              className="inline-link"
              onClick={onRefreshHealth}
              disabled={health?.loading === true}
            >
              {health?.loading ? 'Refreshing...' : 'Refresh'}
            </button>
          </div>
        </div>
        <p className="table-note">Auto-refreshes every minute.</p>
        <div className="request-table-wrap">
          <table className="request-table operations-services">
            <thead>
              <tr>
                <th scope="col">Service</th>
                <th scope="col">Status</th>
                <th scope="col">What it means</th>
              </tr>
            </thead>
            <tbody>
              {services.map((service) => (
                <tr key={service.name}>
                  <th scope="row">{service.name}</th>
                  <td>
                    <span
                      className={`operations-status ${statusTone(service.status)}`}
                    >
                      {service.label}
                    </span>
                  </td>
                  <td>
                    <div>{service.detail}</div>
                    {service.meta && (
                      <div className="operations-probe-meta">
                        {service.meta}
                      </div>
                    )}
                    {service.agentProbes && service.agentProbes.length > 0 && (
                      <ul
                        className="operations-agent-probes"
                        aria-label="Per-agent Foundry probe breakdown"
                      >
                        {service.agentProbes.map((probe) => {
                          const agentSlow = isFoundryAgentSlow(probe)
                          const chipTone =
                            probe.status !== 'ready'
                              ? 'attention'
                              : agentSlow
                                ? 'slow'
                                : 'ready'
                          return (
                            <li
                              key={probe.id}
                              className={`operations-agent-chip ${chipTone}`}
                            >
                              <span>{probe.agent}</span>
                              <small>
                                {probe.status !== 'ready'
                                  ? `${probe.errorType ?? 'Unavailable'}${
                                      probe.elapsedMs !== undefined
                                        ? ` · ${Math.round(probe.elapsedMs)}ms`
                                        : ''
                                    }`
                                  : agentSlow
                                    ? `Slow · ${Math.round(probe.elapsedMs!)}ms`
                                    : probe.elapsedMs !== undefined
                                      ? `${Math.round(probe.elapsedMs)}ms`
                                      : 'Ready'}
                              </small>
                            </li>
                          )
                        })}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section
        className="operations-section operations-arch-card"
        aria-labelledby="architecture-explorer-heading"
      >
        <div className="operations-arch-copy">
          <div className="operations-arch-title-row">
            <Network size={18} aria-hidden="true" />
            <h2 className="request-heading" id="architecture-explorer-heading">
              How requests travel safely
            </h2>
          </div>
          <p className="table-note">
            See how each message moves securely from your browser to the AI
            models and back over private networking, including automatic routing
            between agents.
          </p>
        </div>
        <button
          type="button"
          className="operations-arch-btn"
          onClick={onArchitecture}
        >
          <span>Open live troubleshooting map</span>
          <ArrowRight size={14} aria-hidden="true" />
        </button>
      </section>

      <div className="operations-columns">
        <section
          className="operations-section"
          aria-labelledby="recent-requests-heading"
        >
          <div className="operations-heading-row">
            <h2 className="request-heading" id="recent-requests-heading">
              Recent requests
            </h2>
            <button type="button" className="inline-link" onClick={onLog}>
              View all <ArrowRight size={14} aria-hidden="true" />
            </button>
          </div>
          {recent.length ? (
            <>
              <div className="request-table-wrap">
                <table
                  className="request-table"
                  aria-labelledby="recent-requests-heading"
                >
                  <thead>
                    <tr>
                      <th scope="col">Time</th>
                      <th scope="col">Agent</th>
                      <th scope="col">Outcome</th>
                      <th scope="col">Elapsed</th>
                      <th scope="col">Tokens</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recent.map((item) => {
                      const timingText = formatTurnTimings(item.timings, {
                        includeSlowest: true,
                      })
                      return (
                        <tr key={item.id}>
                          <td>
                            <time dateTime={new Date(item.at).toISOString()}>
                              {new Date(item.at).toLocaleTimeString()}
                            </time>
                          </td>
                          <td>{item.agent}</td>
                          <td>{outcomeLabels[item.outcome]}</td>
                          <td>
                            <div>{seconds(item.duration)}</div>
                            {timingText && (
                              <div className="operations-timing-meta">
                                {timingText}
                              </div>
                            )}
                          </td>
                          <td>
                            {item.outcome === 'completed'
                              ? (usageLabel(item.usage ?? null) ?? '—')
                              : '—'}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
              <p className="table-note">
                Counts and requests reset when this browser tab reloads.
              </p>
            </>
          ) : (
            <p className="table-note operations-empty">
              No requests yet in this browser tab. Send a message in Chat and it
              appears here.
            </p>
          )}
        </section>

        <section
          className="operations-panel"
          aria-labelledby="foundry-deeper-heading"
        >
          <h2 className="request-heading" id="foundry-deeper-heading">
            Go deeper in Foundry
          </h2>
          <p>
            This page only sees this browser tab. For every user and session,
            use Foundry:
          </p>
          <ul>
            <li>
              <strong>Monitoring</strong>
              <span>Token use, response time and success rate</span>
            </li>
            <li>
              <strong>Tracing</strong>
              <span>A step-by-step view of one request</span>
            </li>
            <li>
              <strong>Evaluations</strong>
              <span>Quality and safety checks</span>
            </li>
            <li>
              <strong>Alerts</strong>
              <span>Be told when something slips</span>
            </li>
          </ul>
          <p className="table-note">
            Some of these need Application Insights connected to the project.
          </p>
          {foundryPortal && (
            <p className="foundry-note">
              For the full picture,{' '}
              <FoundryLink href={foundryPortal}>
                open the project in Foundry
              </FoundryLink>
              .
            </p>
          )}
        </section>
      </div>
    </main>
  )
}
