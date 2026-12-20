import { useEffect, useId, useRef, useState } from 'react'
import type { Confidence } from './report-model'

// A small badge that says how much the numbers rest on. The detail opens beside it and closes on Escape or a click away.
export function ConfidenceBadge({ confidence }: { confidence: Confidence }) {
  const [open, setOpen] = useState(false)
  const panelId = useId()
  const wrap = useRef<HTMLSpanElement>(null)
  const button = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const outside = (event: MouseEvent) => {
      if (!wrap.current?.contains(event.target as Node)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.stopPropagation()
      setOpen(false)
      button.current?.focus()
    }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  return (
    <span ref={wrap} className="ev-confidence">
      <button
        ref={button}
        type="button"
        className={`ev-tag ev-tag-button${confidence.small ? ' ev-tag-caution' : ''}`}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-label={`Sample size: ${confidence.badge}`}
        onClick={() => setOpen((value) => !value)}
      >
        {confidence.badge}
      </button>
      {open && (
        <div
          id={panelId}
          role="group"
          aria-label="About the sample size"
          className="ev-popover"
        >
          {confidence.lines.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      )}
    </span>
  )
}
