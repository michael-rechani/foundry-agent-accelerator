import {
  Activity,
  CircleAlert,
  Clock3,
  Gauge,
  Layers,
  ListChecks,
  MessageSquare,
} from 'lucide-react'
import type { ReactNode } from 'react'

import {
  NOT_REPORTED_MODEL,
  formatMeasurementModel,
  percentile,
  summarizeByModel,
  type Measurement,
  type ModelSummary,
} from './performance-stats'
import { FoundryLink } from './FoundryLink'
import { crumbs } from './navigation'
import { TokenCost } from './TokenCost'
import { formatTokens } from './token-usage'

const seconds = (value: number) => `${(value / 1000).toFixed(1)}s`
const modelTokens = (row: ModelSummary) =>
  row.inputTokens !== null &&
  row.outputTokens !== null &&
  row.totalTokens !== null
    ? `${formatTokens(row.inputTokens)} / ${formatTokens(row.outputTokens)} / ${formatTokens(row.totalTokens)}`
    : null

const NotReported = () => (
  <>
    <span aria-hidden="true">{'\u2014'}</span>
    <span className="visually-hidden">Not reported</span>
  </>
)

const NotAvailable = () => (
  <>
    <span aria-hidden="true">{'\u2014'}</span>
    <span className="visually-hidden">Not available</span>
  </>
)

function Kpi({
  icon,
  label,
  note,
  children,
}: {
  icon: ReactNode
  label: string
  note?: string
  children: ReactNode
}) {
  return (
    <div>
      <dt>
        <span className="pf-chip" aria-hidden="true">
          {icon}
        </span>
        <span className="pf-label">{label}</span>
      </dt>
      <dd>
        <strong>{children}</strong>
        {note && <span className="pf-note">{note}</span>}
      </dd>
    </div>
  )
}

function EmptyState({
  title,
  text,
  onOpenChat,
  action,
}: {
  title: string
  text: string
  onOpenChat: () => void
  action: string
}) {
  return (
    <div className="pf-empty">
      <span className="pf-empty-icon" aria-hidden="true">
        <Activity size={20} />
      </span>
      <strong>{title}</strong>
      <p>{text}</p>
      <button type="button" className="pf-primary" onClick={onOpenChat}>
        {action}
      </button>
    </div>
  )
}

