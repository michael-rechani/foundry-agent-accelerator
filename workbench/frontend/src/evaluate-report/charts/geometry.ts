// The arithmetic behind the chart components: scales, ticks, paths and text alternatives.
// Uses erasable TypeScript only so `node --test` can import it directly.
// Nothing here smooths, rounds away or makes up a value. Every drawn point is one the caller passed in.

// `green` is the pass colour: use it for a result that meets its limit. The other tones are for plain series.
export type ChartTone =
  'teal' | 'blue' | 'amber' | 'lime' | 'red' | 'green' | 'violet' | 'orange'

// The order the palette is handed out in when a chart has several unnamed series.
export const toneOrder: ChartTone[] = ['teal', 'blue', 'amber', 'lime', 'red']

// How one value sits against a limit: green, amber or red. The words go with the colour so it is never the only cue.
export type PointStatus = 'pass' | 'watch' | 'fail'

export const statusWords: Record<PointStatus, string> = {
  pass: 'Meets the limit',
  watch: 'Close to the limit',
  fail: 'Below the limit',
}

// For a measure where higher is better, such as a pass rate. `margin` is how far under the limit still counts as close.
export function statusAgainst(
  value: number,
  limit: number,
  margin = 0.05,
): PointStatus {
  if (value >= limit) return 'pass'
  return value >= limit - margin ? 'watch' : 'fail'
}

// A dashed limit line. `better` shades the side of the line that counts as good.
export type Threshold = {
  value: number
  label: string
  better?: 'above' | 'below'
}

export type LinePoint = {
  // The text under the point on the x axis and in its tooltip, for example "Repeat 2".
  label: string
  value: number
  // Colours the marker and adds a word to the text alternative. Only set it when there is a limit to compare with.
  status?: PointStatus
  // Overrides the colour of this point, for a list of values from different series.
  tone?: ChartTone
}

// A line needs at least this many points to be called a trend.
export const MIN_TREND_POINTS = 3

export const isTrend = (
  points: readonly unknown[],
  minimum = MIN_TREND_POINTS,
) => points.length >= minimum

const trim = (value: number, digits: number) => Number(value.toFixed(digits))

export function scaleLinear(
  value: number,
  from: readonly [number, number],
  to: readonly [number, number],
) {
  const span = from[1] - from[0]
  if (span === 0) return (to[0] + to[1]) / 2
  return to[0] + ((value - from[0]) / span) * (to[1] - to[0])
}

// Ticks at 1, 2 or 5 times a power of ten, between the two ends (inclusive).
export function niceTicks(low: number, high: number, wanted = 4): number[] {
  if (!(high > low)) return [low]
  const raw = (high - low) / Math.max(1, wanted)
  const power = 10 ** Math.floor(Math.log10(raw))
  const unit = raw / power
  const step = (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 5 ? 5 : 10) * power
  const first = Math.ceil(low / step - 1e-9)
  const last = Math.floor(high / step + 1e-9)
  const ticks: number[] = []
  for (let index = first; index <= last; index++)
    ticks.push(trim(index * step, 10))
  return ticks
}

// The y range that shows every value and the threshold with a little room, kept inside `clamp` when given.
// The room never takes a range of positive values below zero.
export function valueDomain(
  values: readonly number[],
  clamp?: readonly [number, number],
): [number, number] {
  const low = Math.min(...values)
  const high = Math.max(...values)
  const room =
    high === low ? Math.max(Math.abs(high) * 0.05, 0.01) : (high - low) * 0.2
  let from = low >= 0 ? Math.max(0, low - room) : low - room
  let to = high + room
  if (clamp) {
    from = Math.max(from, clamp[0])
    to = Math.min(to, clamp[1])
    if (to <= from) [from, to] = [clamp[0], clamp[1]]
  }
  return [from, to]
}

export type LineBox = {
  width: number
  height: number
  left: number
  right: number
  top: number
  bottom: number
}

export type LineLayout = {
  domain: [number, number]
  ticks: { value: number; y: number }[]
  dots: { x: number; y: number; label: string; value: number }[]
  line: string
  // Empty when the axis doesn't start at zero.
  area: string
  thresholdY: number | null
}

// A fill down to the axis reads as an amount, so it is only honest when the axis starts at zero.
export const startsAtZero = (domain: readonly [number, number]) =>
  domain[0] === 0

// Where an axis starts, in words. A start too small for the format would read as zero, so it is not quoted.
export const axisStart = (
  domain: readonly [number, number],
  format: (value: number) => string,
) =>
  format(domain[0]) === format(0)
    ? 'does not start at zero'
    : `starts at ${format(domain[0])}, not zero`

// The small print under a chart whose axis starts somewhere else, so a small change is not read as a large one.
export const axisNote = (
  domain: readonly [number, number],
  format: (value: number) => string,
) =>
  startsAtZero(domain)
    ? null
    : `The vertical axis ${axisStart(domain, format)}, so small changes look larger.`

const path = (dots: { x: number; y: number }[]) =>
  dots
    .map(
      (dot, index) => `${index ? 'L' : 'M'}${trim(dot.x, 2)} ${trim(dot.y, 2)}`,
    )
    .join(' ')

