import { useId, useRef, useState, type KeyboardEvent } from 'react'
import {
  MIN_TREND_POINTS,
  isTrend,
  labelIndexes,
  lineLayout,
  lineSummary,
  type ChartTone,
  type LineBox,
  type LinePoint,
} from './geometry'

export type LineChartProps = {
  // The name of the chart. It is also what a screen reader hears first.
  title: string
  // The values, left to right. Each is drawn as measured: no smoothing, no filling in.
  points: LinePoint[]
  // Writes a value as text, for the axis, the tooltip and the text alternative.
  format: (value: number) => string
  // A dashed limit line, for example the readiness limit of a report.
  threshold?: { value: number; label: string } | null
  tone?: ChartTone
  // The y axis never leaves this range, for example [0, 1] for a share.
  clamp?: [number, number]
  // A line of small print under the chart.
  note?: string
}

const BOX: LineBox = {
  width: 400,
  height: 220,
  left: 44,
  right: 16,
  top: 18,
  bottom: 32,
}
const CHAR = 7

// What stands in for a trend when there are too few points: the values themselves, named, with no line between them.
export function ChartLowData({
  title,
  points,
  format,
  note,
  explain,
  emptyText,
}: Pick<LineChartProps, 'title' | 'points' | 'format' | 'note'> & {
  // Replaces the standard sentence about why no line is drawn, for charts that are not about one report.
  explain?: string
  emptyText?: string
}) {
  return (
    <div className="ev-chart ev-lowdata" role="group" aria-label={title}>
      {points.length === 0 ? (
        <p className="ev-lowdata-text">
          {emptyText ?? 'No values in this report.'}
        </p>
      ) : (
        <ul className="ev-lowdata-list">
          {points.map((point, index) => (
            <li key={`${index}-${point.label}`}>
              <span className="ev-lowdata-value ev-mono">
                {format(point.value)}
              </span>
              <span className="ev-lowdata-label">{point.label}</span>
            </li>
          ))}
        </ul>
      )}
      {points.length > 0 && (
        <p className="ev-lowdata-text">
          {explain ??
            `A trend needs at least ${MIN_TREND_POINTS} values. This report has ${points.length}, so no line is drawn.`}
        </p>
      )}
      {note && <p className="ev-lowdata-text">{note}</p>}
    </div>
  )
}

// A thin line with round markers, a soft fill below it, light gridlines and an optional limit line.
// Every marker can be reached with the arrow keys and shows its value in a tooltip.
// A hidden table lists the same values for assistive technology.
export function LineChart(props: LineChartProps) {
  const {
    title,
    points,
    format,
    threshold = null,
    tone = 'teal',
    clamp,
  } = props
  const gradient = `ev-lc-${useId().replace(/[^a-zA-Z0-9]/g, '')}`
  const [shown, setShown] = useState<number | null>(null)
  const [roving, setRoving] = useState(0)
  const markers = useRef<(SVGGElement | null)[]>([])
  if (!isTrend(points)) return <ChartLowData {...props} />

  const layout = lineLayout(points, BOX, {
    threshold: threshold?.value ?? null,
    clamp,
  })
  const floor = BOX.height - BOX.bottom
  const right = BOX.width - BOX.right
  const labelled = new Set(labelIndexes(points.length))
  const summary = lineSummary(title, points, format, threshold)

  const move = (index: number) => {
    const next = Math.max(0, Math.min(points.length - 1, index))
    setRoving(next)
    markers.current[next]?.focus()
  }
  const onKey = (index: number) => (event: KeyboardEvent) => {
    const keys: Record<string, number> = {
      ArrowRight: index + 1,
      ArrowLeft: index - 1,
      Home: 0,
      End: points.length - 1,
    }
    if (!(event.key in keys)) return
    event.preventDefault()
    move(keys[event.key])
  }

  const tip = shown === null ? null : layout.dots[shown]
  const tipLines = tip ? [tip.label, format(tip.value)] : []
  const tipWidth = Math.max(...tipLines.map((line) => line.length)) * CHAR + 20
  const tipX = tip
    ? Math.max(BOX.left, Math.min(right - tipWidth, tip.x - tipWidth / 2))
    : 0
  const tipAbove = tip ? tip.y - 52 >= 0 : true
  const tipY = tip ? (tipAbove ? tip.y - 50 : tip.y + 12) : 0

  return (
    <figure className={`ev-chart ev-lc ev-tone-${tone}`} aria-label={title}>
      <svg
        className="ev-lc-svg"
        viewBox={`0 0 ${BOX.width} ${BOX.height}`}
        role="group"
        aria-label={summary}
      >
        <defs>
          <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
            <stop className="ev-lc-stop-top" offset="0%" />
            <stop className="ev-lc-stop-bottom" offset="100%" />
          </linearGradient>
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
        {layout.dots.map(
          (dot, index) =>
            labelled.has(index) && (
              <text
                key={dot.label}
                className="ev-lc-tick"
                x={dot.x}
                y={floor + 20}
                textAnchor={
                  index === 0 && points.length > 1
                    ? 'start'
                    : index === points.length - 1 && points.length > 1
                      ? 'end'
                      : 'middle'
                }
              >
                {dot.label}
              </text>
            ),
        )}
        <path
          className="ev-lc-area"
          d={layout.area}
          fill={`url(#${gradient})`}
        />
        {threshold && layout.thresholdY !== null && (
          <g className="ev-lc-limit">
            <line
              x1={BOX.left}
              x2={right}
              y1={layout.thresholdY}
              y2={layout.thresholdY}
            />
            <text
              x={right}
              y={
                layout.thresholdY - 7 < BOX.top
                  ? layout.thresholdY + 14
                  : layout.thresholdY - 7
              }
              textAnchor="end"
            >
              {`${threshold.label} ${format(threshold.value)}`}
            </text>
          </g>
        )}
        <path className="ev-lc-line" d={layout.line} pathLength="1" />
        {layout.dots.map((dot, index) => (
          <g
            key={dot.label}
            ref={(node) => {
              markers.current[index] = node
            }}
            className="ev-lc-point"
            tabIndex={roving === index ? 0 : -1}
            role="img"
            aria-label={`${dot.label}: ${format(dot.value)}`}
            onMouseEnter={() => setShown(index)}
            onMouseLeave={() => setShown(null)}
            onFocus={() => {
              setRoving(index)
              setShown(index)
            }}
            onBlur={() => setShown(null)}
            onKeyDown={onKey(index)}
          >
            <circle className="ev-lc-hit" cx={dot.x} cy={dot.y} r="14" />
            <circle className="ev-lc-ring" cx={dot.x} cy={dot.y} r="8" />
            <circle className="ev-lc-dot" cx={dot.x} cy={dot.y} r="3.5" />
          </g>
        ))}
        {tip && (
          <g className="ev-lc-tip" aria-hidden="true">
            <rect x={tipX} y={tipY} width={tipWidth} height="38" rx="6" />
            <text x={tipX + 10} y={tipY + 15} className="ev-lc-tip-label">
              {tipLines[0]}
            </text>
            <text x={tipX + 10} y={tipY + 30} className="ev-lc-tip-value">
              {tipLines[1]}
            </text>
          </g>
        )}
      </svg>
      <table className="visually-hidden">
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">Point</th>
            <th scope="col">Value</th>
          </tr>
        </thead>
        <tbody>
          {points.map((point) => (
            <tr key={point.label}>
              <th scope="row">{point.label}</th>
              <td>{format(point.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {props.note && <figcaption className="ev-quiet">{props.note}</figcaption>}
    </figure>
  )
}
