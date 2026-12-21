import { useEffect, useState } from 'react'
import { ArrowDownToLine, ArrowUpFromLine, Coins } from 'lucide-react'
import {
  REFERENCE_MODEL_PRICES,
  REFERENCE_PRICE_SNAPSHOT,
  VOICE_LIVE_REFERENCE_PRICES,
  lookupReferenceModelPrice,
  summarizeReferenceCosts,
} from './model-prices'
import type { Measurement } from './performance-stats'
import {
  estimateCost,
  formatEstimatedCost,
  formatTokens,
  loadRates,
  parseRates,
  storeRates,
  subscribeRates,
  totalUsage,
  type Rates,
  type Usage,
} from './token-usage'

const billable = [
  [
    'Model tokens',
    'Every Chat message, including library previews. Input tokens grow with conversation length.',
  ],
  [
    'Model Router fee',
    'Calls through model-router add a $0.14 / 1M input-token routing fee on top of the underlying routed model.',
  ],
  [
    'Tool round trips',
    'Tool calls can send the conversation back to the model, so an answer with tools may use several model calls.',
  ],
  [
    'Hosted agent runtime',
    'Published agents run in Foundry sandboxes billed for active and idle time.',
  ],
  [
    'Evaluations',
    'Acceptance and quality runs call models too, often with a separate grader model.',
  ],
  [
    'Logs and traces',
    'Log Analytics and Application Insights charge for ingestion and retention.',
  ],
] as const

const formatUsd = (amount: number) => `$${formatEstimatedCost(amount)}`
const formatRate = (value: number) => `$${value}`

const NoValue = () => (
  <>
    <span aria-hidden="true">{'\u2014'}</span>
    <span className="visually-hidden">None yet</span>
  </>
)

