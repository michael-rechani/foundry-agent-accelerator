import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  placeLabels,
  type LabelPoint,
} from '../src/benchmarks/compare/trade-off-labels.ts'

const area = { left: 50, right: 640, top: -4, bottom: 262 }

// The room a label's two lines take, checked against every mark, interval line and other label.
function boxOf(
  place: NonNullable<ReturnType<typeof placeLabels>[number]>,
  width: number,
) {
  const left = {
    start: place.x,
    middle: place.x - width / 2,
    end: place.x - width,
  }[place.anchor]
  return {
    left,
    right: left + width,
    top: place.y - 16,
    bottom: place.y + 15,
  }
}
function assertClear(points: LabelPoint[]) {
  const places = placeLabels(points, area)
  places.forEach((place, index) => {
    assert.ok(place, `label ${index} has a place`)
    const box = boxOf(place, points[index].width)
    points.forEach(({ x, interval, y }, other) => {
      const [top, bottom] = interval ?? [y - 7, y + 7]
      const crosses =
        box.left < x && x < box.right && box.top < bottom && top < box.bottom
      assert.ok(!crosses, `label ${index} is clear of line ${other}`)
      if (other <= index) return
      const next = boxOf(places[other]!, points[other].width)
      assert.ok(
        box.left >= next.right ||
          next.left >= box.right ||
          box.top >= next.bottom ||
          next.top >= box.bottom,
        `labels ${index} and ${other} are apart`,
      )
    })
  })
  return places
}

test('a label never crosses another run’s interval line', () => {
  // Two runs with the same pass rate and close reply times, and a third far to the right.
  const [baseline] = assertClear([
    { x: 136, y: 64, interval: [30, 130], width: 161 },
    { x: 193, y: 64, interval: [30, 130], width: 112 },
    { x: 536, y: 160, interval: [98, 222], width: 112 },
  ])
  assert.equal(baseline?.anchor, 'middle')
})

test('a label with no free place is left to the list under the chart', () => {
  const wall = (x: number): LabelPoint => ({
    x,
    y: 130,
    interval: [0, 260],
    width: 160,
  })
  assert.deepEqual(
    placeLabels([100, 200, 300, 400, 500, 600].map(wall), area),
    Array(6).fill(null),
  )
})
