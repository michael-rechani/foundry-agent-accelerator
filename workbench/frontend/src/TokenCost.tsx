import { useEffect, useState } from 'react'
import { ArrowDownToLine, ArrowUpFromLine, Coins } from 'lucide-react'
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

export function TokenCost({
  usages,
  budgetAlerts = false,
}: {
  usages: (Usage | null)[]
  budgetAlerts?: boolean
}) {
  const totals = totalUsage(usages)
  const noCompleteUsage = totals.measured === 0 && totals.missing > 0
  const [rates, setRates] = useState<Rates | null>(() => loadRates())
  const [input, setInput] = useState(() => rates?.input.toString() ?? '')
  const [output, setOutput] = useState(() => rates?.output.toString() ?? '')
  const [cachedInput, setCachedInput] = useState(
    () => rates?.cachedInput?.toString() ?? '',
  )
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
  return (
    <section className="token-cost" aria-labelledby="token-heading">
      <h2 className="request-heading" id="token-heading">
        Token usage and cost
      </h2>
      <div className="metric-strip">
        <div>
          <ArrowDownToLine size={18} />
          <span>Input tokens</span>
          <strong>
            {noCompleteUsage ? 'Unavailable' : formatTokens(totals.input)}
          </strong>
        </div>
        <div>
          <ArrowUpFromLine size={18} />
          <span>Output tokens</span>
          <strong>
            {noCompleteUsage ? 'Unavailable' : formatTokens(totals.output)}
          </strong>
        </div>
        <div>
          <Coins size={18} />
          <span>Estimated cost</span>
          <strong>
            {!rates
              ? 'Add your rates'
              : totals.measured === 0
                ? 'No complete usage'
                : formatEstimatedCost(estimateCost(totals, rates))}
          </strong>
        </div>
      </div>
      <p className="table-note">
        Totals cover {totals.measured} completed{' '}
        {totals.measured === 1 ? 'reply' : 'replies'} in this tab
        {totals.missing
          ? `; ${totals.missing} did not report complete token counts and are not counted`
          : ''}
        . Output includes reasoning tokens. A coordinator&apos;s count may not
        include the specialists it calls. Failed, stopped, or timed-out requests
        can still incur charges and aren&apos;t included.
      </p>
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
      </form>
      <p className="table-note">
        The Lab doesn&apos;t include prices. Rates you enter stay in this
        browser. The same input and output rates apply to all models, even when
        their prices differ or Model Router selects different models. The
        estimate uses your rates&apos; currency, prices cached input at your
        optional cached input rate (or the full input rate if left blank), and
        isn&apos;t invoiced spend.
      </p>
      <h3 className="cost-heading">What costs money in the Lab</h3>
      <ul className="cost-list">
        {billable.map(([label, detail]) => (
          <li key={label}>
            <strong>{label}</strong> {detail}
          </li>
        ))}
      </ul>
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
