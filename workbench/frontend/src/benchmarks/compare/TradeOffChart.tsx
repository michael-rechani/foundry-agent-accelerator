import { useId } from 'react'
import { dollars, percent, seconds } from '../../experiments'
import {
  niceTicks,
  scaleLinear,
  valueDomain,
} from '../../evaluate-report/charts/geometry'
import type { SetupMetrics } from './compare-model'
import type { Tone } from './parts'

const WIDTH = 640
const HEIGHT = 300
const PAD = { top: 16, right: 24, bottom: 44, left: 56 }
const shapes = ['circle', 'square', 'diamond', 'triangle'] as const
type Shape = (typeof shapes)[number]

function ShapeMark({ shape, x, y }: { shape: Shape; x: number; y: number }) {
  const size = 7
  if (shape === 'circle') return <circle cx={x} cy={y} r={size} />
  if (shape === 'square')
    return (
      <rect
        x={x - size}
        y={y - size}
        width={size * 2}
        height={size * 2}
        rx={1}
      />
    )
  if (shape === 'diamond')
    return (
      <path
        d={`M${x} ${y - size - 2}L${x + size + 2} ${y}L${x} ${y + size + 2}L${x - size - 2} ${y}Z`}
      />
    )
  return (
    <path
      d={`M${x} ${y - size - 1}L${x + size + 1} ${y + size}L${x - size - 1} ${y + size}Z`}
    />
  )
}

function LegendShape({ shape }: { shape: Shape }) {
  return (
    <svg
      viewBox="0 0 20 20"
      width="16"
      height="16"
      aria-hidden="true"
      className="cmp-shape"
    >
      <ShapeMark shape={shape} x={10} y={10} />
    </svg>
  )
}

const LABEL_HEIGHT = 34
const MARK = 10

const shortLabel = (label: string) =>
  label.length > 28 ? `${label.slice(0, 27)}…` : label
const costNote = (row: SetupMetrics) =>
  `${dollars(row.costPer100)} / 100${row.baseline ? ' · baseline' : ''}`

// Each point's two-line label goes beside it, on the side and height where it covers no other mark or label.
function placeLabels(points: { x: number; y: number; width: number }[]) {
  const placed: { left: number; y: number; width: number }[] = []
  return points.map((point) => {
    const start = (right: boolean) =>
      right ? point.x + 14 : point.x - 14 - point.width
    const free = (left: number, y: number) =>
      left >= 0 &&
      left + point.width <= WIDTH &&
      y >= PAD.top &&
      y <= HEIGHT - PAD.bottom &&
      placed.every(
        (other) =>
          left >= other.left + other.width ||
          other.left >= left + point.width ||
          Math.abs(other.y - y) >= LABEL_HEIGHT,
      ) &&
      points.every(
        (other) =>
          other === point ||
          other.x + MARK <= left ||
          other.x - MARK >= left + point.width ||
          Math.abs(other.y - y) >= LABEL_HEIGHT / 2 + MARK,
      )
    for (const step of [0, 1, -1, 2, -2, 3, -3])
      for (const right of [true, false]) {
        const y = point.y + step * LABEL_HEIGHT
        if (!free(start(right), y)) continue
        placed.push({ left: start(right), y, width: point.width })
        return { right, y }
      }
    return { right: start(false) < 0, y: point.y }
  })
}

