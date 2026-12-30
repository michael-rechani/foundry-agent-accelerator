import { useId } from 'react'
import type { ChartTone, LineBox } from './geometry'
import {
  MIN_SERIES_POINTS,
  measuredCount,
  seriesLayout,
  type TimeSeries,
} from './timeseries'

export type SeriesSparklineProps = {
  // What the values are, for example "Pass rate over the range".
  label: string
  // When each value was measured, oldest first, so uneven gaps stay uneven.
  times: number[]
  // One value per time, or null where it was not measured. A null leaves a gap.
  values: (number | null)[]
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

// A small line over time with a dot on the last measured value. With fewer than three measured values it draws nothing.
export function SeriesSparkline({
  label,
  times,
  values,
  format,
  tone = 'teal',
  clamp,
}: SeriesSparklineProps) {
  const gradient = `ev-sp-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  if (measuredCount(values) < MIN_SERIES_POINTS) return null
  const series: TimeSeries = { id: 'spark', name: label, tone, values }
  const layout = seriesLayout(times, [series], BOX, { clamp })
  const dots = layout.series[0].dots
  const last = dots[dots.length - 1]
  const measured = values.filter((value): value is number => value !== null)
  return (
    <svg
      className={`ev-spark ev-tone-${tone}`}
      viewBox={`0 0 ${BOX.width} ${BOX.height}`}
      role="img"
      aria-label={`${label}: ${measured.length} values, latest ${format(measured[measured.length - 1])}.`}
    >
      {layout.series[0].area && (
        <>
          <defs>
            <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
              <stop className="ev-lc-stop-top" offset="0%" />
              <stop className="ev-lc-stop-bottom" offset="100%" />
            </linearGradient>
          </defs>
          <path
            className="ev-spark-area"
            d={layout.series[0].area}
            fill={`url(#${gradient})`}
          />
        </>
      )}
      <path
        className="ev-spark-line"
        d={layout.series[0].line}
        pathLength="1"
      />
      <circle className="ev-lc-halo" cx={last.x} cy={last.y} r="6" />
      <circle className="ev-spark-dot" cx={last.x} cy={last.y} r="2.6" />
    </svg>
  )
}
