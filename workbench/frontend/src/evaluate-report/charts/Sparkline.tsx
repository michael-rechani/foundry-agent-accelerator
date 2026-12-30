import { useId } from 'react'
import {
  MIN_TREND_POINTS,
  isTrend,
  lineLayout,
  lineSummary,
  type ChartTone,
  type LineBox,
  type LinePoint,
} from './geometry'

export type SparklineProps = {
  // What the values are, for example "Pass rate by repeat".
  label: string
  // The values, left to right, drawn as measured.
  points: LinePoint[]
  format: (value: number) => string
  tone?: ChartTone
  clamp?: [number, number]
}

const BOX: LineBox = {
  width: 104,
  height: 32,
  left: 4,
  right: 6,
  top: 5,
  bottom: 5,
}

// A small line with a dot on its last value, and a soft fill only when its scale starts at zero. With fewer than three values it draws nothing, because two points are not a trend.
export function Sparkline({
  label,
  points,
  format,
  tone = 'teal',
  clamp,
}: SparklineProps) {
  const gradient = `ev-sp-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  if (!isTrend(points, MIN_TREND_POINTS)) return null
  const layout = lineLayout(points, BOX, { clamp })
  const last = layout.dots[layout.dots.length - 1]
  return (
    <svg
      className={`ev-spark ev-tone-${tone}`}
      viewBox={`0 0 ${BOX.width} ${BOX.height}`}
      role="img"
      aria-label={lineSummary(label, points, format)}
    >
      {layout.area && (
        <>
          <defs>
            <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
              <stop className="ev-lc-stop-top" offset="0%" />
              <stop className="ev-lc-stop-bottom" offset="100%" />
            </linearGradient>
          </defs>
          <path
            className="ev-spark-area"
            d={layout.area}
            fill={`url(#${gradient})`}
          />
        </>
      )}
      <path className="ev-spark-line" d={layout.line} pathLength="1" />
      <circle className="ev-lc-halo" cx={last.x} cy={last.y} r="6" />
      <circle className="ev-spark-dot" cx={last.x} cy={last.y} r="2.6" />
    </svg>
  )
}
