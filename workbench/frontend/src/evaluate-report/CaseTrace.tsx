import { ListTree } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { TraceView } from '../chat/trace/TraceView'
import { categoryTitles, type ExperimentConfig } from '../experiments'
import type { ExperimentResult } from '../experiments'
import { buildCaseTrace, caseTraceContext } from './case-trace'
import {
  caseSubject,
  runsSentence,
  statusLabels,
  type CaseOutcome,
} from './report-model'
import { CaseId } from './CaseId'

// One case that did not pass: its summary and reasons, and a button that opens
// its step-by-step trace under the row.
export function CaseRow({
  row,
  setup,
  result,
}: {
  row: CaseOutcome
  setup: ExperimentConfig
  result: ExperimentResult | null
}) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const button = useRef<HTMLButtonElement>(null)
  const root = useRef<HTMLDivElement>(null)
  const kind = categoryTitles[row.category] ?? row.category
  const trace = useMemo(
    () =>
      open ? buildCaseTrace(row, caseTraceContext(setup, result, kind)) : null,
    [open, row, setup, result, kind],
  )
  // Escape closes the trace and returns focus to its button.
  useEffect(() => {
    const element = root.current
    if (!open || !element) return
    const close = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.stopPropagation()
      setOpen(false)
      button.current?.focus()
    }
    element.addEventListener('keydown', close)
    return () => element.removeEventListener('keydown', close)
  }, [open])
  return (
    <div ref={root}>
      <div className="ev-case-row">
        <details className="ev-case">
          <summary>
            <CaseId className="ev-case-id" id={row.caseId} />
            <span className="ev-case-kind">{kind}</span>
            <span className={`ev-status ev-status-${row.status}`}>
              {statusLabels[row.status]}
            </span>
          </summary>
          <div className="ev-case-body">
            <p>{runsSentence(row, result?.repeats ?? 0)}</p>
            {row.reasons.length > 0 ? (
              <ul className="ev-list">
                {row.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            ) : (
              <p className="ev-quiet">The report gives no reason.</p>
            )}
          </div>
        </details>
        <button
          ref={button}
          type="button"
          className="ev-trace-button"
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={`${open ? 'Hide' : 'View'} trace of ${caseSubject(row.caseId)}`}
          onClick={() => setOpen((value) => !value)}
        >
          <ListTree size={13} aria-hidden="true" />
          {open ? 'Hide trace' : 'View trace'}
        </button>
      </div>
      <div
        id={panelId}
        className="ev-case-trace"
        role="region"
        aria-label={`Trace of ${caseSubject(row.caseId)}`}
        hidden={!open}
      >
        {trace && (
          <TraceView
            trace={trace}
            title={`Trace of ${caseSubject(row.caseId)}`}
          />
        )}
      </div>
    </div>
  )
}
