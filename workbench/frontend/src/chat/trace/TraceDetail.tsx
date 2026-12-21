import { formatEstimatedCost } from '../../token-usage'
import { kindIcons, kindLabels } from './trace-icons'
import {
  formatTraceDuration,
  type TraceBasis,
  type TraceStep,
} from './trace-model'

const basisText: Record<TraceBasis, string> = {
  measured: 'Reported by the Lab',
  derived: 'Worked out from reported timings',
  average: 'Average over the cases of the run',
  none: 'Not recorded',
}

const receiptText = {
  verified: 'Verified',
  unverified: 'Not verified',
  stored: 'Saved with the conversation',
} as const

type Row = { label: string; value: string; mono?: boolean; hood?: boolean }

function Rows({ rows }: { rows: Row[] }) {
  return (
    <dl className="trace-kv">
      {rows.map((row) => (
        <div
          key={row.label}
          className={`trace-kv-row${row.hood ? ' hood-only' : ''}`}
        >
          <dt>{row.label}</dt>
          <dd className={row.mono ? 'is-mono' : undefined}>{row.value}</dd>
        </div>
      ))}
    </dl>
  )
}

const count = (value: number | null | undefined) =>
  value == null ? 'Not reported' : value.toLocaleString('en-US')

export function TraceDetail({ step }: { step: TraceStep }) {
  const Icon = kindIcons[step.kind]
  const overview: Row[] = [{ label: 'Type', value: kindLabels[step.kind] }]
  if (step.model)
    overview.push({ label: 'Model', value: step.model, mono: true })
  overview.push(
    {
      label: 'Start offset',
      value:
        step.startMs == null
          ? 'Not recorded'
          : formatTraceDuration(step.startMs),
      mono: true,
    },
    {
      label: 'Duration',
      value:
        step.durationMs == null
          ? 'Not recorded'
          : formatTraceDuration(step.durationMs),
      mono: true,
    },
    { label: 'Status', value: step.statusLabel },
  )

  const usage = step.usage
  const showUsage = usage != null || step.costUsd != null
  const tokens: Row[] = [
    { label: 'Input tokens', value: count(usage?.input_tokens), mono: true },
    { label: 'Output tokens', value: count(usage?.output_tokens), mono: true },
  ]
  if (usage?.cached_tokens != null) {
    tokens.push({
      label: 'Cached input',
      value: count(usage.cached_tokens),
      mono: true,
    })
  }
  if (usage?.reasoning_tokens != null) {
    tokens.push({
      label: 'Reasoning tokens',
      value: count(usage.reasoning_tokens),
      mono: true,
    })
  }
  tokens.push({
    label: 'Cost at list price',
    value:
      step.costUsd == null ? 'Not reported' : formatEstimatedCost(step.costUsd),
    mono: true,
  })

  const receipt = step.receipt
  const receiptRows: Row[] = receipt
    ? [
        { label: 'Result', value: receiptText[receipt.state] },
        ...(receipt.target
          ? [{ label: 'Target', value: receipt.target, mono: true }]
          : []),
        { label: 'Tool', value: receipt.tool, mono: true, hood: true },
        ...(receipt.callId
          ? [
              {
                label: 'Call id',
                value: receipt.callId,
                mono: true,
                hood: true,
              },
            ]
          : []),
      ]
    : []

  return (
    <section
      className="trace-detail"
      aria-label={`Details for ${step.name}`}
      data-status={step.status}
    >
      <header className="trace-detail-head">
        <Icon size={15} aria-hidden="true" />
        <h4>{step.name}</h4>
        <span className={`trace-badge status-${step.status}`}>
          <span
            className={`trace-dot status-${step.status}`}
            aria-hidden="true"
          />
          {step.statusLabel}
        </span>
      </header>
      {step.detail && <p className="trace-detail-note">{step.detail}</p>}
      <details className="trace-section" open>
        <summary>Overview</summary>
        <Rows rows={overview} />
      </details>
      {showUsage && (
        <details className="trace-section" open>
          <summary>Tokens and cost</summary>
          <Rows rows={tokens} />
        </details>
      )}
      {receipt && (
        <details className="trace-section" open>
          <summary>Tool receipt</summary>
          <Rows rows={receiptRows} />
        </details>
      )}
      <details className="trace-section">
        <summary>Where the timing comes from</summary>
        <Rows
          rows={[
            { label: 'Start', value: basisText[step.startBasis] },
            { label: 'Duration', value: basisText[step.durationBasis] },
          ]}
        />
      </details>
    </section>
  )
}
