import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import {
  MIN_TREND_POINTS,
  axisNote,
  axisStart,
  fitBox,
  isTrend,
  labelIndexes,
  lineLayout,
  lineSummary,
  startsAtZero,
  statusWords,
  stripLayout,
  type ChartTone,
  type LineBox,
  type LinePoint,
  type Threshold,
} from './geometry'
import { AxisBreak } from './AxisBreak'
import { LimitLine } from './LimitLine'

export type LineChartProps = {
  // The name of the chart. It is also what a screen reader hears first.
  title: string
  // The values, left to right. Each is drawn as measured: no smoothing, no filling in.
  points: LinePoint[]
  // Writes a value as text, for the axis, the tooltip and the text alternative.
  format: (value: number) => string
  // A dashed limit line, for example the readiness limit of a report.
  threshold?: Threshold | null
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
const STRIP_BASE: LineBox = {
  width: 560,
  height: 124,
  left: 24,
  right: 24,
  top: 34,
  bottom: 16,
}
const CHAR = 7

const statusClass = (point: LinePoint) =>
  point.status ? ` ev-st-${point.status}` : ''

// The values themselves, named, with a sentence that says why there is no line.
export function LowDataValues({
  points,
  format,
  tone = 'teal',
  explain,
  emptyText,
  notes = [],
}: Pick<LineChartProps, 'points' | 'format' | 'tone'> & {
  explain: string
  emptyText?: string
  notes?: (string | false | null | undefined)[]
}) {
  return (
    <>
      {points.length === 0 ? (
        <p className="ev-lowdata-text">
          {emptyText ?? 'No values in this report.'}
        </p>
      ) : (
        <>
          <ul className="ev-lowdata-list">
            {points.map((point, index) => (
              <li
                key={`${index}-${point.label}`}
                className={`ev-tone-${point.tone ?? tone}${statusClass(point)}`}
              >
                <span className="ev-dot" aria-hidden="true" />
                <span className="ev-lowdata-value ev-mono">
                  {format(point.value)}
                </span>
                <span className="ev-lowdata-label">{point.label}</span>
                {point.status && (
                  <span className="ev-lowdata-status">
                    {statusWords[point.status]}
                  </span>
                )}
              </li>
            ))}
          </ul>
          <p className="ev-lowdata-text">{explain}</p>
        </>
      )}
      {notes.map(
        (note) =>
          note && (
            <p key={note} className="ev-lowdata-text">
              {note}
            </p>
          ),
      )}
    </>
  )
}

// What stands in for a trend when a report has too few points: each value as a marker, no line between them, and the values named below.
// A stem down to the base reads as an amount, so it is only drawn when the scale starts at zero.
export function ChartLowData({
  title,
  points,
  format,
  note,
  threshold = null,
  clamp,
  tone = 'teal',
}: Pick<
  LineChartProps,
  'title' | 'points' | 'format' | 'note' | 'threshold' | 'clamp' | 'tone'
>) {
  const holder = useRef<HTMLDivElement>(null)
  const [measured, setMeasured] = useState<number | null>(null)
  useEffect(() => {
    const node = holder.current
    if (!node || typeof ResizeObserver === 'undefined') return
    const read = () => setMeasured(node.clientWidth)
    read()
    const observer = new ResizeObserver(read)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  const STRIP = fitBox(STRIP_BASE, measured)
  const layout = points.length
    ? stripLayout(points, STRIP, {
        threshold: threshold?.value ?? null,
        clamp,
      })
    : null
  const floor = STRIP.height - STRIP.bottom
  const right = STRIP.width - STRIP.right
  return (
    <div className="ev-chart ev-lowdata" role="group" aria-label={title}>
      <div className="ev-strip-holder" ref={holder}>
        <svg
          className="ev-strip-svg"
          viewBox={`0 0 ${STRIP.width} ${STRIP.height}`}
          aria-hidden="true"
        >
          <line
            className="ev-strip-base"
            x1={STRIP.left}
            x2={right}
            y1={floor}
            y2={floor}
          />
          {layout ? (
            <>
              {threshold && layout.thresholdY !== null && (
                <LimitLine
                  threshold={threshold}
                  y={layout.thresholdY}
                  left={STRIP.left}
                  right={right}
                  top={STRIP.top}
                  floor={floor}
                  text={`${threshold.label} ${format(threshold.value)}`}
                />
              )}
              {layout.dots.map((dot, index) => (
                <g
                  key={`${index}-${dot.label}`}
                  className={`ev-strip-dot ev-tone-${points[index].tone ?? tone}${statusClass(points[index])}`}
                >
                  {startsAtZero(layout.domain) && (
                    <line x1={dot.x} x2={dot.x} y1={floor} y2={dot.y} />
                  )}
                  <circle
                    className="ev-strip-halo"
                    cx={dot.x}
                    cy={dot.y}
                    r="9"
                  />
                  <circle cx={dot.x} cy={dot.y} r="4.5" />
                  <text x={dot.x} y={dot.y - 14} textAnchor="middle">
                    {format(dot.value)}
                  </text>
                </g>
              ))}
            </>
          ) : (
            <g className="ev-strip-ghost">
              <line
                x1={STRIP.left}
                x2={right}
                y1={STRIP.top + 20}
                y2={STRIP.top + 20}
              />
              <line
                x1={STRIP.left}
                x2={right}
                y1={STRIP.top + 52}
                y2={STRIP.top + 52}
              />
              <path
                d={`M${STRIP.left + 10} ${floor - 12} L${STRIP.width * 0.32} ${floor - 34} L${STRIP.width * 0.52} ${floor - 22} L${STRIP.width * 0.72} ${floor - 48} L${right - 10} ${floor - 38}`}
              />
            </g>
          )}
        </svg>
      </div>
      <LowDataValues
        points={points}
        format={format}
        tone={tone}
        explain={`A trend needs at least ${MIN_TREND_POINTS} values. This report has ${points.length}, so no line is drawn.`}
        notes={[
          layout &&
            !startsAtZero(layout.domain) &&
            `The dots sit on a scale that ${axisStart(layout.domain, format)}.`,
          note,
        ]}
      />
    </div>
  )
}

// A thin line with round markers, light gridlines and an optional limit line. It is filled down to the axis only when the axis starts at zero.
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
  const shortened = axisNote(layout.domain, format)
  const summary = [lineSummary(title, points, format, threshold), shortened]
    .filter(Boolean)
    .join(' ')
  const lastIndex = points.length - 1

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
  const tipStatus = shown === null ? undefined : points[shown].status
  const tipLines = tip
    ? [
        tip.label,
        format(tip.value),
        ...(tipStatus ? [statusWords[tipStatus]] : []),
      ]
    : []
  const tipWidth = Math.max(...tipLines.map((line) => line.length)) * CHAR + 30
  const tipHeight = 24 + tipLines.length * 14
  const tipX = tip
    ? Math.max(BOX.left, Math.min(right - tipWidth, tip.x - tipWidth / 2))
    : 0
  const tipAbove = tip ? tip.y - tipHeight - 14 >= 0 : true
  const tipY = tip ? (tipAbove ? tip.y - tipHeight - 12 : tip.y + 14) : 0

  return (
    <figure className={`ev-chart ev-lc ev-tone-${tone}`} aria-label={title}>
      <svg
        className="ev-lc-svg"
        viewBox={`0 0 ${BOX.width} ${BOX.height}`}
        role="group"
        aria-label={summary}
      >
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
        {layout.area && (
          <>
            <defs>
              <linearGradient id={gradient} x1="0" y1="0" x2="0" y2="1">
                <stop className="ev-lc-stop-top" offset="0%" />
                <stop className="ev-lc-stop-bottom" offset="100%" />
              </linearGradient>
            </defs>
            <path
              className="ev-lc-area"
              d={layout.area}
              fill={`url(#${gradient})`}
            />
          </>
        )}
        {shortened && <AxisBreak x={BOX.left} floor={floor} />}
        {tip && (
          <line
            className="ev-ts-guide"
            x1={tip.x}
            x2={tip.x}
            y1={BOX.top}
            y2={floor}
          />
        )}
        <path className="ev-lc-line" d={layout.line} pathLength="1" />
        <circle
          className="ev-lc-halo"
          cx={layout.dots[lastIndex].x}
          cy={layout.dots[lastIndex].y}
          r="9"
        />
        {layout.dots.map((dot, index) => (
          <g
            key={dot.label}
            ref={(node) => {
              markers.current[index] = node
            }}
            className={`ev-lc-point${statusClass(points[index])}`}
            tabIndex={roving === index ? 0 : -1}
            role="img"
            aria-label={`${dot.label}: ${format(dot.value)}${points[index].status ? ` (${statusWords[points[index].status].toLowerCase()})` : ''}`}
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
          <g
            className={`ev-lc-tip${tipStatus ? ` ev-st-${tipStatus}` : ''}`}
            aria-hidden="true"
          >
            <rect
              x={tipX}
              y={tipY}
              width={tipWidth}
              height={tipHeight}
              rx="8"
            />
            <text x={tipX + 12} y={tipY + 17} className="ev-lc-tip-label">
              {tipLines[0]}
            </text>
            <circle
              className="ev-lc-tip-dot"
              cx={tipX + 15}
              cy={tipY + 31}
              r="3.5"
            />
            <text x={tipX + 24} y={tipY + 35} className="ev-lc-tip-value">
              {tipLines[1]}
            </text>
            {tipLines[2] && (
              <text x={tipX + 12} y={tipY + 51} className="ev-lc-tip-label">
                {tipLines[2]}
              </text>
            )}
          </g>
        )}
      </svg>
      <table className="visually-hidden">
        <caption>{title}</caption>
        <thead>
          <tr>
            <th scope="col">Point</th>
            <th scope="col">Value</th>
            {points.some((point) => point.status) && (
              <th scope="col">Status</th>
            )}
          </tr>
        </thead>
        <tbody>
          {points.map((point) => (
            <tr key={point.label}>
              <th scope="row">{point.label}</th>
              <td>{format(point.value)}</td>
              {points.some((item) => item.status) && (
                <td>{point.status ? statusWords[point.status] : ''}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {(shortened || props.note) && (
        <figcaption className="ev-quiet">
          {[shortened, props.note].filter(Boolean).join(' ')}
        </figcaption>
      )}
    </figure>
  )
}
