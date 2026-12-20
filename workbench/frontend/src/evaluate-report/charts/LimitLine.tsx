import type { Threshold } from './geometry'

// About the width of one character of the 11 px label, in chart units.
const LIMIT_CHAR = 6.6

type Props = {
  threshold: Threshold
  // Where the limit sits on the y axis, in the chart's own units.
  y: number
  left: number
  right: number
  top: number
  floor: number
  text: string
}

// The dashed limit line with its label. When `better` is set, the side of the line that counts as good gets a faint tint.
export function LimitLine({
  threshold,
  y,
  left,
  right,
  top,
  floor,
  text,
}: Props) {
  const above = threshold.better === 'above'
  // The label hangs from the right end of the line; one too long for the line starts at the left end instead, so it stays inside the chart.
  const fits = text.length * LIMIT_CHAR <= right - left
  const zone =
    threshold.better === undefined
      ? null
      : above
        ? { y: top, height: Math.max(0, y - top) }
        : { y, height: Math.max(0, floor - y) }
  return (
    <g className="ev-lc-limit">
      {zone && (
        <rect
          className="ev-lc-zone"
          x={left}
          y={zone.y}
          width={right - left}
          height={zone.height}
        />
      )}
      <line x1={left} x2={right} y1={y} y2={y} />
      <text
        x={fits ? right : left}
        y={y - 7 < top ? y + 14 : y - 7}
        textAnchor={fits ? 'end' : 'start'}
      >
        {text}
      </text>
    </g>
  )
}
