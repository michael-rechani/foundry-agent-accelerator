import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  axisNote,
  barPercent,
  deltaTone,
  fitBox,
  isTrend,
  labelIndexes,
  lineLayout,
  lineSummary,
  niceTicks,
  scaleLinear,
  segmentShares,
  signedText,
  statusAgainst,
  stripLayout,
  valueDomain,
} from '../src/evaluate-report/charts/geometry.ts'

const box = {
  width: 400,
  height: 200,
  left: 40,
  right: 20,
  top: 10,
  bottom: 30,
}
const percent = (value: number) => `${Math.round(value * 100)}%`

describe('scales and ticks', () => {
  it('maps a value linearly and centres a flat range', () => {
    assert.equal(scaleLinear(5, [0, 10], [100, 0]), 50)
    assert.equal(scaleLinear(0, [0, 10], [100, 0]), 100)
    assert.equal(scaleLinear(3, [3, 3], [0, 10]), 5)
  })

  it('picks round ticks inside the range', () => {
    assert.deepEqual(niceTicks(0, 1, 4), [0, 0.5, 1])
    assert.deepEqual(niceTicks(0, 1, 5), [0, 0.2, 0.4, 0.6, 0.8, 1])
    assert.deepEqual(niceTicks(0.78, 0.92, 3), [0.8, 0.85, 0.9])
    assert.deepEqual(niceTicks(2, 2), [2])
  })

  it('keeps the domain inside the clamp and gives a flat series some room', () => {
    const [from, to] = valueDomain([0.99, 1], [0, 1])
    assert.ok(from >= 0 && to <= 1)
    const [low, high] = valueDomain([0.5, 0.5])
    assert.ok(low < 0.5 && high > 0.5)
  })
})

describe('line layout', () => {
  const points = [
    { label: 'Repeat 1', value: 0.825 },
    { label: 'Repeat 2', value: 0.875 },
    { label: 'Repeat 3', value: 0.875 },
  ]

  it('puts every point where the caller said, with no smoothing', () => {
    const layout = lineLayout(points, box, { clamp: [0, 1] })
    assert.equal(layout.dots.length, 3)
    assert.deepEqual(
      layout.dots.map((dot) => dot.value),
      [0.825, 0.875, 0.875],
    )
    assert.equal(layout.dots[0].x, 40)
    assert.equal(layout.dots[2].x, 380)
    assert.ok(layout.dots[1].y < layout.dots[0].y)
    assert.equal(layout.dots[1].y, layout.dots[2].y)
    assert.match(layout.line, /^M40 [\d.]+ L210 [\d.]+ L380 [\d.]+$/)
  })

  it('fills down to the axis only when the axis starts at zero', () => {
    const cut = lineLayout(points, box, { clamp: [0, 1] })
    assert.equal(cut.area, '')
    assert.match(
      axisNote(cut.domain, percent) ?? '',
      /starts at \d+%, not zero/,
    )
    const zero = lineLayout(
      [0.1, 0.5, 0.9].map((value) => ({ label: '', value })),
      box,
    )
    assert.equal(zero.domain[0], 0)
    assert.match(zero.area, /Z$/)
    assert.equal(axisNote(zero.domain, percent), null)
    // A start that would round to zero is not quoted as "$0.000, not zero".
    assert.match(
      axisNote([0.0004, 0.06], (value) => `$${value.toFixed(3)}`) ?? '',
      /^The vertical axis does not start at zero,/,
    )
  })

  it('draws the threshold on the same scale as the points', () => {
    const layout = lineLayout(points, box, { threshold: 0.84, clamp: [0, 1] })
    assert.ok(layout.thresholdY !== null)
    assert.ok(layout.thresholdY! < layout.dots[0].y)
    assert.ok(layout.thresholdY! > layout.dots[1].y)
    assert.equal(lineLayout(points, box).thresholdY, null)
  })

  it('needs three points to count as a trend', () => {
    assert.equal(isTrend(points.slice(0, 2)), false)
    assert.equal(isTrend(points), true)
    assert.equal(lineLayout([], box).line, '')
  })

  it('chooses x labels that always include the first and last', () => {
    assert.deepEqual(labelIndexes(3), [0, 1, 2])
    const many = labelIndexes(30)
    assert.equal(many[0], 0)
    assert.equal(many[many.length - 1], 29)
    assert.ok(many.length <= 7)
  })
})

