import { useId } from 'react'
import { dollars, percent, seconds } from '../../experiments'
import {
  niceTicks,
  scaleLinear,
  valueDomain,
} from '../../evaluate-report/charts/geometry'
import type { SetupMetrics } from './compare-model'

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

const LABEL_WIDTH = 190
const LABEL_HEIGHT = 34

// Each point's two-line label goes to the side with room, and moves down when it would cover another label.
function placeLabels(points: { x: number; y: number }[]) {
  const placed: { side: 'left' | 'right'; y: number; left: number }[] = []
  const overlaps = (left: number, top: number) =>
    placed.some(
      (other) =>
        Math.abs(other.left - left) < LABEL_WIDTH &&
        Math.abs(other.y - top) < LABEL_HEIGHT,
    )
  for (const point of points) {
    const room = point.x + 14 + LABEL_WIDTH <= WIDTH - 4
    const sides: ('left' | 'right')[] = room
      ? ['right', 'left']
      : ['left', 'right']
    const start = (side: 'left' | 'right') =>
      side === 'right' ? point.x + 14 : point.x - 14 - LABEL_WIDTH
    let side =
      sides.find((option) => !overlaps(start(option), point.y)) ?? sides[0]
    let top = point.y
    while (overlaps(start(side), top) && top < HEIGHT) top += LABEL_HEIGHT
    if (start(side) < 0) side = 'right'
    placed.push({ side, y: top, left: start(side) })
  }
  return placed
}

// Pass rate against typical reply time, one shape per run, with the pass rate's 95% interval as a
// vertical bar. Cost is written beside each point. The list under the chart holds the same values.
export function TradeOffChart({ rows }: { rows: SetupMetrics[] }) {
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
              {seconds(tick)}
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
          {placeLabels(
            plotted.map(({ row }) => ({
              x: x(row.p50 ?? 0),
              y: y(row.passRate ?? 0),
            })),
          ).map((label, index) => {
            const { row, shape } = plotted[index]
            const cx = x(row.p50 ?? 0)
            const cy = y(row.passRate ?? 0)
            const right = label.side === 'right'
            const tx = right ? cx + 14 : cx - 14
            return (
              <g
                key={row.id}
                className={`cmp-point cmp-point-${shapes.indexOf(shape)}${row.baseline ? ' cmp-point-baseline' : ''}`}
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
                <ShapeMark shape={shape} x={cx} y={cy} />
                <text
                  x={tx}
                  y={label.y - 4}
                  textAnchor={right ? 'start' : 'end'}
                >
                  {row.label.length > 28
                    ? `${row.label.slice(0, 27)}…`
                    : row.label}
                </text>
                <text
                  x={tx}
                  y={label.y + 12}
                  textAnchor={right ? 'start' : 'end'}
                  className="cmp-point-note"
                >
                  {dollars(row.costPer100)} / 100
                  {row.baseline ? ' · baseline' : ''}
                </text>
              </g>
            )
          })}
        </svg>
      )}
      <figcaption>
        <ul className="cmp-tradeoff-key">
          {plotted.map(({ row, shape }, index) => (
            <li key={row.id} className={`cmp-point-${index % shapes.length}`}>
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
