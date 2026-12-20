import { useId, useRef, useState, type KeyboardEvent } from 'react'
import { statusWords, type LineBox, type Threshold } from './geometry'
import {
  MIN_SERIES_POINTS,
  axisLabel,
  measuredCount,
  seriesLayout,
  seriesSummary,
  type TimeMoment,
  type TimeSeries,
} from './timeseries'
import { ChartLowData } from './LineChart'
import { LimitLine } from './LimitLine'

export type TimeSeriesChartProps = {
  // The name of the chart. It is also what a screen reader hears first.
  title: string
  // The runs or days along the time axis, oldest first.
  moments: TimeMoment[]
  // One or more lines. Each has one value per moment, or null where it was not measured.
  series: TimeSeries[]
  format: (value: number) => string
  // A dashed limit line, for example the readiness limit.
  threshold?: Threshold | null
  clamp?: [number, number]
  // Called with the moment's key when a point is clicked, or when Enter or Space is pressed on it.
  onSelect?: (key: string) => void
  // The name of what a click opens, for example "Open the report".
  selectLabel?: string
  // A line of small print under the chart.
  note?: string
  // Replaces the sentence that says why a line is not drawn.
  lowDataText?: string
  emptyText?: string
  // True when the chart sits in a full-width card.
  wide?: boolean
}

const NARROW_BOX: LineBox = {
  width: 640,
  height: 230,
  left: 48,
  right: 16,
  top: 18,
  bottom: 32,
}
// A card that spans the page gets a wider box, so text keeps about the same size as in the narrow cards.
const WIDE_BOX: LineBox = { ...NARROW_BOX, width: 1040 }
const CHAR = 6.6
const LINE = 14

