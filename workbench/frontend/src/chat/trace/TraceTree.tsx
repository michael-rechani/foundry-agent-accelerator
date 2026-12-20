import { ChevronRight } from 'lucide-react'
import { useRef, type KeyboardEvent } from 'react'
import { kindIcons } from './trace-icons'
import { nextTreeMove, type TreeKey } from './trace-navigation'
import {
  formatTraceDuration,
  type Trace,
  type TraceStep,
  type TraceTick,
} from './trace-model'

const treeKeys = new Set<string>([
  'ArrowUp',
  'ArrowDown',
  'ArrowLeft',
  'ArrowRight',
  'Home',
  'End',
])

const percent = (ms: number, total: number) =>
  total > 0 ? Math.min(100, Math.max(0, (ms / total) * 100)) : 0

function TraceBar({
  step,
  total,
  ticks,
}: {
  step: TraceStep
  total: number
  ticks: TraceTick[]
}) {
  const start = step.startMs == null ? null : percent(step.startMs, total)
  let bar = null
  if (start != null && step.durationMs != null && step.durationMs > 0) {
    const width = Math.max(percent(step.durationMs, total), 0.8)
    bar = (
      <rect
        className={`trace-bar-fill basis-${step.startBasis}`}
        x={`${Math.min(start, 100 - width)}%`}
        y="1"
        width={`${width}%`}
        height="6"
        rx="2"
      />
    )
  } else if (start != null) {
    const x = `${Math.min(Math.max(start, 0.4), 99.6)}%`
    bar = <line className="trace-bar-mark" x1={x} x2={x} y1="0" y2="8" />
  }
  return (
    <svg className="trace-bar" height="8" aria-hidden="true" focusable="false">
      {ticks.map((tick) => (
        <line
          key={tick.ms}
          className="trace-bar-grid"
          x1={`${percent(tick.ms, total)}%`}
          x2={`${percent(tick.ms, total)}%`}
          y1="0"
          y2="8"
        />
      ))}
      {bar}
    </svg>
  )
}

export function TraceTree({
  trace,
  visible,
  selectedId,
  collapsed,
  describedBy,
  onSelect,
  onToggle,
}: {
  trace: Trace
  visible: TraceStep[]
  selectedId: string
  collapsed: ReadonlySet<string>
  describedBy: string
  onSelect: (id: string) => void
  onToggle: (id: string, expand: boolean) => void
}) {
  const treeRef = useRef<HTMLDivElement>(null)
  const siblings = new Map<string | null, string[]>()
  for (const step of trace.steps) {
    const list = siblings.get(step.parentId) ?? []
    list.push(step.id)
    siblings.set(step.parentId, list)
  }

  const focusRow = (id: string) => {
    const rows = treeRef.current?.querySelectorAll<HTMLElement>('[data-step]')
    rows?.forEach((row) => {
      if (row.dataset.step === id) row.focus()
    })
  }

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    // Keys act on the row that has focus, which may not be the selected one.
    const rowId = event.currentTarget.dataset.step ?? selectedId
    const current = visible.find((step) => step.id === rowId)
    if (event.key === 'Enter' || event.key === ' ') {
      if (current?.childIds.length) {
        event.preventDefault()
        onToggle(current.id, collapsed.has(current.id))
      }
      return
    }
    if (!treeKeys.has(event.key)) return
    event.preventDefault()
    const move = nextTreeMove(visible, collapsed, rowId, event.key as TreeKey)
    if (!move) return
    if (move.toggle) onToggle(move.focusId, move.toggle === 'expand')
    onSelect(move.focusId)
    focusRow(move.focusId)
  }

  return (
    <div className="trace-tree-pane">
      <div className="trace-axis" aria-hidden="true">
        <svg className="trace-axis-scale" height="16" focusable="false">
          {trace.ticks.map((tick) => {
            const at = percent(tick.ms, trace.totalMs)
            return (
              <text
                key={tick.ms}
                className="trace-axis-tick"
                x={`${at}%`}
                y="12"
                textAnchor={at < 6 ? 'start' : at > 94 ? 'end' : 'middle'}
              >
                {tick.label}
              </text>
            )
          })}
        </svg>
      </div>
      <div
        ref={treeRef}
        className="trace-tree"
        role="tree"
        aria-label="Steps in this turn"
        aria-describedby={describedBy}
        tabIndex={-1}
      >
        {visible.map((step) => {
          const Icon = kindIcons[step.kind]
          const group = siblings.get(step.parentId) ?? []
          const expandable = step.childIds.length > 0
          const isCollapsed = collapsed.has(step.id)
          const selected = step.id === selectedId
          return (
            <div
              key={step.id}
              role="treeitem"
              data-step={step.id}
              aria-level={step.depth + 1}
              aria-posinset={group.indexOf(step.id) + 1}
              aria-setsize={group.length}
              aria-selected={selected}
              aria-expanded={expandable ? !isCollapsed : undefined}
              tabIndex={selected ? 0 : -1}
              className={`trace-row kind-${step.kind} status-${step.status}${
                selected ? ' is-selected' : ''
              }${step.id === trace.slowestId ? ' is-slowest' : ''}`}
              onClick={() => onSelect(step.id)}
              onKeyDown={onKeyDown}
            >
              <div
                className={`trace-row-head trace-depth-${Math.min(step.depth, 4)}`}
              >
                <span
                  className={`trace-twisty${expandable ? '' : ' is-leaf'}${
                    isCollapsed ? '' : ' is-open'
                  }`}
                  aria-hidden="true"
                  onClick={
                    expandable
                      ? (event) => {
                          event.stopPropagation()
                          onToggle(step.id, isCollapsed)
                        }
                      : undefined
                  }
                >
                  {expandable && <ChevronRight size={12} />}
                </span>
                <Icon className="trace-icon" size={13} aria-hidden="true" />
                <span className="trace-name">{step.name}</span>
                {step.model && (
                  <span className="trace-chip" title={step.model}>
                    {step.model}
                  </span>
                )}
                <span className="trace-dur">
                  {step.durationMs == null
                    ? '-'
                    : formatTraceDuration(step.durationMs)}
                </span>
                <span
                  className={`trace-dot status-${step.status}`}
                  aria-hidden="true"
                />
                <span className="visually-hidden">{step.statusLabel}</span>
              </div>
              <TraceBar step={step} total={trace.totalMs} ticks={trace.ticks} />
            </div>
          )
        })}
      </div>
    </div>
  )
}
