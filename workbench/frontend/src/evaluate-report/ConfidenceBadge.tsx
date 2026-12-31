import { useEffect, useId, useRef, useState } from 'react'
import {
  metricStatusLabels,
  type Confidence,
  type MetricBasis,
} from './report-model'

// A small badge whose detail opens beside it and closes on Escape or a click away.
function DetailBadge({
  text,
  label,
  about,
  lines,
  caution = false,
  title,
}: {
  text: string
  label: string
  about: string
  lines: string[]
  caution?: boolean
  title?: string
}) {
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
        className={`ev-tag ev-tag-button${caution ? ' ev-tag-caution' : ''}`}
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        aria-label={label}
        title={title}
        onClick={() => setOpen((value) => !value)}
      >
        {text}
      </button>
      {open && (
        <div
          id={panelId}
          role="group"
          aria-label={about}
          className="ev-popover"
        >
          {lines.map((line) => (
            <p key={line}>{line}</p>
          ))}
        </div>
      )}
    </span>
  )
}

// Says how much the numbers rest on.
export const ConfidenceBadge = ({ confidence }: { confidence: Confidence }) => (
  <DetailBadge
    text={confidence.badge}
    label={`Sample size: ${confidence.badge}`}
    about="About the sample size"
    lines={confidence.lines}
    caution={confidence.small}
  />
)

// Says whether one number was measured, estimated or left out, and why. The reason also shows on hover.
export const BasisBadge = ({
  metric,
  basis,
}: {
  metric: string
  basis: MetricBasis
}) => (
  <DetailBadge
    text={metricStatusLabels[basis.status]}
    label={`${metric}: ${metricStatusLabels[basis.status]}`}
    about={`Where ${metric.toLowerCase()} comes from`}
    lines={[basis.reason]}
    caution={basis.status === 'unverified'}
    title={basis.reason}
  />
)
