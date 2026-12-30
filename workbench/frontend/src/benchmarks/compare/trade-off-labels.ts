// Where each point's label goes on the trade-off chart, so no text sits on a mark, an interval line or other text.
// Uses erasable TypeScript only so `node --test` can import it directly.
export type LabelPoint = {
  x: number
  y: number
  // The top and bottom of the point's interval line, when it has one.
  interval: [number, number] | null
  // The width of its two-line label.
  width: number
}
export type LabelPlace = {
  x: number
  // The middle of the two lines.
  y: number
  anchor: 'start' | 'end' | 'middle'
}
type Area = { left: number; right: number; top: number; bottom: number }

// Half the height of a two-line label.
const HALF = 17
const MARK = 10
const GAP = 14
const LINE = 4

const labelBox = ({ x, y, anchor }: LabelPlace, width: number): Area => {
  const left =
    anchor === 'start' ? x : anchor === 'end' ? x - width : x - width / 2
  return { left, right: left + width, top: y - HALF, bottom: y + HALF }
}
const overlaps = (a: Area, b: Area) =>
  a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom

const near = (limit: number, from = 0) => {
  const steps: number[] = from ? [] : [0]
  for (let step = from + 8; step <= limit; step += 8) steps.push(step, -step)
  return steps
}

// Beside the point first, then under or over its own interval line, then further up or down beside it.
// Null when no spot is free: the list under the chart still names the run and its values.
export function placeLabels(
  points: LabelPoint[],
  area: Area,
): (LabelPlace | null)[] {
  const marks = points.flatMap(({ x, y, interval }): Area[] => [
    { left: x - MARK, right: x + MARK, top: y - MARK, bottom: y + MARK },
    ...(interval
      ? [
          {
            left: x - LINE,
            right: x + LINE,
            top: Math.min(...interval),
            bottom: Math.max(...interval),
          },
        ]
      : []),
  ])
  const taken: Area[] = []
  return points.map(({ x, y, interval, width }) => {
    const beside = (steps: number[]) =>
      steps.flatMap((step): LabelPlace[] => [
        { x: x + GAP, y: y + step, anchor: 'start' },
        { x: x - GAP, y: y + step, anchor: 'end' },
      ])
    const middle = Math.min(
      Math.max(x, area.left + width / 2),
      area.right - width / 2,
    )
    const [top, bottom] = interval
      ? [Math.min(...interval), Math.max(...interval)]
      : [y - MARK, y + MARK]
    const inline = (from: number, direction: 1 | -1) =>
      near(120)
        .filter((step) => step >= 0)
        .map((step): LabelPlace => ({
          x: middle,
          y: from + direction * (HALF + 6 + step),
          anchor: 'middle',
        }))
    const place = [
      ...beside(near(40)),
      ...inline(bottom, 1),
      ...inline(top, -1),
      ...beside(near(104, 40)),
    ].find((spot) => {
      const box = labelBox(spot, width)
      return (
        box.left >= area.left &&
        box.right <= area.right &&
        box.top >= area.top &&
        box.bottom <= area.bottom &&
        ![...marks, ...taken].some((other) => overlaps(box, other))
      )
    })
    if (!place) return null
    taken.push(labelBox(place, width))
    return place
  })
}