export function TokenCost({
  usages,
  measurements = [],
  budgetAlerts = false,
}: {
  usages: (Usage | null)[]
  measurements?: Measurement[]
  budgetAlerts?: boolean
}) {
  const totals = totalUsage(usages)
  const noCompleteUsage = totals.measured === 0 && totals.missing > 0
  const noReplies = totals.measured === 0 && totals.missing === 0
  const referenceSummary = summarizeReferenceCosts(measurements)
  const [rates, setRates] = useState<Rates | null>(() => loadRates())
  const [input, setInput] = useState(() => rates?.input.toString() ?? '')
  const [output, setOutput] = useState(() => rates?.output.toString() ?? '')
  const [cachedInput, setCachedInput] = useState(
    () => rates?.cachedInput?.toString() ?? '',
  )
  const [selectedPreset, setSelectedPreset] = useState<string>('gpt-6.1-sol')
  useEffect(
    () =>
      subscribeRates(() => {
        const next = loadRates()
        setRates(next)
      }),
    [],
  )
  const cachedTrimmed = cachedInput.trim()
  const typed = parseRates({
    input: Number(input),
    output: Number(output),
    ...(cachedTrimmed ? { cachedInput: Number(cachedTrimmed) } : {}),
  })
  const apply = () => {
    const next = input.trim() && output.trim() ? typed : null
    setRates(next)
    storeRates(next)
  }
  const clear = () => {
    setInput('')
    setOutput('')
    setCachedInput('')
    setRates(null)
    storeRates(null)
  }
  const fillPreset = () => {
    const entry = lookupReferenceModelPrice(selectedPreset)
    if (!entry) return
    setInput(entry.input.toString())
    setOutput(entry.output.toString())
    setCachedInput(
      entry.cachedInput === null ? '' : entry.cachedInput.toString(),
    )
  }
  return (
    <section className="token-cost pf-card" aria-labelledby="token-heading">
      <div className="pf-card-head">
        <span className="pf-chip" aria-hidden="true">
          <Coins size={16} />
        </span>
        <h2 id="token-heading">Token usage and cost</h2>
      </div>
      <div className="metric-strip">
        <div>
          <span className="pf-chip" aria-hidden="true">
            <ArrowDownToLine size={16} />
          </span>
          <span className="pf-label">Input tokens</span>
          <strong>
            {noCompleteUsage ? (
              'Unavailable'
            ) : noReplies ? (
              <NoValue />
            ) : (
              formatTokens(totals.input)
            )}
          </strong>
        </div>
        <div>
          <span className="pf-chip" aria-hidden="true">
            <ArrowUpFromLine size={16} />
          </span>
          <span className="pf-label">Output tokens</span>
          <strong>
            {noCompleteUsage ? (
              'Unavailable'
            ) : noReplies ? (
              <NoValue />
            ) : (
              formatTokens(totals.output)
            )}
          </strong>
        </div>
        <div>
          <span className="pf-chip" aria-hidden="true">
            <Coins size={16} />
          </span>
          <span className="pf-label">Estimated cost</span>
          <strong
            className={rates && totals.measured > 0 ? undefined : 'pf-text'}
          >
            {!rates
              ? 'Add your rates'
              : totals.measured === 0
                ? 'No complete usage'
                : formatEstimatedCost(estimateCost(totals, rates))}
          </strong>
        </div>
      </div>
      <p className="table-note">
        Covers {totals.measured} completed{' '}
        {totals.measured === 1 ? 'reply' : 'replies'} in this tab
        {totals.missing
          ? ` (${totals.missing} didn\u2019t report complete token counts)`
          : ''}
        . Output includes reasoning tokens; failed, stopped, or timed-out calls
        aren&apos;t counted.
      </p>
      <div className="pf-panel">
        <h3 className="pf-panel-title">Your rates</h3>
        <form
          className="rate-form"
          onSubmit={(event) => {
            event.preventDefault()
            apply()
          }}
        >
          <label>
            Input rate per 1M tokens
            <input
              inputMode="decimal"
              value={input}
              onChange={(event) => setInput(event.target.value)}
              placeholder="From your price sheet"
            />
          </label>
          <label>
            Output rate per 1M tokens
            <input
              inputMode="decimal"
              value={output}
              onChange={(event) => setOutput(event.target.value)}
              placeholder="From your price sheet"
            />
          </label>
          <label>
            Cached input rate per 1M tokens
            <input
              inputMode="decimal"
              value={cachedInput}
              onChange={(event) => setCachedInput(event.target.value)}
              placeholder="Optional (defaults to input rate)"
            />
          </label>
          <div className="rate-actions">
            <button
              type="submit"
              disabled={!typed || !input.trim() || !output.trim()}
            >
              Use rates
            </button>
            {rates && (
              <button type="button" className="inline-link" onClick={clear}>
                Clear
              </button>
            )}
          </div>
        </form>
        <p className="table-note">
          Saved only in this browser and never auto-applied. Uses your rates (in
          your currency) across all models, pricing cached input at the optional
          cached rate or the input rate — for estimation only, not invoiced
          spend.
        </p>
      </div>
      <details className="reference-prices">
        <summary>
          Azure reference list prices ({REFERENCE_PRICE_SNAPSHOT.region},{' '}
          {REFERENCE_PRICE_SNAPSHOT.deploymentType},{' '}
          {REFERENCE_PRICE_SNAPSHOT.retrievedOn})
        </summary>
        <div className="reference-prices-body">
          <div className="reference-preset-row">
            <label>
              Reference model preset
              <select
                value={selectedPreset}
                onChange={(event) => setSelectedPreset(event.target.value)}
              >
                {REFERENCE_MODEL_PRICES.map((entry) => (
                  <option key={entry.model} value={entry.model}>
                    {entry.model} ({formatRate(entry.input)} /{' '}
                    {entry.cachedInput === null
                      ? 'no cache rate'
                      : formatRate(entry.cachedInput)}{' '}
                    / {formatRate(entry.output)})
                    {entry.routedByDefault ? ' — routed' : ''}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              className="reference-fill-btn"
              onClick={fillPreset}
            >
              Fill rates
            </button>
          </div>
          {referenceSummary.rows.length > 0 ? (
            <>
              <div className="request-table-wrap">
                <table
                  className="request-table reference-cost-table"
                  aria-label="Per-model reference estimate"
                >
                  <thead>
                    <tr>
                      <th scope="col">Deployment</th>
                      <th scope="col">Model</th>
                      <th scope="col">Calls</th>
                      <th scope="col">Tokens (in / out)</th>
                      <th scope="col">Ref. est. (USD)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {referenceSummary.rows.map((row) => (
                      <tr key={`${row.deployment}::${row.model}`}>
                        <td>
                          <code className="model-code">{row.deployment}</code>
                        </td>
                        <td>
                          <code className="model-code">{row.model}</code>
                        </td>
                        <td className="model-numeric">{row.calls}</td>
                        <td className="model-numeric">
                          {formatTokens(row.inputTokens)} /{' '}
                          {formatTokens(row.outputTokens)}
                        </td>
                        <td className="model-numeric">
                          {formatUsd(row.totalCostUsd)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="table-note">
                Per-model reference total across {referenceSummary.pricedCalls}{' '}
                attributed{' '}
                {referenceSummary.pricedCalls === 1 ? 'call' : 'calls'}:{' '}
                <strong>{formatUsd(referenceSummary.totalCostUsd)}</strong>
                {referenceSummary.routingFeeUsd > 0
                  ? ` (includes ${formatUsd(referenceSummary.routingFeeUsd)} Model Router fee at ${formatRate(REFERENCE_PRICE_SNAPSHOT.routerFeePerMillionInputUsd)}/1M input tokens)`
                  : ''}
                .
                {referenceSummary.unpricedModels.length > 0
                  ? ` Unpriced model(s) not in the ${REFERENCE_PRICE_SNAPSHOT.retrievedOn} GA snapshot: ${referenceSummary.unpricedModels.join(', ')}.`
                  : ''}
                {referenceSummary.unattributedRequests > 0
                  ? ` ${referenceSummary.unattributedRequests} ${referenceSummary.unattributedRequests === 1 ? 'call' : 'calls'} had no single attributable model.`
                  : ''}
                {referenceSummary.missingUsageCalls > 0
                  ? ` ${referenceSummary.missingUsageCalls} ${referenceSummary.missingUsageCalls === 1 ? 'call' : 'calls'} lacked complete token counts.`
                  : ''}
              </p>
            </>
          ) : (
            <p className="table-note">
              Per-model reference estimates appear automatically once completed
              requests report an underlying model (for example, direct library
              previews routed through <code>model-router</code>).
              {referenceSummary.unpricedModels.length > 0
                ? ` Unpriced model(s): ${referenceSummary.unpricedModels.join(', ')}.`
                : ''}
            </p>
          )}
          <h4 className="reference-subhead">
            Voice Live reference list rates ({REFERENCE_PRICE_SNAPSHOT.region},{' '}
            {REFERENCE_PRICE_SNAPSHOT.retrievedOn})
          </h4>
          <ul className="cost-list">
            {VOICE_LIVE_REFERENCE_PRICES.map((voice) => (
              <li key={voice.model}>
                <code>{voice.model}</code>{' '}
                {voice.audioPerHourUsd !== null
                  ? `(${formatRate(voice.audioPerHourUsd)} / hour audio; API ${voice.apiVersion})`
                  : `(text ${formatRate(voice.textInput ?? 0)} / ${formatRate(voice.textCachedInput ?? 0)} / ${formatRate(voice.textOutput ?? 0)}, audio ${formatRate(voice.audioInput ?? 0)} / ${formatRate(voice.audioCachedInput ?? 0)} / ${formatRate(voice.audioOutput ?? 0)} per 1M tokens; version ${voice.version})`}
              </li>
            ))}
          </ul>
          <p className="table-note">
            Snapshot from Azure Retail Prices API (
            {REFERENCE_PRICE_SNAPSHOT.currency},{' '}
            {REFERENCE_PRICE_SNAPSHOT.deploymentType},{' '}
            {REFERENCE_PRICE_SNAPSHOT.region},{' '}
            {REFERENCE_PRICE_SNAPSHOT.retrievedOn}). Reference estimates only —
            not live billing quotes or enterprise discounts.
          </p>
        </div>
      </details>
      <div className="pf-panel">
        <h3 className="pf-panel-title">What costs money in the Lab</h3>
        <ul className="cost-list">
          {billable.map(([label, detail]) => (
            <li key={label}>
              <strong>{label}</strong> {detail}
            </li>
          ))}
        </ul>
      </div>
      <p className="table-note" id="budget-alert-status">
        For monthly estimates, use the calculator in{' '}
        <code>cost-comparison/</code> in the repository.{' '}
        {budgetAlerts
          ? 'A monthly Azure budget on the Lab resource group emails alerts at 50%, 80% and 100% of the amount, and when spend is forecast to pass it. Budget alerts can arrive hours after the spend and don\u2019t stop anything.'
          : 'Azure budget alerts aren\u2019t set up for this Lab. An operator can turn them on; see \u201cBudget alerts\u201d in docs/lab-diagnostics.md.'}
      </p>
    </section>
  )
}