export function PerformanceView({
  measurements,
  preview,
  budgetAlerts = false,
  foundryPortal,
  onLog,
  onOpenChat,
}: {
  measurements: Measurement[]
  preview: boolean
  budgetAlerts?: boolean
  foundryPortal?: string | null
  onLog: () => void
  onOpenChat: () => void
}) {
  const completed = measurements.filter((item) => item.outcome === 'completed')
  const average = completed.length
    ? completed.reduce((total, item) => total + item.duration, 0) /
      completed.length
    : null
  const p90 = percentile(
    completed.map((item) => item.duration),
    0.9,
  )
  const modelRows = summarizeByModel(measurements)
  const attributedCount = modelRows.reduce((sum, row) => sum + row.count, 0)
  const unattributedCompleted = completed.length - attributedCount
  const missingModelUsage = modelRows.reduce(
    (sum, row) => sum + row.missingUsageCount,
    0,
  )
  const chatAction = preview ? 'Open Chat' : 'Send a message in Chat'
  return (
    <main className="secondary-view experiments-view ev-page pf-page">
      <div className="section-heading">
        <h1>{crumbs.performance[1]}</h1>
        <p>
          Live response times and token usage for this browser tab (resets on
          reload).
        </p>
      </div>
      {foundryPortal && (
        <p className="foundry-note pf-banner">
          For monitoring across every session and user,{' '}
          <FoundryLink href={foundryPortal}>
            open the project in Foundry
          </FoundryLink>
          .
        </p>
      )}
      <dl className="metric-strip metric-strip-4">
        <Kpi icon={<MessageSquare size={16} />} label="Completed">
          {completed.length}
        </Kpi>
        <Kpi
          icon={<Clock3 size={16} />}
          label="Average response"
          note={average === null ? 'After the first reply' : undefined}
        >
          {average === null ? <NotAvailable /> : seconds(average)}
        </Kpi>
        <Kpi
          icon={<Gauge size={16} />}
          label="Slowest 10% (p90)"
          note={p90 === null ? 'After the first reply' : undefined}
        >
          {p90 === null ? <NotAvailable /> : seconds(p90)}
        </Kpi>
        <Kpi
          icon={<CircleAlert size={16} />}
          label="Failed / timed out / stopped"
        >
          {measurements.filter((item) => item.outcome === 'failed').length} /{' '}
          {measurements.filter((item) => item.outcome === 'timed-out').length}
          {' / '}
          {measurements.filter((item) => item.outcome === 'stopped').length}
        </Kpi>
      </dl>
      <section
        className="model-breakdown pf-card"
        aria-labelledby="models-heading"
      >
        <div className="pf-card-head">
          <span className="pf-chip" aria-hidden="true">
            <Layers size={16} />
          </span>
          <h2 id="models-heading">Models &amp; routing</h2>
        </div>
        {modelRows.length ? (
          <>
            <div className="request-table-wrap pf-table-wrap">
              <table
                className="request-table model-breakdown-table"
                aria-labelledby="models-heading"
              >
                <thead>
                  <tr>
                    <th scope="col">Deployment</th>
                    <th scope="col">Underlying model</th>
                    <th scope="col">Requests</th>
                    <th scope="col">Avg response</th>
                    <th scope="col">Slowest 10% (p90)</th>
                    <th scope="col">Tokens (in / out / total)</th>
                  </tr>
                </thead>
                <tbody>
                  {modelRows.map((row) => (
                    <tr key={row.key}>
                      <td>
                        <code className="model-code">{row.deployment}</code>
                      </td>
                      <td>
                        {row.reportedModel === NOT_REPORTED_MODEL ? (
                          <span className="model-muted">
                            {row.reportedModel}
                          </span>
                        ) : (
                          <code className="model-code">
                            {row.reportedModel}
                          </code>
                        )}
                      </td>
                      <td className="model-numeric">
                        {row.count}{' '}
                        <span className="model-share">
                          ({Math.round(row.share)}%)
                        </span>
                      </td>
                      <td className="model-numeric">
                        {seconds(row.averageMs)}
                      </td>
                      <td className="model-numeric">{seconds(row.p90Ms)}</td>
                      <td className="model-numeric">
                        {modelTokens(row) ?? <NotReported />}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="table-note">
              Grouped by requested deployment and service-reported underlying
              model for completed requests in this tab.
              {unattributedCompleted > 0
                ? ` ${unattributedCompleted} completed ${unattributedCompleted === 1 ? 'request' : 'requests'} did not report a model and ${unattributedCompleted === 1 ? 'is' : 'are'} not listed.`
                : ''}
              {missingModelUsage > 0
                ? ` ${missingModelUsage} ${missingModelUsage === 1 ? 'reply' : 'replies'} did not report complete token counts.`
                : ''}
            </p>
          </>
        ) : (
          <p className="table-note">
            {preview
              ? 'Local preview runs without live model calls.'
              : completed.length
                ? 'Completed requests so far didn\u2019t report a deployment or underlying model.'
                : 'Send a message in Chat to compare deployments and routed models here.'}
          </p>
        )}
      </section>
      <TokenCost
        usages={completed.map((item) => item.usage ?? null)}
        measurements={completed}
        budgetAlerts={budgetAlerts}
      />
      <section className="pf-card" aria-labelledby="recent-heading">
        <div className="pf-card-head">
          <span className="pf-chip" aria-hidden="true">
            <ListChecks size={16} />
          </span>
          <h2 id="recent-heading">Recent requests</h2>
        </div>
        {measurements.length ? (
          <>
            <div className="request-table-wrap pf-table-wrap">
              <table className="request-table" aria-labelledby="recent-heading">
                <thead>
                  <tr>
                    <th scope="col">Agent</th>
                    <th scope="col">Model</th>
                    <th scope="col">Outcome</th>
                    <th scope="col">Elapsed</th>
                  </tr>
                </thead>
                <tbody>
                  {measurements
                    .slice(-20)
                    .reverse()
                    .map((item) => {
                      const modelLabel = formatMeasurementModel(item)
                      return (
                        <tr key={item.id}>
                          <td>{item.agent}</td>
                          <td>
                            {modelLabel === '—' ? (
                              <span className="model-muted">
                                <NotReported />
                              </span>
                            ) : (
                              <code className="model-code">{modelLabel}</code>
                            )}
                          </td>
                          <td>{item.outcome}</td>
                          <td className="model-numeric">
                            {seconds(item.duration)}
                          </td>
                        </tr>
                      )
                    })}
                </tbody>
              </table>
            </div>
            <button type="button" className="inline-link" onClick={onLog}>
              See references and errors in the request log
            </button>
          </>
        ) : (
          <EmptyState
            title="No live requests yet"
            text={
              preview
                ? 'Local preview makes no model calls, so nothing is measured.'
                : 'Send a message to an agent and its response time, model and token use show up here.'
            }
            action={chatAction}
            onOpenChat={onOpenChat}
          />
        )}
      </section>
    </main>
  )
}
