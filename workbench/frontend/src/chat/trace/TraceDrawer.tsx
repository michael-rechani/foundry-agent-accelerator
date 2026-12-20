import { ListTree } from 'lucide-react'
import { useId, useMemo, useState } from 'react'
import type { Turn } from '../../conversation-types'
import { TraceView } from './TraceView'
import { buildTrace } from './trace-model'
import './trace.css'

// The chat mount point: a button under an answer that opens its trace in place.
export function TraceDrawer({
  turn,
  agentLabels,
}: {
  turn: Turn
  agentLabels?: Record<string, string>
}) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const trace = useMemo(
    () =>
      open
        ? buildTrace(
            { result: turn.result, stored: turn.stored },
            { agentLabels },
          )
        : null,
    [open, turn.result, turn.stored, agentLabels],
  )
  return (
    <div className={`trace-drawer${open ? ' is-open' : ''}`}>
      <button
        type="button"
        className="trace-open"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
      >
        <ListTree size={13} aria-hidden="true" />
        {open ? 'Hide trace' : 'Trace'}
      </button>
      <div id={panelId} hidden={!open}>
        {trace && <TraceView trace={trace} title="Trace of this answer" />}
      </div>
    </div>
  )
}
