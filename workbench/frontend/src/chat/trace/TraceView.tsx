import { useId, useMemo, useState } from 'react'
import { formatEstimatedCost } from '../../token-usage'
import { TraceDetail } from './TraceDetail'
import { TraceTree } from './TraceTree'
import { visibleSteps } from './trace-navigation'
import { formatTraceDuration, type Trace } from './trace-model'
import './trace.css'

function textAlternative(trace: Trace): string {
  const lines = trace.steps.map((step) => {
    const start =
      step.startMs == null
        ? 'start not recorded'
        : `starts at ${formatTraceDuration(step.startMs)}`
    const length =
      step.durationMs == null
        ? 'no duration recorded'
        : `lasts ${formatTraceDuration(step.durationMs)}`
    return `${step.name}${step.model ? ` on ${step.model}` : ''}: ${start}, ${length}, ${step.statusLabel}.`
  })
  const duration =
    trace.steps[0]?.durationMs == null
      ? ''
      : ` over ${formatTraceDuration(trace.totalMs)}`
  return `Timeline of ${trace.steps.length} steps${duration}. ${lines.join(' ')}`
}

function Tile({
  label,
  value,
  note,
  tone,
  onClick,
}: {
  label: string
  value: string
  note?: string
  tone?: 'slow'
  onClick?: () => void
}) {
  const body = (
    <>
      <span className="trace-tile-label">{label}</span>
      <span className="trace-tile-value">{value}</span>
      {note && <span className="trace-tile-note">{note}</span>}
    </>
  )
  return onClick ? (
    <button
      type="button"
      className={`trace-tile is-action${tone ? ` tone-${tone}` : ''}`}
      onClick={onClick}
    >
      {body}
    </button>
  ) : (
    <div className="trace-tile">{body}</div>
  )
}

// Pure view of one turn's trace. Build the data with buildTrace(); the same
// component can show a single test case anywhere a Trace is available.
export function TraceView({
  trace,
  title = 'Trace',
}: {
  trace: Trace
  title?: string
}) {
  const headingId = useId()
  const altId = useId()
  const [selectedId, setSelectedId] = useState(trace.steps[0]?.id ?? '')
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(
    () => new Set(),
  )
  const visible = useMemo(
    () => visibleSteps(trace, collapsed),
    [trace, collapsed],
  )
  const selected =
    trace.steps.find((step) => step.id === selectedId) ?? trace.steps[0]
  const slowest = trace.steps.find((step) => step.id === trace.slowestId)
  const average = trace.scope === 'average'
  const hasTime = trace.steps[0]?.durationMs != null

  const toggle = (id: string, expand: boolean) =>
    setCollapsed((current) => {
      const next = new Set(current)
      if (expand) next.delete(id)
      else next.add(id)
      return next
    })

  if (!selected) return null
  return (
    <section className="trace-view" aria-labelledby={headingId}>
      <h3 id={headingId} className="visually-hidden">
        {title}
      </h3>
      <div className="trace-kpis">
        <Tile
          label={average ? 'Run median time' : 'Total time'}
          value={hasTime ? formatTraceDuration(trace.totalMs) : 'Not reported'}
        />
        <Tile
          label="Model calls"
          value={
            trace.modelCalls == null ? 'Not reported' : String(trace.modelCalls)
          }
        />
        <Tile
          label={average ? 'Average tokens per case' : 'Tokens'}
          value={
            trace.tokens == null
              ? 'Not reported'
              : trace.tokens.toLocaleString('en-US')
          }
        />
        <Tile
          label={average ? 'Average cost at list price' : 'Cost at list price'}
          value={
            trace.costUsd == null
              ? 'Not reported'
              : `${trace.costPartial ? 'At least ' : ''}${formatEstimatedCost(trace.costUsd)}`
          }
        />
        <Tile
          label="Slowest step"
          value={slowest ? slowest.name : 'None stands out'}
          note={
            slowest?.durationMs != null
              ? formatTraceDuration(slowest.durationMs)
              : undefined
          }
          tone={slowest ? 'slow' : undefined}
          onClick={
            slowest
              ? () => {
                  setSelectedId(slowest.id)
                  setCollapsed(new Set())
                }
              : undefined
          }
        />
      </div>
      <p id={altId} className="visually-hidden">
        {textAlternative(trace)}
      </p>
      <div className="trace-panes">
        <TraceTree
          trace={trace}
          visible={visible}
          selectedId={selected.id}
          collapsed={collapsed}
          describedBy={altId}
          onSelect={setSelectedId}
          onToggle={toggle}
        />
        <TraceDetail step={selected} />
      </div>
      {trace.notes.length > 0 && (
        <ul className="trace-notes">
          {trace.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
    </section>
  )
}
