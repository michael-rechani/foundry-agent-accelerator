import {
  Activity,
  CircleAlert,
  Clock3,
  Gauge,
  MessageSquare,
} from 'lucide-react'

import {
  NOT_REPORTED_MODEL,
  formatMeasurementModel,
  percentile,
  summarizeByModel,
  type Measurement,
  type ModelSummary,
} from './performance-stats'
import { FoundryLink } from './FoundryLink'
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

export function PerformanceView({
  measurements,
  preview,
  budgetAlerts = false,
  foundryPortal,
  onLog,
}: {
  measurements: Measurement[]
  preview: boolean
  budgetAlerts?: boolean
  foundryPortal?: string | null
  onLog: () => void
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
  return (
    <main className="secondary-view">
      <div className="section-heading">
        <h1>Performance &amp; pricing</h1>
        <p>
          Live response times and token usage for this browser tab (resets on
          reload).
        </p>
      </div>
      {foundryPortal && (
        <p className="foundry-note">
          For monitoring across every session and user,{' '}
          <FoundryLink href={foundryPortal}>
            open the project in Foundry
          </FoundryLink>
          .
        </p>
      )}
      <dl className="metric-strip metric-strip-4">
        <div>
          <dt>
            <MessageSquare size={18} aria-hidden="true" />
            <span>Completed</span>
          </dt>
          <dd>
            <strong>{completed.length}</strong>
          </dd>
        </div>
        <div>
          <dt>
            <Clock3 size={18} aria-hidden="true" />
            <span>Average response</span>
          </dt>
          <dd>
            <strong>
              {average === null ? 'Not available' : seconds(average)}
            </strong>
          </dd>
        </div>
        <div>
          <dt>
            <Gauge size={18} aria-hidden="true" />
            <span>Slowest 10% (p90)</span>
          </dt>
          <dd>
            <strong>{p90 === null ? 'Not available' : seconds(p90)}</strong>
          </dd>
        </div>
        <div>
          <dt>
            <CircleAlert size={18} aria-hidden="true" />
            <span>Failed / timed out / stopped</span>
          </dt>
          <dd>
            <strong>
              {measurements.filter((item) => item.outcome === 'failed').length}{' '}
              /{' '}
              {
                measurements.filter((item) => item.outcome === 'timed-out')
                  .length
              }
              {' / '}
              {measurements.filter((item) => item.outcome === 'stopped').length}
            </strong>
          </dd>
        </div>
      </dl>
      <section className="model-breakdown" aria-labelledby="models-heading">
        <h2 className="request-heading" id="models-heading">
          Models &amp; routing
        </h2>
        {modelRows.length ? (
          <>
            <div className="request-table-wrap">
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
      <h2 className="request-heading" id="recent-heading">
        Recent requests
      </h2>
      {measurements.length ? (
        <div className="request-table-wrap">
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
          <button type="button" className="inline-link" onClick={onLog}>
            See references and errors in the request log
          </button>
        </div>
      ) : (
        <div className="metrics-empty">
          <Activity size={30} strokeWidth={1.2} />
          <strong>No live requests yet</strong>
          <span>
            {preview
              ? 'Local preview makes no model calls, so nothing is measured.'
              : 'Send a message in Chat to start measuring.'}
          </span>
        </div>
      )}
    </main>
  )
}
