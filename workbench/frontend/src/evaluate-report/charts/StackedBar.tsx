import { segmentShares, type ChartTone, type Segment } from './geometry'

export type StackedBarProps = {
  // The name of the bar, for assistive technology.
  label: string
  // The parts of the whole. A part with a value of zero is left out.
  segments: Segment[]
  // Writes a count as text. Defaults to a whole number.
  format?: (value: number) => string
  // Draws the bar alone, for a small space. Its text alternative is then its aria-label.
  compact?: boolean
  // Writes the legend names in monospace, for ids such as model names.
  mono?: boolean
}

const whole = (value: number) => Math.round(value).toLocaleString('en-US')
const share = (fraction: number) => `${Number((fraction * 100).toFixed(1))}%`

// One bar split into shares, with a legend that gives each part's name, count and share.
// The legend is a plain list, so the same facts are available as text.
export function StackedBar({
  label,
  segments,
  format = whole,
  compact = false,
  mono = false,
}: StackedBarProps) {
  const parts = segmentShares(segments)
  if (!parts.length) return null
  const bar = (
    <svg
      className="ev-stack-svg"
      height={compact ? 6 : 12}
      role={compact ? 'img' : undefined}
      aria-label={
        compact
          ? `${label}: ${parts.map((part) => `${format(part.value)} ${part.label}`).join(', ')}`
          : undefined
      }
      aria-hidden={compact ? undefined : true}
    >
      {parts.map((part) => (
        <rect
          key={part.key}
          className={`ev-stack-seg ev-tone-${part.tone}`}
          x={`${part.start}%`}
          width={`${part.width}%`}
          height={compact ? 6 : 12}
        >
          <title>{`${part.label}: ${format(part.value)} (${share(part.share)})`}</title>
        </rect>
      ))}
    </svg>
  )
  if (compact) return <span className="ev-stack ev-stack-compact">{bar}</span>
  return (
    <div className="ev-stack">
      {bar}
      <ul className="ev-stack-legend" aria-label={label}>
        {parts.map((part) => (
          <li key={part.key}>
            <span
              className={`ev-dot ev-tone-${part.tone}`}
              aria-hidden="true"
            />
            <span className={mono ? 'ev-mono ev-stack-name' : 'ev-stack-name'}>
              {part.label}
            </span>
            <span className="ev-stack-count ev-mono">{format(part.value)}</span>
            <span className="ev-stack-share ev-mono">{share(part.share)}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

export type { ChartTone, Segment }
