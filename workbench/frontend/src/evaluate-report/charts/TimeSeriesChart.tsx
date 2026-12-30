import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import {
  axisNote,
  fitBox,
  startsAtZero,
  statusWords,
  type LineBox,
  type Threshold,
} from './geometry'
import {
  MIN_SERIES_POINTS,
  axisLabel,
  measuredCount,
  seriesLayout,
  seriesSummary,
  type TimeMoment,
  type TimeSeries,
} from './timeseries'
import { AxisBreak } from './AxisBreak'
import { LowDataValues } from './LineChart'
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
  canSelect?: (key: string) => boolean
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
  height: 190,
  left: 48,
  right: 16,
  top: 18,
  bottom: 32,
}
// A card that spans the page gets a wider box, so text keeps about the same size as in the narrow cards.
const WIDE_BOX: LineBox = { ...NARROW_BOX, width: 1040 }
const CHAR = 6.6
const LINE = 14
type TooltipLine = {
  text: string
  kind: 'title' | 'date' | 'series' | 'detail'
  seriesIndex?: number
}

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
    canSelect,
    selectLabel = 'Open the report',
    note,
    wide = false,
  } = props
  const holder = useRef<HTMLElement>(null)
  const [measured, setMeasured] = useState<number | null>(null)
  const BOX = fitBox(wide ? WIDE_BOX : NARROW_BOX, measured, 280)
  const gradientBase = `ev-ts-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const [shown, setShown] = useState<number | null>(null)
  const [roving, setRoving] = useState(0)
  const markers = useRef<(SVGGElement | null)[]>([])

  const most = Math.max(0, ...series.map((item) => measuredCount(item.values)))
  useEffect(() => {
    const node = holder.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const read = () => setMeasured(node.clientWidth)
    read()
    const observer = new ResizeObserver(read)
    observer.observe(node)
    return () => observer.disconnect()
  }, [most])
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
      <div className="ev-chart ev-lowdata" role="group" aria-label={title}>
        <LowDataValues
          points={points}
          format={format}
          tone={series[0]?.tone}
          explain={
            props.lowDataText ??
            `A trend needs at least ${MIN_SERIES_POINTS} measured values.`
          }
          emptyText={props.emptyText}
          notes={[
            points.length > 0 &&
              threshold &&
              `${threshold.label}: ${format(threshold.value)}.`,
            note,
          ]}
        />
      </div>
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
  const shortened = axisNote(layout.domain, format)
  const summary = [
    seriesSummary(title, moments, series, format, threshold),
    shortened,
  ]
    .filter(Boolean)
    .join(' ')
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
      if (canSelect?.(key) !== false) onSelect?.(key)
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
    lines: TooltipLine[]
    x: number
    y: number
    width: number
    height: number
    guide: number
  } | null = null
  if (tipIndex !== null) {
    const moment = moments[tipIndex]
    const characters = Math.max(12, Math.floor((BOX.width - 34) / CHAR))
    const raw: TooltipLine[] = [
      { text: moment.title, kind: 'title' },
      { text: moment.when, kind: 'date' },
      ...series.map((item, seriesIndex) => {
        const value = item.values[tipIndex]
        const rated = value === null ? undefined : item.status?.(value)
        return {
          text:
            value === null
              ? `${item.name}: not measured`
              : `${item.name}: ${format(value)}${rated ? ` \u00b7 ${statusWords[rated]}` : ''}`,
          kind: 'series' as const,
          seriesIndex,
        }
      }),
      ...(moment.detail
        ? [{ text: moment.detail, kind: 'detail' as const }]
        : []),
    ]
    const lines = raw.flatMap((line) => {
      const wrapped: string[] = []
      let rest = line.text
      while (rest.length > characters) {
        const space = rest.lastIndexOf(' ', characters)
        const end = space > 0 ? space : characters
        wrapped.push(rest.slice(0, end))
        rest = rest.slice(end).trimStart()
      }
      return [...wrapped, rest].map((text) => ({ ...line, text }))
    })
    const width = Math.max(...lines.map((line) => line.text.length)) * CHAR + 34
    const height = lines.length * LINE + 10
    const x = layout.xs[tipIndex]
    const ys = layout.series.flatMap((item) =>
      item.dots.filter((dot) => dot.index === tipIndex).map((dot) => dot.y),
    )
    const top = Math.min(...ys)
    const above = top - height - 12 >= 0
    tip = {
      lines,
      x: Math.max(0, Math.min(BOX.width - width, x - width / 2)),
      y: Math.max(
        0,
        Math.min(
          BOX.height - height,
          above ? top - height - 10 : Math.max(...ys) + 12,
        ),
      ),
      width,
      height,
      guide: x,
    }
  }

  return (
    <figure
      ref={holder}
      className={`ev-chart ev-lc ev-ts${dense ? ' ev-ts-dense' : ''}`}
      aria-label={title}
    >
      <svg
        className="ev-lc-svg"
        viewBox={`0 0 ${BOX.width} ${BOX.height}`}
        role="group"
        aria-label={summary}
      >
        {startsAtZero(layout.domain) && (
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
        )}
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
        {shortened && <AxisBreak x={BOX.left} floor={floor} />}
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
          const selectable = onSelect && canSelect?.(moment.key) !== false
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
              className={`ev-lc-point ev-ts-point${selectable ? ' ev-ts-open' : ''}`}
              tabIndex={roving === position ? 0 : -1}
              role={selectable ? 'button' : 'img'}
              aria-label={`${moment.title}, ${moment.when}: ${textFor(index)}${selectable ? `. ${selectLabel}.` : ''}`}
              onMouseEnter={() => setShown(position)}
              onMouseLeave={() => setShown(null)}
              onFocus={() => {
                setRoving(position)
                setShown(position)
              }}
              onBlur={() => setShown(null)}
              onClick={selectable ? () => onSelect(moment.key) : undefined}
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
              return (
                <g key={line.text + index}>
                  {line.seriesIndex !== undefined && (
                    <circle
                      className={`ev-lc-tip-dot ev-tone-${series[line.seriesIndex].tone}`}
                      cx={tip.x + 15}
                      cy={tip.y + 13.5 + index * LINE}
                      r="3.5"
                    />
                  )}
                  <text
                    x={tip.x + (line.seriesIndex !== undefined ? 25 : 12)}
                    y={tip.y + 17 + index * LINE}
                    className={
                      line.kind === 'title'
                        ? 'ev-lc-tip-value'
                        : line.kind === 'date'
                          ? 'ev-lc-tip-label'
                          : 'ev-ts-tip-line'
                    }
                  >
                    {line.text}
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
      {(shortened || note) && (
        <figcaption className="ev-quiet">
          {[shortened, note].filter(Boolean).join(' ')}
        </figcaption>
      )}
    </figure>
  )
}
