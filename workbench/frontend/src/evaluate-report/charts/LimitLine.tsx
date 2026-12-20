import type { Threshold } from './geometry'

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
      <text x={right} y={y - 7 < top ? y + 14 : y - 7} textAnchor="end">
        {text}
      </text>
    </g>
  )
}
