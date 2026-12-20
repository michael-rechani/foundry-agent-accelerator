import type { ReactNode } from 'react'
import { barPercent, type ChartTone } from './geometry'

export type BarListItem = {
  key: string
  // What the row is called. Use a ReactNode for a name with a tag beside it.
  label: ReactNode
  // Small print under the label.
  detail?: ReactNode
  // The measured value, or null when the report did not measure it. A null is shown as such, never as an empty bar of zero.
  value: number | null
  // The value written out, for example "86%".
  valueText: string
  // A tick on the bar, for example where the reference setup sits.
  marker?: { value: number; label: string; text: string } | null
  tone?: ChartTone
  // Anything to show at the end of the row, such as a DeltaPill.
  trailing?: ReactNode
}

export type BarListProps = {
  // The name of the list, for assistive technology.
  label: string
  items: BarListItem[]
  // The value a full bar stands for. Defaults to the largest value or marker in the list.
  max?: number
  tone?: ChartTone
  // Shown in place of a value that was not measured.
  missingText?: string
}

// A compact horizontal bar chart. It is a plain list: every row reads as its label, value and marker in text.
export function BarList({
  label,
  items,
  max,
  tone = 'teal',
  missingText = 'Not measured',
}: BarListProps) {
  const seen = items.flatMap((item) => [
    ...(item.value === null ? [] : [item.value]),
    ...(item.marker ? [item.marker.value] : []),
  ])
  const full = max ?? (seen.length ? Math.max(...seen) : 1)
  return (
    <ul className="ev-bars" aria-label={label}>
      {items.map((item) => (
        <li key={item.key} className="ev-bars-row">
          <div className="ev-bars-name">
            <span className="ev-bars-label">{item.label}</span>
            {item.detail && (
              <span className="ev-bars-detail">{item.detail}</span>
            )}
          </div>
          <svg
            className={`ev-bars-svg ev-tone-${item.tone ?? tone}`}
            height="10"
            aria-hidden="true"
          >
            <rect className="ev-bars-track" width="100%" height="10" rx="3" />
            {item.value !== null && (
              <rect
                className="ev-bars-fill"
                width={`${barPercent(item.value, full)}%`}
                height="10"
                rx="3"
              />
            )}
            {item.marker && (
              <rect
                className="ev-bars-marker"
                x={`${barPercent(item.marker.value, full)}%`}
                y="-2"
                width="2"
                height="14"
              />
            )}
          </svg>
          <span className="ev-bars-value ev-mono">
            {item.value === null ? (
              <span className="ev-missing">{missingText}</span>
            ) : (
              item.valueText
            )}
          </span>
          {item.marker && (
            <span className="visually-hidden">
              {`${item.marker.label}: ${item.marker.text}`}
            </span>
          )}
          {item.trailing && (
            <span className="ev-bars-trailing">{item.trailing}</span>
          )}
        </li>
      ))}
    </ul>
  )
}
