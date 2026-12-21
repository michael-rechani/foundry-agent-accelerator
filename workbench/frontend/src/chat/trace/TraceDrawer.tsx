import { ListTree } from 'lucide-react'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import type { Turn } from '../../conversation-types'
import { TraceView } from './TraceView'
import { buildTrace } from './trace-model'
import './trace.css'

function scrollParentOf(element: HTMLElement): HTMLElement | null {
  for (
    let parent = element.parentElement;
    parent;
    parent = parent.parentElement
  ) {
    const { overflowY } = getComputedStyle(parent)
    if (overflowY === 'auto' || overflowY === 'scroll') return parent
  }
  return null
}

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
  const drawerRef = useRef<HTMLDivElement>(null)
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
  // Bring a newly opened trace into view; a trace taller than the thread starts at its top.
  useEffect(() => {
    const drawer = drawerRef.current
    if (!open || !drawer) return
    const scroller = scrollParentOf(drawer)
    if (!scroller) return
    const box = drawer.getBoundingClientRect()
    const view = scroller.getBoundingClientRect()
    if (box.top >= view.top && box.bottom <= view.bottom) return
    drawer.scrollIntoView({
      block: box.height > view.height ? 'start' : 'nearest',
      behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
        ? 'auto'
        : 'smooth',
    })
  }, [open])
  return (
    <div ref={drawerRef} className={`trace-drawer${open ? ' is-open' : ''}`}>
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