// Where every point, tick and the threshold of a line chart sit inside its box.
export function lineLayout(
  points: readonly LinePoint[],
  box: LineBox,
  options: {
    threshold?: number | null
    clamp?: readonly [number, number]
  } = {},
): LineLayout {
  const threshold = options.threshold ?? null
  const values = points.map((point) => point.value)
  const seen = threshold === null ? values : [...values, threshold]
  const [lowest, highest] = valueDomain(seen, options.clamp)
  const ticks = niceTicks(lowest, highest, 3)
  const domain: [number, number] = [
    Math.min(lowest, ...ticks),
    Math.max(highest, ...ticks),
  ]
  const floor = box.height - box.bottom
  const y = (value: number) => scaleLinear(value, domain, [floor, box.top])
  const x = (index: number) =>
    points.length === 1
      ? (box.left + (box.width - box.right)) / 2
      : scaleLinear(
          index,
          [0, points.length - 1],
          [box.left, box.width - box.right],
        )
  const dots = points.map((point, index) => ({
    x: x(index),
    y: y(point.value),
    label: point.label,
    value: point.value,
  }))
  const area =
    dots.length && startsAtZero(domain)
      ? `${path(dots)} L${trim(dots[dots.length - 1].x, 2)} ${floor} L${trim(dots[0].x, 2)} ${floor} Z`
      : ''
  return {
    domain,
    ticks: ticks.map((value) => ({ value, y: y(value) })),
    dots,
    line: path(dots),
    area,
    thresholdY: threshold === null ? null : y(threshold),
  }
}

// Like lineLayout, but the points sit in the middle of equal slots, so one or two values still look placed rather than pushed to an edge.
export function stripLayout(
  points: readonly LinePoint[],
  box: LineBox,
  options: {
    threshold?: number | null
    clamp?: readonly [number, number]
  } = {},
): LineLayout {
  const base = lineLayout(points, box, options)
  const slot = (box.width - box.right - box.left) / Math.max(points.length, 1)
  return {
    ...base,
    dots: base.dots.map((dot, index) => ({
      ...dot,
      x: trim(box.left + slot * (index + 0.5), 2),
    })),
  }
}

// The strip's box for a measured container width, so it is drawn at 1:1 and fills the card at any size.
// Before a width is known (or when it is not a usable number) the box keeps its own width.
export function fitBox(
  box: LineBox,
  measured: number | null | undefined,
  minimum = 320,
): LineBox {
  if (!measured || !Number.isFinite(measured)) return box
  return { ...box, width: Math.max(minimum, Math.round(measured)) }
}

// Which x labels to print so they never touch: all of them when there are few, otherwise about `most` of them, always including the first and last.
export function labelIndexes(count: number, most = 7): number[] {
  if (count <= most) return Array.from({ length: count }, (_, index) => index)
  const step = Math.ceil((count - 1) / (most - 1))
  const picked: number[] = []
  for (let index = 0; index < count - 1; index += step) picked.push(index)
  const last = count - 1
  if (last - picked[picked.length - 1] < step / 2) picked.pop()
  picked.push(last)
  return picked
}

// The bars of a list share one scale from zero. A measured value is never drawn below zero or above the scale.
export function barPercent(value: number, max: number) {
  if (!(max > 0)) return 0
  return trim(Math.max(0, Math.min(100, (value / max) * 100)), 2)
}

export type Segment = {
  key: string
  label: string
  value: number
  tone?: ChartTone
}

export type SegmentShare = Segment & {
  tone: ChartTone
  share: number
  // Where the segment starts and how wide it is, as percentages of the whole bar.
  start: number
  width: number
}

// Splits a bar into the shares of its parts. A part with nothing in it is left out.
export function segmentShares(segments: readonly Segment[]): SegmentShare[] {
  const kept = segments.filter((segment) => segment.value > 0)
  const total = kept.reduce((sum, segment) => sum + segment.value, 0)
  let start = 0
  return kept.map((segment, index) => {
    const share = segment.value / total
    const shown = {
      ...segment,
      tone: segment.tone ?? toneOrder[index % toneOrder.length],
      share,
      start: trim(start * 100, 3),
      width: trim(share * 100, 3),
    }
    start += share
    return shown
  })
}

// The sign is always shown so a change is never told by colour alone.
export const signedText = (value: number, shown: string) =>
  value > 0 ? `+${shown}` : value < 0 ? `\u2212${shown}` : shown

export type DeltaTone = 'good' | 'bad' | 'neutral'

// Whether a change is good, bad or neither, given which direction is better.
export function deltaTone(
  delta: number,
  better: 'higher' | 'lower',
): DeltaTone {
  if (delta === 0) return 'neutral'
  return delta > 0 === (better === 'higher') ? 'good' : 'bad'
}

// The sentences that stand in for a line chart for people who cannot see it.
export function lineSummary(
  title: string,
  points: readonly LinePoint[],
  format: (value: number) => string,
  threshold?: { value: number; label: string } | null,
) {
  if (!points.length) return `${title}: no values in this report.`
  const first = points[0]
  const last = points[points.length - 1]
  const low = points.reduce((a, b) => (b.value < a.value ? b : a))
  const high = points.reduce((a, b) => (b.value > a.value ? b : a))
  const parts = [
    `${title}: ${points.length} ${points.length === 1 ? 'value' : 'values'}.`,
    points.length > 1
      ? `${first.label} ${format(first.value)}, ${last.label} ${format(last.value)}.`
      : `${first.label} ${format(first.value)}.`,
  ]
  if (low.value !== high.value)
    parts.push(
      `Lowest ${format(low.value)} at ${low.label}, highest ${format(high.value)} at ${high.label}.`,
    )
  if (threshold) parts.push(`${threshold.label}: ${format(threshold.value)}.`)
  if (last.status) parts.push(`Latest: ${statusWords[last.status]}.`)
  return parts.join(' ')
}
