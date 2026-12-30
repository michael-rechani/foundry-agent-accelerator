// The arithmetic behind the time-series chart: several series on one time axis, with gaps where a value was not measured.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Nothing here smooths or fills in. A missing value ends a line segment, and every drawn point is one the caller passed in.
import {
  niceTicks,
  scaleLinear,
  startsAtZero,
  statusWords,
  valueDomain,
  type ChartTone,
  type LineBox,
  type PointStatus,
} from './geometry.ts'

export type TimeSeries = {
  id: string
  name: string
  tone: ChartTone
  // One value per moment, in the same order. null means not measured.
  values: (number | null)[]
  // Rates a value against a limit. It colours the point and adds a word to the text alternative.
  status?: (value: number) => PointStatus
}

export type TimeMoment = {
  key: string
  // Milliseconds since the epoch.
  time: number
  // What the moment is, for example a run id.
  title: string
  // When it happened, written out.
  when: string
  // Small print for the tooltip, for example "40 cases".
  detail?: string
}

export type SeriesDot = { index: number; x: number; y: number; value: number }

export type SeriesLayout = {
  domain: [number, number]
  ticks: { value: number; y: number }[]
  xs: number[]
  timeTicks: { x: number; time: number }[]
  series: {
    id: string
    line: string
    // Empty when the axis doesn't start at zero.
    area: string
    dots: SeriesDot[]
  }[]
  thresholdY: number | null
}

const trim = (value: number, digits: number) => Number(value.toFixed(digits))

export const MIN_SERIES_POINTS = 3

// How many values of a series were measured.
export const measuredCount = (values: readonly (number | null)[]) =>
  values.reduce<number>((sum, value) => sum + (value === null ? 0 : 1), 0)

// Times from the first to the last, evenly spread, for the labels under the axis.
export function timeTicks(first: number, last: number, wanted = 5): number[] {
  if (!(last > first)) return [first]
  const count = Math.max(2, wanted)
  return Array.from({ length: count }, (_, index) =>
    Math.round(first + ((last - first) * index) / (count - 1)),
  )
}

const DAY = 86_400_000

// A short label for a time on the axis: the clock time when the range is within two days, the date otherwise.
export function axisLabel(time: number, span: number, timeZone?: string) {
  const date = new Date(time)
  return span <= 2 * DAY
    ? date.toLocaleTimeString('en-US', {
        hour: 'numeric',
        minute: '2-digit',
        timeZone,
      })
    : date.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        timeZone,
      })
}

const path = (dots: { x: number; y: number }[]) =>
  dots
    .map(
      (dot, index) => `${index ? 'L' : 'M'}${trim(dot.x, 2)} ${trim(dot.y, 2)}`,
    )
    .join(' ')

// Splits the dots into runs of neighbours. A value that was not measured ends a run, so no line crosses it.
export function segments(
  values: readonly (number | null)[],
  dots: readonly SeriesDot[],
): SeriesDot[][] {
  const byIndex = new Map(dots.map((dot) => [dot.index, dot]))
  const runs: SeriesDot[][] = []
  let current: SeriesDot[] = []
  values.forEach((value, index) => {
    const dot = value === null ? undefined : byIndex.get(index)
    if (dot) current.push(dot)
    else if (current.length) {
      runs.push(current)
      current = []
    }
  })
  if (current.length) runs.push(current)
  return runs
}

// Where every point, tick and the threshold sit inside the box. Points are placed by their time, so uneven gaps between runs stay uneven.
export function seriesLayout(
  times: readonly number[],
  series: readonly TimeSeries[],
  box: LineBox,
  options: {
    threshold?: number | null
    clamp?: readonly [number, number]
    timeZone?: string
  } = {},
): SeriesLayout {
  const threshold = options.threshold ?? null
  const measured = series.flatMap((item) =>
    item.values.filter((value): value is number => value !== null),
  )
  const seen = threshold === null ? measured : [...measured, threshold]
  const [lowest, highest] = valueDomain(
    seen.length ? seen : [0, 1],
    options.clamp,
  )
  const ticks = niceTicks(lowest, highest, 3)
  const domain: [number, number] = [
    Math.min(lowest, ...ticks),
    Math.max(highest, ...ticks),
  ]
  const floor = box.height - box.bottom
  const y = (value: number) => scaleLinear(value, domain, [floor, box.top])
  const first = times.length ? Math.min(...times) : 0
  const last = times.length ? Math.max(...times) : 0
  const inset = 8
  const xRange: [number, number] = [box.left + inset, box.width - box.right]
  const x = (time: number) =>
    last === first
      ? (xRange[0] + xRange[1]) / 2
      : scaleLinear(time, [first, last], [xRange[0], xRange[1] - inset])
  const xs = times.map(x)
  const labelled = timeTicks(first, last, 5)
  return {
    domain,
    ticks: ticks.map((value) => ({ value, y: y(value) })),
    xs,
    timeTicks: labelled.map((time) => ({ x: x(time), time })),
    series: series.map((item) => {
      const dots: SeriesDot[] = []
      item.values.forEach((value, index) => {
        if (value !== null && index < xs.length)
          dots.push({ index, x: xs[index], y: y(value), value })
      })
      const runs = segments(item.values, dots)
      return {
        id: item.id,
        dots,
        line: runs.map(path).join(' '),
        area: (startsAtZero(domain) ? runs : [])
          .filter((run) => run.length > 1)
          .map(
            (run) =>
              `${path(run)} L${trim(run[run.length - 1].x, 2)} ${floor} L${trim(run[0].x, 2)} ${floor} Z`,
          )
          .join(' '),
      }
    }),
    thresholdY: threshold === null ? null : y(threshold),
  }
}

// The sentences that stand in for the chart for people who cannot see it.
export function seriesSummary(
  title: string,
  moments: readonly TimeMoment[],
  series: readonly TimeSeries[],
  format: (value: number) => string,
  threshold?: { value: number; label: string } | null,
) {
  const parts = [
    `${title}: ${moments.length} ${moments.length === 1 ? 'point' : 'points'}${moments.length > 1 ? `, from ${moments[0].when} to ${moments[moments.length - 1].when}` : ''}.`,
  ]
  for (const item of series) {
    const taken = item.values
      .map((value, index) => ({ value, index }))
      .filter(
        (entry): entry is { value: number; index: number } =>
          entry.value !== null,
      )
    if (!taken.length) {
      parts.push(`${item.name}: not measured.`)
      continue
    }
    const latest = taken[taken.length - 1]
    const low = taken.reduce((a, b) => (b.value < a.value ? b : a))
    const high = taken.reduce((a, b) => (b.value > a.value ? b : a))
    const text = [
      `${item.name}: latest ${format(latest.value)} at ${moments[latest.index].when}${item.status ? ` (${statusWords[item.status(latest.value)].toLowerCase()})` : ''}.`,
    ]
    if (low.value !== high.value)
      text.push(
        `Lowest ${format(low.value)} at ${moments[low.index].when}, highest ${format(high.value)} at ${moments[high.index].when}.`,
      )
    const missing = item.values.length - taken.length
    if (missing > 0)
      text.push(
        `${missing} ${missing === 1 ? 'point was' : 'points were'} not measured and ${missing === 1 ? 'leaves' : 'leave'} a gap.`,
      )
    parts.push(text.join(' '))
  }
  if (threshold) parts.push(`${threshold.label}: ${format(threshold.value)}.`)
  return parts.join(' ')
}