describe('text alternatives', () => {
  it('states the first, last, lowest and highest values and the threshold', () => {
    const text = lineSummary(
      'Pass rate',
      [
        { label: 'Repeat 1', value: 0.825 },
        { label: 'Repeat 2', value: 0.875 },
        { label: 'Repeat 3', value: 0.85 },
      ],
      (value) => `${(value * 100).toFixed(1)}%`,
      { value: 0.84, label: 'Lowest accepted' },
    )
    assert.match(text, /3 values/)
    assert.match(text, /Repeat 1 82\.5%, Repeat 3 85\.0%/)
    assert.match(text, /Lowest 82\.5% at Repeat 1, highest 87\.5% at Repeat 2/)
    assert.match(text, /Lowest accepted: 84\.0%/)
  })

  it('says so when there is nothing to show', () => {
    assert.equal(
      lineSummary('Pass rate', [], percent),
      'Pass rate: no values in this report.',
    )
  })
})

describe('bars and shares', () => {
  it('keeps a bar inside its scale', () => {
    assert.equal(barPercent(0.5, 1), 50)
    assert.equal(barPercent(2, 1), 100)
    assert.equal(barPercent(-1, 1), 0)
    assert.equal(barPercent(1, 0), 0)
  })

  it('splits a bar by share and leaves out empty parts', () => {
    const shares = segmentShares([
      { key: 'a', label: 'A', value: 58 },
      { key: 'b', label: 'B', value: 0 },
      { key: 'c', label: 'C', value: 42, tone: 'red' },
    ])
    assert.deepEqual(
      shares.map((share) => share.key),
      ['a', 'c'],
    )
    assert.equal(shares[0].start, 0)
    assert.equal(shares[0].width, 58)
    assert.equal(shares[1].start, 58)
    assert.equal(shares[1].tone, 'red')
    assert.deepEqual(segmentShares([{ key: 'x', label: 'X', value: 0 }]), [])
  })
})

describe('change pills', () => {
  it('always shows the sign and reads the direction by what is better', () => {
    assert.equal(signedText(25, '25%'), '+25%')
    assert.equal(signedText(-8, '8%'), '\u22128%')
    assert.equal(signedText(0, '0%'), '0%')
    assert.equal(deltaTone(5, 'higher'), 'good')
    assert.equal(deltaTone(5, 'lower'), 'bad')
    assert.equal(deltaTone(-5, 'lower'), 'good')
    assert.equal(deltaTone(0, 'lower'), 'neutral')
  })
})

describe('status against a limit', () => {
  it('rates a value that is higher-is-better', () => {
    assert.equal(statusAgainst(0.9, 0.85), 'pass')
    assert.equal(statusAgainst(0.85, 0.85), 'pass')
    assert.equal(statusAgainst(0.82, 0.85), 'watch')
    assert.equal(statusAgainst(0.7, 0.85), 'fail')
  })

  it('adds the rating of the latest point to the text alternative', () => {
    const text = lineSummary(
      'Pass rate',
      [
        { label: 'A', value: 0.9, status: 'pass' },
        { label: 'B', value: 0.7, status: 'fail' },
      ],
      percent,
    )
    assert.match(text, /Latest: Below the limit\./)
  })
})

describe('strip layout', () => {
  it('puts each point in the middle of its own slot', () => {
    const layout = stripLayout(
      [
        { label: 'A', value: 0.5 },
        { label: 'B', value: 0.7 },
      ],
      box,
      { clamp: [0, 1] },
    )
    const slot = (box.width - box.left - box.right) / 2
    assert.equal(layout.dots[0].x, box.left + slot / 2)
    assert.equal(layout.dots[1].x, box.left + slot * 1.5)
  })

  it('fits the box to a measured width and keeps the default until one is known', () => {
    assert.equal(fitBox(box, 1600).width, 1600)
    assert.equal(fitBox(box, 100).width, 320)
    assert.equal(fitBox(box, null), box)
    assert.equal(fitBox(box, Number.NaN), box)
    const wide = stripLayout(
      [
        { label: 'A', value: 0.5 },
        { label: 'B', value: 0.7 },
      ],
      fitBox(box, 1600),
      { clamp: [0, 1] },
    )
    const slot = (1600 - box.left - box.right) / 2
    assert.equal(wide.dots[1].x, box.left + slot * 1.5)
  })
})
