import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  axisLabel,
  measuredCount,
  seriesLayout,
  seriesSummary,
  segments,
  timeTicks,
  type TimeMoment,
  type TimeSeries,
} from '../src/evaluate-report/charts/timeseries.ts'

const box = {
  width: 400,
  height: 200,
  left: 40,
  right: 20,
  top: 10,
  bottom: 30,
}
const DAY = 86_400_000
const times = [0, DAY, 4 * DAY, 5 * DAY]
const line = (values: (number | null)[]): TimeSeries => ({
  id: 'a',
  name: 'Line',
  tone: 'teal',
  values,
})

describe('seriesLayout', () => {
  it('places points by time, so uneven gaps stay uneven', () => {
    const layout = seriesLayout(times, [line([1, 2, 3, 4])], box)
    const [a, b, c, d] = layout.xs
    assert.ok(Math.abs((c - b) / (b - a) - 3) < 1e-9)
    assert.ok(d > c && c > b && b > a)
  })

  it('leaves a gap at a null instead of drawing through it or to zero', () => {
    const layout = seriesLayout(times, [line([1, null, 3, 4])], box)
    const drawn = layout.series[0]
    assert.equal(drawn.dots.length, 3)
    assert.equal(
      drawn.dots.find((dot) => dot.index === 1),
      undefined,
    )
    assert.equal((drawn.line.match(/M/g) ?? []).length, 2)
    assert.equal(drawn.line.includes('NaN'), false)
  })

  it('draws a lone measured value as a dot with no line segment', () => {
    const layout = seriesLayout(times, [line([null, 2, null, 4])], box)
    assert.equal(layout.series[0].dots.length, 2)
    assert.equal(layout.series[0].area, '')
  })

  it('fills under a line only when the axis starts at zero', () => {
    const cut = seriesLayout(times, [line([1.2, 1.25, 1.22, 1.24])], box)
    assert.ok(cut.domain[0] > 0)
    assert.equal(cut.series[0].area, '')
    const zero = seriesLayout(times, [line([0.1, 0.5, 0.9, 0.2])], box)
    assert.equal(zero.domain[0], 0)
    assert.match(zero.series[0].area, /Z$/)
  })

  it('joins straight between neighbours and does not smooth', () => {
    const layout = seriesLayout(times, [line([1, 2, 3, 4])], box)
    assert.equal(layout.series[0].line.includes('C'), false)
    assert.equal(layout.series[0].line.includes('Q'), false)
  })

  it('keeps several series on one scale and includes the threshold', () => {
    const layout = seriesLayout(
      times,
      [line([1, 2, 3, 4]), { ...line([5, 6, 7, 8]), id: 'b' }],
      box,
      { threshold: 9 },
    )
    assert.ok(layout.domain[1] >= 9)
    assert.ok(layout.domain[0] <= 1)
    assert.notEqual(layout.thresholdY, null)
    assert.ok((layout.thresholdY as number) < layout.series[0].dots[0].y)
  })

  it('respects the clamp so a rate never goes past 100%', () => {
    const layout = seriesLayout(times, [line([0.9, 0.95, 0.99, 1])], box, {
      clamp: [0, 1],
    })
    assert.ok(layout.domain[1] <= 1.0001)
  })
})

describe('segments', () => {
  it('splits on every missing value', () => {
    const layout = seriesLayout(
      [0, 1, 2, 3, 4],
      [line([1, 2, null, null, 5])],
      box,
    )
    const runs = segments([1, 2, null, null, 5], layout.series[0].dots)
    assert.deepEqual(
      runs.map((run) => run.map((dot) => dot.index)),
      [[0, 1], [4]],
    )
  })
})

describe('ticks and labels', () => {
  it('spreads time ticks from the first to the last time', () => {
    const ticks = timeTicks(0, 4 * DAY, 5)
    assert.equal(ticks[0], 0)
    assert.equal(ticks[4], 4 * DAY)
    assert.equal(timeTicks(5, 5).length, 1)
  })

  it('shows the clock within two days and the date beyond', () => {
    assert.match(axisLabel(Date.UTC(2025, 5, 3, 14, 5), DAY, 'UTC'), /2:05 PM/)
    assert.equal(
      axisLabel(Date.UTC(2025, 5, 3, 14, 5), 10 * DAY, 'UTC'),
      'Jun 3',
    )
  })

  it('counts measured values', () => {
    assert.equal(measuredCount([1, null, 0, null]), 2)
  })
})

describe('seriesSummary', () => {
  const moments: TimeMoment[] = times.map((time, index) => ({
    key: String(index),
    time,
    title: `run-${index}`,
    when: `day ${index}`,
  }))
  const pct = (value: number) => `${value}%`

  it('states the latest, lowest and highest and how many gaps there are', () => {
    const text = seriesSummary(
      'Quality',
      moments,
      [line([5, null, 9, 7])],
      pct,
      { value: 8, label: 'Limit' },
    )
    assert.match(text, /latest 7% at day 3/)
    assert.match(text, /Lowest 5% at day 0, highest 9% at day 2/)
    assert.match(text, /1 point was not measured and leaves a gap/)
    assert.match(text, /Limit: 8%/)
  })

  it('says so when a line has no measured value', () => {
    const text = seriesSummary(
      'Speed',
      moments,
      [line([null, null, null, null])],
      pct,
    )
    assert.match(text, /Line: not measured/)
  })
})