// Pass rate against typical reply time, one shape per run, with the pass rate's 95% interval as a
// vertical bar. Cost is written beside each point. The list under the chart holds the same values.
export function TradeOffChart({
  rows,
  comparedId,
}: {
  rows: SetupMetrics[]
  comparedId: string
}) {
  const tone = (row: SetupMetrics): Tone =>
    row.baseline ? 'baseline' : row.id === comparedId ? 'compared' : 'other'
  const titleId = useId()
  const descId = useId()
  const plotted = rows
    .map((row, index) => ({ row, shape: shapes[index % shapes.length] }))
    .filter(({ row }) => row.passRate !== null && row.p50 !== null)
  const missing = rows.filter(
    (row) => row.passRate === null || row.p50 === null,
  )
  const xs = plotted.map(({ row }) => row.p50 ?? 0)
  const ys = plotted.flatMap(({ row }) => [
    row.passRate ?? 0,
    ...(row.interval ? [row.interval.low, row.interval.high] : []),
  ])
  const xDomain: [number, number] = valueDomain(xs.length ? xs : [0, 1], [
    0,
    Number.POSITIVE_INFINITY,
  ])
  const yDomain = ys.length ? valueDomain(ys, [0, 1]) : ([0, 1] as const)
  const x = (value: number) =>
    scaleLinear(value, xDomain, [PAD.left, WIDTH - PAD.right])
  const y = (value: number) =>
    scaleLinear(value, yDomain, [HEIGHT - PAD.bottom, PAD.top])
  const xTicks = niceTicks(xDomain[0], xDomain[1], 5)
  // Close reply times round to the same tenth, so the axis needs the hundredths to tell its marks apart.
  const fine = new Set(xTicks.map(seconds)).size < xTicks.length
  const yTicks = niceTicks(yDomain[0], yDomain[1], 4)
  const describe = (row: SetupMetrics) =>
    `${row.label}${row.baseline ? ' (baseline)' : ''}: ${percent(row.passRate)} passed${
      row.interval
        ? ` (95% interval ${percent(row.interval.low)}–${percent(row.interval.high)})`
        : ''
    }, ${seconds(row.p50)} typical reply, ${dollars(row.costPer100)} per 100 conversations`
  return (
    <figure className="cmp-tradeoff">
      <p>
        Higher is better quality and further left is faster. Bars show each pass
        rate’s 95% interval: when bars overlap, the runs may not differ. Cost is
        written beside each point.
      </p>
      {plotted.length === 0 ? (
        <p className="cmp-quiet">
          Pass rate or reply time was not measured for these runs, so there is
          nothing to plot.
        </p>
      ) : (
        <svg
          viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
          className="cmp-tradeoff-svg"
          role="img"
          aria-labelledby={`${titleId} ${descId}`}
        >
          <title id={titleId}>Pass rate against typical reply time</title>
          <desc id={descId}>
            {plotted.map(({ row }) => describe(row)).join('. ')}
          </desc>
          {yTicks.map((tick) => (
            <g key={`y${tick}`} className="cmp-axis">
              <line
                x1={PAD.left}
                x2={WIDTH - PAD.right}
                y1={y(tick)}
                y2={y(tick)}
                className="cmp-grid"
              />
              <text x={PAD.left - 8} y={y(tick) + 4} textAnchor="end">
                {percent(tick)}
              </text>
            </g>
          ))}
          {xTicks.map((tick) => (
            <text
              key={`x${tick}`}
              className="cmp-axis"
              x={x(tick)}
              y={HEIGHT - PAD.bottom + 18}
              textAnchor="middle"
            >
              {fine ? `${tick.toFixed(2)} s` : seconds(tick)}
            </text>
          ))}
          <text
            className="cmp-axis cmp-axis-title"
            x={(PAD.left + WIDTH - PAD.right) / 2}
            y={HEIGHT - 6}
            textAnchor="middle"
          >
            Typical reply time (p50)
          </text>
          {plotted.map(({ row, shape }) => {
            const cx = x(row.p50 ?? 0)
            return (
              <g
                key={row.id}
                className={`cmp-point cmp-tone-${tone(row)}${row.baseline ? ' cmp-point-baseline' : ''}`}
              >
                {row.interval && (
                  <line
                    x1={cx}
                    x2={cx}
                    y1={y(row.interval.low)}
                    y2={y(row.interval.high)}
                    className="cmp-interval"
                  />
                )}
                <ShapeMark shape={shape} x={cx} y={y(row.passRate ?? 0)} />
              </g>
            )
          })}
          {placeLabels(
            plotted.map(({ row }) => ({
              x: x(row.p50 ?? 0),
              y: y(row.passRate ?? 0),
              width:
                Math.max(shortLabel(row.label).length, costNote(row).length) *
                7,
            })),
          ).map((label, index) => {
            const { row } = plotted[index]
            const place = {
              x: x(row.p50 ?? 0) + (label.right ? 14 : -14),
              textAnchor: label.right ? 'start' : 'end',
            } as const
            return (
              <g key={row.id} className="cmp-point">
                <text {...place} y={label.y - 4}>
                  {shortLabel(row.label)}
                </text>
                <text {...place} y={label.y + 12} className="cmp-point-note">
                  {costNote(row)}
                </text>
              </g>
            )
          })}
        </svg>
      )}
      <figcaption>
        <ul className="cmp-tradeoff-key">
          {plotted.map(({ row, shape }) => (
            <li key={row.id} className={`cmp-tone-${tone(row)}`}>
              <LegendShape shape={shape} /> {describe(row)}
            </li>
          ))}
          {missing.map((row) => (
            <li key={row.id}>
              {row.label}: not plotted, because its pass rate or reply time was
              not measured.
            </li>
          ))}
        </ul>
      </figcaption>
    </figure>
  )
}