// Several lines over time. Points sit where their time puts them, a value that was not measured leaves a gap, and nothing is smoothed.
// Every point can be reached with the arrow keys, shows its run and date in a tooltip, and opens that run with Enter or a click.
// A hidden table lists the same values for assistive technology. With fewer than three measured values it shows them as plain values instead.
export function TimeSeriesChart(props: TimeSeriesChartProps) {
  const {
    title,
    moments,
    series,
    format,
    threshold = null,
    clamp,
    onSelect,
    selectLabel = 'Open the report',
    note,
    wide = false,
  } = props
  const BOX = wide ? WIDE_BOX : NARROW_BOX
  const gradientBase = `ev-ts-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const [shown, setShown] = useState<number | null>(null)
  const [roving, setRoving] = useState(0)
  const markers = useRef<(SVGGElement | null)[]>([])

  const most = Math.max(0, ...series.map((item) => measuredCount(item.values)))
  if (most < MIN_SERIES_POINTS) {
    const points = series.flatMap((item) =>
      item.values.flatMap((value, index) =>
        value === null
          ? []
          : [
              {
                label: `${item.name} \u00b7 ${moments[index].when}`,
                value,
                tone: item.tone,
                status: item.status?.(value),
              },
            ],
      ),
    )
    return (
      <ChartLowData
        title={title}
        points={points}
        format={format}
        note={note}
        explain={props.lowDataText}
        emptyText={props.emptyText}
        threshold={threshold}
        clamp={clamp}
        tone={series[0]?.tone}
      />
    )
  }

  const times = moments.map((moment) => moment.time)
  const layout = seriesLayout(times, series, BOX, {
    threshold: threshold?.value ?? null,
    clamp,
  })
  const floor = BOX.height - BOX.bottom
  const right = BOX.width - BOX.right
  const span = Math.max(...times) - Math.min(...times)
  const summary = seriesSummary(title, moments, series, format, threshold)
  const several = series.length > 1
  const dense = moments.length > 30

  // The moments that have at least one value, in order. Only these can be focused.
  const reachable = moments
    .map((_, index) => index)
    .filter((index) => series.some((item) => item.values[index] !== null))
  const textFor = (index: number) =>
    series
      .map((item) => {
        const value = item.values[index]
        if (value === null) return `${item.name} not measured`
        const rated = item.status?.(value)
        return `${item.name} ${format(value)}${rated ? ` (${statusWords[rated].toLowerCase()})` : ''}`
      })
      .join(', ')

  const move = (position: number) => {
    const next = Math.max(0, Math.min(reachable.length - 1, position))
    setRoving(next)
    markers.current[reachable[next]]?.focus()
  }
  const onKey = (position: number, key: string) => (event: KeyboardEvent) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onSelect?.(key)
      return
    }
    const target: Record<string, number> = {
      ArrowRight: position + 1,
      ArrowLeft: position - 1,
      Home: 0,
      End: reachable.length - 1,
    }
    if (!(event.key in target)) return
    event.preventDefault()
    move(target[event.key])
  }

  const tipIndex = shown === null ? null : reachable[shown]
  let tip: {
    lines: string[]
    x: number
    y: number
    width: number
    height: number
    guide: number
  } | null = null
  if (tipIndex !== null) {
    const moment = moments[tipIndex]
    const lines = [
      moment.title,
      moment.when,
      ...series.map((item) => {
        const value = item.values[tipIndex]
        if (value === null) return `${item.name}: not measured`
        const rated = item.status?.(value)
        return `${item.name}: ${format(value)}${rated ? ` \u00b7 ${statusWords[rated]}` : ''}`
      }),
      ...(moment.detail ? [moment.detail] : []),
    ]
    const width = Math.max(...lines.map((line) => line.length)) * CHAR + 34
    const height = lines.length * LINE + 10
    const x = layout.xs[tipIndex]
    const ys = layout.series.flatMap((item) =>
      item.dots.filter((dot) => dot.index === tipIndex).map((dot) => dot.y),
    )
    const top = Math.min(...ys)
    const above = top - height - 12 >= 0
    tip = {
      lines,
      x: Math.max(BOX.left, Math.min(right - width, x - width / 2)),
      y: above ? top - height - 10 : Math.max(...ys) + 12,
      width,
      height,
      guide: x,
    }
  }

  return (
    <figure
      className={`ev-chart ev-lc ev-ts${dense ? ' ev-ts-dense' : ''}`}
      aria-label={title}
    >
      <svg
        className="ev-lc-svg"
        viewBox={`0 0 ${BOX.width} ${BOX.height}`}
        role="group"
        aria-label={summary}
      >
        <defs>
          {series.map((item) => (
            <linearGradient
              key={item.id}
              id={`${gradientBase}-${item.id}`}
              x1="0"
              y1="0"
              x2="0"
              y2="1"
            >
              <stop
                className={`ev-lc-stop-top ev-tone-${item.tone}`}
                offset="0%"
              />
              <stop
                className={`ev-lc-stop-bottom ev-tone-${item.tone}`}
                offset="100%"
              />
            </linearGradient>
          ))}
        </defs>
        {layout.ticks.map((tick) => (
          <g key={tick.value}>
            <line
              className="ev-lc-grid"
              x1={BOX.left}
              x2={right}
              y1={tick.y}
              y2={tick.y}
            />
            <text
              className="ev-lc-tick"
              x={BOX.left - 8}
              y={tick.y + 3.5}
              textAnchor="end"
            >
              {format(tick.value)}
            </text>
          </g>
        ))}
        {layout.timeTicks.map((tick, index, all) => (
          <text
            key={tick.time}
            className="ev-lc-tick"
            x={tick.x}
            y={floor + 20}
            textAnchor={
              all.length === 1
                ? 'middle'
                : index === 0
                  ? 'start'
                  : index === all.length - 1
                    ? 'end'
                    : 'middle'
            }
          >
            {axisLabel(tick.time, span)}
          </text>
        ))}
        {threshold && layout.thresholdY !== null && (
          <LimitLine
            threshold={threshold}
            y={layout.thresholdY}
            left={BOX.left}
            right={right}
            top={BOX.top}
            floor={floor}
            text={`${threshold.label} ${format(threshold.value)}`}
          />
        )}
        {tip && (
          <line
            className="ev-ts-guide"
            x1={tip.guide}
            x2={tip.guide}
            y1={BOX.top}
            y2={floor}
          />
        )}
        {series.map((item, position) => {
          const drawn = layout.series[position]
          const latest = drawn.dots[drawn.dots.length - 1]
          return (
            <g key={item.id} className={`ev-ts-series ev-tone-${item.tone}`}>
              {drawn.area && (
                <path
                  className="ev-ts-area"
                  d={drawn.area}
                  fill={`url(#${gradientBase}-${item.id})`}
                />
              )}
              <path
                className={`ev-lc-line${position > 0 ? ' ev-ts-second' : ''}`}
                d={drawn.line}
                pathLength="1"
              />
              {latest && (
                <circle
                  className="ev-lc-halo"
                  cx={latest.x}
                  cy={latest.y}
                  r={dense ? 7 : 9}
                />
              )}
              {drawn.dots.map((dot) => {
                const rated = item.status?.(dot.value)
                return (
                  <circle
                    key={dot.index}
                    className={`ev-lc-dot ev-ts-dot${rated ? ` ev-st-${rated}` : ''}`}
                    cx={dot.x}
                    cy={dot.y}
                    r={dense ? 2.2 : 3.4}
                  />
                )
              })}
            </g>
          )
        })}
        {reachable.map((index, position) => {
          const moment = moments[index]
          const dots = layout.series.flatMap((item, seriesIndex) =>
            item.dots
              .filter((dot) => dot.index === index)
              .map((dot) => ({ ...dot, seriesIndex })),
          )
          return (
            <g
              key={moment.key}
              ref={(node) => {
                markers.current[index] = node
              }}
              className={`ev-lc-point ev-ts-point${onSelect ? ' ev-ts-open' : ''}`}
              tabIndex={roving === position ? 0 : -1}
              role={onSelect ? 'button' : 'img'}
              aria-label={`${moment.title}, ${moment.when}: ${textFor(index)}${onSelect ? `. ${selectLabel}.` : ''}`}
              onMouseEnter={() => setShown(position)}
              onMouseLeave={() => setShown(null)}
              onFocus={() => {
                setRoving(position)
                setShown(position)
              }}
              onBlur={() => setShown(null)}
              onClick={() => onSelect?.(moment.key)}
              onKeyDown={onKey(position, moment.key)}
            >
              {dots.map((dot) => (
                <g
                  key={dot.seriesIndex}
                  className={`ev-tone-${series[dot.seriesIndex].tone}`}
                >
                  <circle className="ev-lc-hit" cx={dot.x} cy={dot.y} r="12" />
                  <circle
                    className="ev-lc-ring"
                    cx={dot.x}
                    cy={dot.y}
                    r={dense ? 6 : 7.5}
                  />
                </g>
              ))}
            </g>
          )
        })}
        {tip && (
          <g className="ev-lc-tip" aria-hidden="true">
            <rect
              x={tip.x}
              y={tip.y}
              width={tip.width}
              height={tip.height}
              rx="8"
            />
            {tip.lines.map((line, index) => {
              const seriesIndex = index - 2
              const coloured = seriesIndex >= 0 && seriesIndex < series.length
              return (
                <g key={line + index}>
                  {coloured && (
                    <circle
                      className={`ev-lc-tip-dot ev-tone-${series[seriesIndex].tone}`}
                      cx={tip.x + 15}
                      cy={tip.y + 13.5 + index * LINE}
                      r="3.5"
                    />
                  )}
                  <text
                    x={tip.x + (coloured ? 25 : 12)}
                    y={tip.y + 17 + index * LINE}
                    className={
                      index === 0
                        ? 'ev-lc-tip-value'
                        : index === 1
                          ? 'ev-lc-tip-label'
                          : 'ev-ts-tip-line'
                    }
                  >
                    {line}
                  </text>
                </g>
              )
            })}
          </g>
        )}
      </svg>
      {(several || threshold) && (
        <ul className="ev-ts-legend" aria-label="Lines">
          {series.map((item) => (
            <li key={item.id} className={`ev-tone-${item.tone}`}>
              <span className="ev-ts-swatch" aria-hidden="true" />
              {item.name}
            </li>
          ))}
          {threshold && (
            <li className="ev-ts-limit-key">
              <span className="ev-ts-swatch-limit" aria-hidden="true" />
              {`${threshold.label} ${format(threshold.value)}`}
            </li>
          )}
        </ul>
      )}
      <table className="visually-hidden">
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">Run</th>
            <th scope="col">When</th>
            {series.map((item) => (
              <th key={item.id} scope="col">
                {item.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {moments.map((moment, index) => (
            <tr key={moment.key}>
              <th scope="row">{moment.title}</th>
              <td>{moment.when}</td>
              {series.map((item) => {
                const value = item.values[index]
                if (value === null) return <td key={item.id}>Not measured</td>
                const rated = item.status?.(value)
                return (
                  <td key={item.id}>
                    {format(value)}
                    {rated ? ` (${statusWords[rated]})` : ''}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {note && <figcaption className="ev-quiet">{note}</figcaption>}
    </figure>
  )
}
