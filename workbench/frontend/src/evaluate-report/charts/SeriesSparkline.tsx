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
      <path
        className="ev-spark-line"
        d={layout.series[0].line}
        pathLength="1"
      />
      <circle className="ev-spark-dot" cx={last.x} cy={last.y} r="2.6" />
    </svg>
  )
}
