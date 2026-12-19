import { percent, scaleTo, seconds, type ChartPoint } from './experiments'

const WIDTH = 420
const HEIGHT = 220
const LEFT = 44
const RIGHT = WIDTH - 16
const TOP = 12
const BOTTOM = HEIGHT - 38
const CHAR = 6.4

type Spot = { x: number; y: number; anchor: 'start' | 'end' | 'middle' }

// Puts each label beside its dot, on the side that covers the fewest other dots and labels.
function placeLabels(
  labelled: ChartPoint[],
  dots: { id: string; x: number; y: number }[],
) {
  const spots = new Map<string, Spot>()
  const boxes: [number, number, number, number][] = []
  for (const point of labelled) {
    const dot = dots.find((item) => item.id === point.id)!
    const width = point.label.length * CHAR
    const options: Spot[] = [
      { x: dot.x + 11, y: dot.y + 4, anchor: 'start' },
      { x: dot.x - 11, y: dot.y + 4, anchor: 'end' },
      { x: dot.x, y: dot.y - 13, anchor: 'middle' },
      { x: dot.x, y: dot.y + 22, anchor: 'middle' },
      { x: dot.x - 4, y: dot.y - 26, anchor: 'start' },
      { x: dot.x - 4, y: dot.y + 36, anchor: 'start' },
      { x: dot.x + 4, y: dot.y - 26, anchor: 'end' },
      { x: dot.x + 4, y: dot.y + 36, anchor: 'end' },
    ]
    const box = (spot: Spot): [number, number, number, number] => {
      const left =
        spot.anchor === 'start'
          ? spot.x
          : spot.anchor === 'end'
            ? spot.x - width
            : spot.x - width / 2
      return [left, spot.y - 10, left + width, spot.y + 3]
    }
    const clashes = (spot: Spot) => {
      const [l, t, r, b] = box(spot)
      const outside = l < 0 || r > WIDTH || t < 0 || b > HEIGHT
      const hits =
        dots.filter(
          (item) =>
            !(
              item.x + 8 < l ||
              item.x - 8 > r ||
              item.y + 8 < t ||
              item.y - 8 > b
            ),
        ).length +
        boxes.filter(
          ([bl, bt, br, bb]) => !(br < l || bl > r || bb < t || bt > b),
        ).length
      return hits + (outside ? 10 : 0)
    }
    const spot = options.reduce((best, next) =>
      clashes(next) < clashes(best) ? next : best,
    )
    boxes.push(box(spot))
    spots.set(point.id, spot)
  }
  return spots
}

// One small chart: quality against typical reply time for every setup in the report.
// The table next to it lists the same numbers, so the chart adds a picture, not facts.
export function ExperimentChart({
  points,
  baselineId,
  selectedId,
}: {
  points: ChartPoint[]
  baselineId: string
  selectedId: string
}) {
  const rates = points.map((point) => point.rate)
  const xMax = Math.max(
    5,
    Math.ceil(Math.max(...points.map((p) => p.seconds)) / 5) * 5,
  )
  let yMin = Math.max(0, Math.floor((Math.min(...rates) - 0.05) * 10) / 10)
  const yMax = Math.min(1, Math.ceil((Math.max(...rates) + 0.02) * 10) / 10)
  if (yMax <= yMin) yMin = Math.max(0, yMax - 0.1)
  const x = (value: number) => scaleTo(value, [0, xMax], [LEFT, RIGHT])
  const y = (value: number) => scaleTo(value, [yMin, yMax], [BOTTOM, TOP])
  const yTicks = [yMin, (yMin + yMax) / 2, yMax]
  const xTicks = [0, xMax / 2, xMax]
  const spots = placeLabels(
    points.filter((p) => p.id === selectedId || p.id === baselineId),
    points.map((p) => ({ id: p.id, x: x(p.seconds), y: y(p.rate) })),
  )
  return (
    <figure className="exp-chart">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`Quality against typical reply time for ${points.length} setups. The table below lists the same numbers.`}
      >
        {yTicks.map((tick) => (
          <g key={`y${tick}`}>
            <line
              className="exp-grid"
              x1={LEFT}
              x2={RIGHT}
              y1={y(tick)}
              y2={y(tick)}
            />
            <text
              className="exp-tick"
              x={LEFT - 6}
              y={y(tick) + 4}
              textAnchor="end"
            >
              {Math.round(tick * 100)}%
            </text>
          </g>
        ))}
        {xTicks.map((tick, index) => (
          <text
            key={`x${tick}`}
            className="exp-tick"
            x={x(tick)}
            y={BOTTOM + 16}
            textAnchor={index === 0 ? 'start' : index === 2 ? 'end' : 'middle'}
          >
            {tick} s
          </text>
        ))}
        {points.map((point) => {
          const baseline = point.id === baselineId
          const selected = point.id === selectedId
          const cx = x(point.seconds)
          const cy = y(point.rate)
          const spot = spots.get(point.id)
          return (
            <g key={point.id}>
              <title>{`${point.label}: ${percent(point.rate)} pass rate, ${seconds(point.seconds)} typical reply`}</title>
              {baseline ? (
                <rect
                  className="exp-baseline"
                  x={cx - 5}
                  y={cy - 5}
                  width="10"
                  height="10"
                />
              ) : (
                <circle
                  className={selected ? 'exp-selected' : 'exp-other'}
                  cx={cx}
                  cy={cy}
                  r={selected ? 6 : 4.5}
                />
              )}
              {spot && (
                <text
                  className="exp-point-label"
                  x={spot.x}
                  y={spot.y}
                  textAnchor={spot.anchor}
                >
                  {point.label}
                </text>
              )}
            </g>
          )
        })}
      </svg>
      <figcaption>
        Higher is better quality. Further left is faster. The square is the
        baseline; the filled dot is the setup you picked.
      </figcaption>
    </figure>
  )
}
