import assert from 'node:assert/strict'
import { describe, it } from 'node:test'
import {
  ALL_TEST_SETS,
  GROUP_ABOVE,
  LATEST_TEST_SET,
  bucketCounts,
  computeKpis,
  defaultAgent,
  parseTrends,
  pointsDelta,
  relativeDelta,
  reportIdOf,
  selectPoints,
  settle,
  setupsOf,
  shortRun,
  testSetsOf,
  toRows,
  toSeries,
  type TrendFilters,
} from '../src/evaluate-report/trends/trends-model.ts'
import {
  FIXTURE_NOW,
  fixturePoints,
  fixtureTrends,
} from '../tests/helpers/trends-api.ts'

const UTC = 'UTC'
const filters: TrendFilters = {
  agent: 'support-agent',
  days: 30,
  testSet: ALL_TEST_SETS,
  origin: 'both',
}
const DAY = 86_400_000

describe('run counts per slice', () => {
  it('counts runs in equal slices and ignores times outside the range', () => {
    const counts = bucketCounts([1, 2, 5, 9, 10, 11, 0], 0, 10, 5)
    assert.deepEqual(counts, [1, 1, 1, 0, 2])
  })

  it('returns empty slices for an empty range', () => {
    assert.deepEqual(bucketCounts([1], 5, 5, 3), [0, 0, 0])
  })
})
describe('run ids', () => {
  it('opens the report before the first colon of a reference run', () => {
    assert.equal(reportIdOf('exp-2025-06-01:large-fixed'), 'exp-2025-06-01')
    assert.equal(
      reportIdOf('lab-run-20250601120000-0a1b2c'),
      'lab-run-20250601120000-0a1b2c',
    )
  })

  it('keeps the setup of a reference id and the tail of a Lab id when shortened', () => {
    assert.equal(shortRun('exp-1:cost'), 'exp-1:cost')
    assert.equal(
      shortRun('support-report-001:large-fixed'),
      'suppor\u2026:large-fixed',
    )
    assert.equal(
      shortRun('lab-run-20250601120000-0a1b2c'),
      'lab-run-\u20260a1b2c',
    )
  })

  it('keeps the full run id as the key and label of each row', () => {
    const [row] = toRows(fixturePoints({ runs: 1 }), UTC).rows
    assert.match(row.runId, /^support-agent-report-001:large-fixed$/)
    assert.equal(reportIdOf(row.runId), 'support-agent-report-001')
    assert.ok(row.key.endsWith(row.runId))
  })
})

describe('parseTrends', () => {
  it('distinguishes unavailable and unconfigured history without assuming a status for older Labs', () => {
    for (const status of ['not_configured', 'unavailable', 'connected']) {
      assert.equal(
        parseTrends({ ...fixtureTrends(), telemetryStatus: status })
          .telemetryStatus,
        status,
      )
    }
    assert.equal(parseTrends(fixtureTrends()).telemetryStatus, undefined)
  })

  it('sorts points from oldest to newest and keeps equal times in order', () => {
    const points = fixturePoints({ runs: 4 }).reverse()
    points[0].finishedAt = points[1].finishedAt
    const data = parseTrends(fixtureTrends(points))
    const times = data.points.map((point) => point.time)
    assert.deepEqual(
      times,
      [...times].sort((a, b) => a - b),
    )
  })

  it('keeps unmeasured values as null and never turns them into zero', () => {
    const points = fixturePoints({ runs: 3, unmeasured: [1] })
    const data = parseTrends(fixtureTrends(points))
    assert.equal(data.points[1].passRate, null)
    assert.equal(data.points[1].typicalReplyMs, null)
    assert.equal(data.points[1].costPer100, null)
  })

  it('treats values that are not usable numbers as not measured', () => {
    const [point] = fixturePoints({ runs: 1 })
    const data = parseTrends({
      ...fixtureTrends([point]),
      points: [
        {
          ...point,
          passRate: 1.4,
          typicalReplyMs: 'fast',
          slowReplyMs: -3,
          costPer100: Number.NaN,
        },
      ],
    })
    const [read] = data.points
    assert.equal(read.passRate, null)
    assert.equal(read.typicalReplyMs, null)
    assert.equal(read.slowReplyMs, null)
    assert.equal(read.costPer100, null)
  })

  it('leaves out points it cannot place', () => {
    const [point] = fixturePoints({ runs: 1 })
    const data = parseTrends({
      ...fixtureTrends([point]),
      points: [
        point,
        { ...point, runId: '' },
        { ...point, finishedAt: 'yesterday' },
        { ...point, origin: 'elsewhere' },
        null,
      ],
    })
    assert.equal(data.points.length, 1)
  })

  it('uses the readiness limit from the data, and 95% otherwise', () => {
    assert.equal(parseTrends(fixtureTrends()).readinessLimit, 0.95)
    assert.equal(
      parseTrends({ ...fixtureTrends(), readinessLimit: 0.9 }).readinessLimit,
      0.9,
    )
    assert.equal(
      parseTrends({ ...fixtureTrends(), readinessLimit: 7 }).readinessLimit,
      0.95,
    )
  })

  it('rejects a response that is not a trends response', () => {
    assert.throws(() => parseTrends({ points: [] }))
    assert.throws(() => parseTrends({ source: 'other', points: [] }))
    assert.throws(() => parseTrends('nope'))
  })

  it('adds agents seen in points to the agents it was told about', () => {
    const data = parseTrends({
      ...fixtureTrends(fixturePoints({ agent: 'b' })),
      agents: ['a'],
    })
    assert.deepEqual(data.agents, ['a', 'b'])
  })
})

describe('filters and ranges', () => {
  const both = [
    ...fixturePoints({ agent: 'support-agent', origin: 'reference', runs: 6 }),
    ...fixturePoints({
      agent: 'support-agent',
      origin: 'lab',
      testSet: 'hard-questions',
      runs: 4,
    }),
    ...fixturePoints({ agent: 'billing-agent', runs: 5 }),
  ]
  const data = parseTrends(fixtureTrends(both))

  it('starts on the agent with the latest run', () => {
    const later = parseTrends(
      fixtureTrends([
        ...fixturePoints({ agent: 'a', runs: 3 }),
        ...fixturePoints({ agent: 'z', runs: 3, spanDays: 2 }),
      ]),
    )
    assert.equal(defaultAgent(later), 'z')
  })

  it('filters by agent, origin and test set', () => {
    assert.equal(selectPoints(data, filters).length, 10)
    assert.equal(selectPoints(data, { ...filters, origin: 'lab' }).length, 4)
    const withCli = parseTrends(
      fixtureTrends([
        ...both,
        ...fixturePoints({ agent: 'support-agent', origin: 'cli', runs: 2 }),
      ]),
    )
    assert.equal(selectPoints(withCli, { ...filters, origin: 'cli' }).length, 2)
    assert.equal(
      selectPoints(withCli, { ...filters, origin: 'reference' }).length,
      6,
    )
    assert.equal(selectPoints(withCli, filters).length, 12)
    assert.equal(
      selectPoints(data, { ...filters, testSet: 'hard-questions' }).length,
      4,
    )
    assert.equal(
      selectPoints(data, { ...filters, agent: 'billing-agent' }).length,
      5,
    )
  })

  it('keeps only the runs inside the range', () => {
    const week = selectPoints(data, { ...filters, days: 7 })
    const anchor = Date.parse(FIXTURE_NOW)
    assert.ok(week.length > 0 && week.length < 10)
    assert.ok(week.every((point) => point.time > anchor - 7 * DAY))
  })

  it('puts the period before the range in `previous`', () => {
    const anchor = Date.parse(FIXTURE_NOW)
    const before = selectPoints(data, { ...filters, days: 7 }, 'previous')
    assert.ok(before.length > 0)
    assert.ok(
      before.every(
        (point) =>
          point.time >= anchor - 14 * DAY && point.time < anchor - 7 * DAY,
      ),
    )
  })

  it('lists the test sets of an agent for the origin chosen', () => {
    assert.deepEqual(testSetsOf(data, 'support-agent'), [
      'everyday-questions',
      'hard-questions',
    ])
    assert.deepEqual(testSetsOf(data, 'support-agent', 'lab'), [
      'hard-questions',
    ])
  })

  it('settles filters that point at something that is gone', () => {
    const settled = settle(data, {
      ...filters,
      agent: 'gone',
      testSet: 'also-gone',
    })
    assert.equal(settled.agent, defaultAgent(data))
    assert.equal(settled.testSet, ALL_TEST_SETS)
  })

  it('prefers a recent like-for-like history over newer one-offs or mixed setups', () => {
    const custom = fixturePoints({ origin: 'cli', testSet: 'custom', runs: 1 })
    const mixed = fixturePoints({
      origin: 'lab',
      testSet: 'mixed',
      runs: 3,
    }).map((point, index) => ({
      ...point,
      runId: `mixed-${index}`,
      model: `model-${index}`,
    }))
    const history = parseTrends(fixtureTrends([...both, ...custom, ...mixed]))
    const automatic = {
      ...filters,
      agent: 'support-agent',
      testSet: LATEST_TEST_SET,
    }
    assert.equal(settle(history, automatic).testSet, 'hard-questions')
    assert.equal(
      settle(history, { ...automatic, origin: 'reference' }).testSet,
      'everyday-questions',
    )
    assert.equal(
      settle(history, { ...automatic, days: 7 }).testSet,
      ALL_TEST_SETS,
    )
    assert.equal(
      settle(history, { ...automatic, testSet: ALL_TEST_SETS }).testSet,
      ALL_TEST_SETS,
    )
  })
})

describe('rows', () => {
  it('gives one row per run up to the limit, in order, with gaps kept', () => {
    const data = parseTrends(
      fixtureTrends(fixturePoints({ runs: 5, unmeasured: [2] })),
    )
    const { rows, grouped } = toRows(data.points, UTC)
    assert.equal(grouped, false)
    assert.equal(rows.length, 5)
    const series = toSeries(rows)
    assert.equal(series.passRate[2], null)
    assert.equal(series.costPer100[2], null)
    assert.ok(series.passRate[1] !== null && series.passRate[3] !== null)
    assert.deepEqual(
      series.times,
      [...series.times].sort((a, b) => a - b),
    )
  })

  it('does not group at the limit and groups by day above it', () => {
    const at = (runs: number) =>
      parseTrends(fixtureTrends(fixturePoints({ runs, spanDays: 10 }))).points
    assert.equal(toRows(at(GROUP_ABOVE), UTC).grouped, false)
    const over = toRows(at(GROUP_ABOVE + 1), UTC)
    assert.equal(over.grouped, true)
    assert.ok(over.rows.length <= 11)
    assert.equal(
      over.rows.reduce((sum, row) => sum + row.runs, 0),
      GROUP_ABOVE + 1,
    )
  })

  it('weights a day by cases and averages only what was measured', () => {
    const base = fixturePoints({ runs: 1 })[0]
    const stamp = '2025-06-20T'
    const day = [
      {
        ...base,
        runId: 'a',
        finishedAt: `${stamp}08:00:00Z`,
        cases: 10,
        plannedCases: 10,
        passRate: 0.5,
        typicalReplyMs: 1000,
        costPer100: null,
      },
      {
        ...base,
        runId: 'b',
        finishedAt: `${stamp}09:00:00Z`,
        cases: 30,
        plannedCases: 30,
        passRate: 0.9,
        typicalReplyMs: null,
        costPer100: 2,
      },
    ]
    const filler = fixturePoints({ runs: GROUP_ABOVE, spanDays: 20 }).map(
      (point, index) => ({ ...point, runId: `f${index}` }),
    )
    const data = parseTrends(fixtureTrends([...filler, ...day]))
    const { rows } = toRows(data.points, UTC)
    const row = rows.find((candidate) => candidate.key === '2025-06-20')
    assert.ok(row)
    assert.ok(row.runs >= 2)
    assert.equal(row.runId.length > 0, true)
    const onlyDay = toRows(
      parseTrends(
        fixtureTrends([
          ...fixturePoints({ runs: GROUP_ABOVE - 1, spanDays: 20 }).map(
            (p, i) => ({
              ...p,
              runId: `g${i}`,
              finishedAt: new Date(
                Date.parse(p.finishedAt) - 40 * DAY,
              ).toISOString(),
            }),
          ),
          ...day,
          {
            ...day[0],
            runId: 'c',
            finishedAt: `${stamp}10:00:00Z`,
            cases: 1,
            completion: 'partial',
            hasReport: false,
            passRate: 1,
            typicalReplyMs: null,
            costPer100: null,
          },
        ]),
      ).points,
      UTC,
    ).rows.find((candidate) => candidate.key === '2025-06-20')
    assert.ok(onlyDay)
    assert.equal(onlyDay.runs, 3)
    assert.ok(Math.abs((onlyDay.passRate as number) - 0.8) < 1e-9)
    assert.equal(onlyDay.typicalReplyMs, 1000)
    assert.equal(onlyDay.costPer100, 2)
    assert.equal(onlyDay.cases, 41)
    assert.match(onlyDay.detail, /1 partial run/)
    assert.equal(onlyDay.hasReport, false)
  })

  it('leaves a day empty when none of its runs measured a value', () => {
    const base = fixturePoints({ runs: 1 })[0]
    const quiet = Array.from({ length: GROUP_ABOVE + 1 }, (_, index) => ({
      ...base,
      runId: `q${index}`,
      finishedAt: new Date(
        Date.parse(FIXTURE_NOW) - 3 * DAY + index * 60_000,
      ).toISOString(),
      passRate: null,
      costPer100: null,
    }))
    const { rows } = toRows(parseTrends(fixtureTrends(quiet)).points, UTC)
    assert.equal(rows.length, 1)
    assert.equal(rows[0].passRate, null)
    assert.equal(rows[0].costPer100, null)
  })

  const cliPoints = (runs: number) =>
    fixturePoints({ origin: 'cli', runs, spanDays: 10 }).map((point) => ({
      ...point,
      plannedCases: null,
      completion: 'unknown' as const,
      typicalReplyMs: 99_000,
      slowReplyMs: 99_000,
      costPer100: 999,
    }))

  it('never charts a command-line run whose completion is not recorded', () => {
    const points = parseTrends(
      fixtureTrends([
        ...fixturePoints({ runs: 3, spanDays: 10 }),
        ...cliPoints(2),
      ]),
    ).points
    const { rows, grouped } = toRows(points, UTC)
    assert.equal(grouped, false)
    assert.equal(rows.length, 3)
    assert.ok(rows.every((row) => row.origin !== 'cli'))
    const series = toSeries(rows)
    assert.ok(!series.typicalReplyMs.includes(99_000))
    assert.ok(!series.costPer100.includes(999))
  })

  it('leaves command-line runs out of daily averages and the grouping threshold', () => {
    const many = parseTrends(
      fixtureTrends([
        ...fixturePoints({ runs: GROUP_ABOVE, spanDays: 10 }),
        ...cliPoints(5),
      ]),
    ).points
    // Only the runs that can be charted count toward grouping by day.
    assert.equal(toRows(many, UTC).grouped, false)
    const over = parseTrends(
      fixtureTrends([
        ...fixturePoints({ runs: GROUP_ABOVE + 1, spanDays: 10 }),
        ...cliPoints(5),
      ]),
    ).points
    const { rows, grouped } = toRows(over, UTC)
    assert.equal(grouped, true)
    assert.equal(
      rows.reduce((sum, row) => sum + row.runs, 0),
      GROUP_ABOVE + 1,
    )
    for (const row of rows) {
      assert.ok((row.typicalReplyMs ?? 0) < 99_000)
      assert.ok((row.costPer100 ?? 0) < 999)
      assert.doesNotMatch(row.detail, /unknown completion/)
    }
  })
})

describe('deltas', () => {
  it('writes pass rate change in points, higher being better', () => {
    assert.deepEqual(pointsDelta(0.95, 0.9), {
      text: '+5 pts',
      tone: 'good',
      direction: 'up',
    })
    assert.deepEqual(pointsDelta(0.88, 0.9), {
      text: '\u22122 pts',
      tone: 'bad',
      direction: 'down',
    })
    assert.equal(pointsDelta(0.9, 0.9).text, 'No change')
    assert.equal(pointsDelta(0.9, 0.9).tone, 'neutral')
  })

  it('writes reply and cost change in percent, lower being better', () => {
    assert.deepEqual(relativeDelta(900, 1000), {
      text: '\u221210%',
      tone: 'good',
      direction: 'down',
    })
    assert.equal(relativeDelta(1100, 1000)?.tone, 'bad')
    assert.equal(relativeDelta(5, 0), null)
  })

  it('compares the latest run with the average of the period before', () => {
    const base = fixturePoints({ runs: 1 })[0]
    const anchor = Date.parse(FIXTURE_NOW)
    const run = (
      id: string,
      daysAgo: number,
      passRate: number | null,
      testSet = base.testSet,
    ) => ({
      ...base,
      runId: id,
      testSet,
      finishedAt: new Date(anchor - daysAgo * DAY).toISOString(),
      passRate,
    })
    const data = parseTrends(
      fixtureTrends([
        run('old-1', 50, 0.8),
        run('old-2', 40, 0.9),
        run('old-3', 38, 0.85),
        run('different-set', 35, 0, 'other-questions'),
        run('new-1', 10, 0.5),
        run('new-2', 2, 0.95),
        run('new-3', 1, null),
      ]),
    )
    const kpis = computeKpis(data, filters, UTC)
    assert.equal(kpis.passRate.value, 0.95)
    assert.equal(kpis.passRate.delta?.text, '+10 pts')
    assert.equal(kpis.passRate.before, 3)
    assert.equal(kpis.runs.value, 3)
    assert.equal(kpis.runs.delta?.text, '\u22121')
    assert.equal(kpis.runs.delta?.tone, 'neutral')
  })

  it('shows no change when there is nothing earlier to compare with', () => {
    const data = parseTrends(
      fixtureTrends(fixturePoints({ runs: 4, spanDays: 6 })),
    )
    const kpis = computeKpis(data, { ...filters, days: 7 }, UTC)
    assert.equal(kpis.passRate.delta, null)
    assert.match(kpis.passRate.caption, /No comparable result/)
    assert.equal(kpis.runs.delta, null)
  })

  it('excludes partial and unverified runs from both sides of measure comparisons', () => {
    const [base] = fixturePoints({ origin: 'lab', runs: 1 })
    const run = (daysAgo: number, patch: Partial<typeof base> = {}) => ({
      ...base,
      runId: `run-${daysAgo}`,
      finishedAt: new Date(
        Date.parse(FIXTURE_NOW) - daysAgo * DAY,
      ).toISOString(),
      ...patch,
    })
    const data = parseTrends(
      fixtureTrends([
        run(45, { passRate: 0.7, typicalReplyMs: 2000, costPer100: 2 }),
        run(44, { passRate: 0.7, typicalReplyMs: 2000, costPer100: 2 }),
        run(43, { passRate: 0.7, typicalReplyMs: 2000, costPer100: 2 }),
        run(40, { completion: 'partial', cases: 1, passRate: 1 }),
        run(4, { passRate: 0.8, typicalReplyMs: 1000, costPer100: 1 }),
        run(2, { completion: 'partial', cases: 1, passRate: 1 }),
        run(1, { completion: 'unknown', plannedCases: null, passRate: 1 }),
      ]),
    )
    const kpis = computeKpis(data, filters, UTC)
    assert.equal(kpis.passRate.value, 0.8)
    assert.equal(kpis.passRate.delta?.text, '+10 pts')
    assert.equal(kpis.passRate.before, 3)
    assert.equal(kpis.typicalReplyMs.delta?.text, '\u221250%')
    assert.equal(kpis.costPer100.delta?.text, '\u221250%')
    assert.equal(kpis.runs.value, 3)
    const { rows } = toRows(selectPoints(data, filters), UTC)
    assert.deepEqual(toSeries(rows).passRate, [0.8, null, null])
    assert.match(rows[1].detail, /Partial run: 1 of 40 cases attempted/)
  })

  it('never plots or compares an inconclusive run, and never compares across scoring rules', () => {
    const [base] = fixturePoints({ origin: 'lab', runs: 1 })
    const run = (daysAgo: number, patch: Partial<typeof base> = {}) => ({
      ...base,
      runId: `run-${daysAgo}`,
      finishedAt: new Date(
        Date.parse(FIXTURE_NOW) - daysAgo * DAY,
      ).toISOString(),
      errored: 0,
      scoring: 'current' as const,
      ...patch,
    })
    // Every other question timed out, so the answers left all passed.
    const flaky = { passRate: 1, errored: 5, inconclusive: true }
    const data = parseTrends(
      fixtureTrends([
        run(45, { passRate: 0.7 }),
        run(4, { passRate: 0.8 }),
        run(1, flaky),
      ]),
    )
    const kpis = computeKpis(data, filters, UTC)
    assert.equal(kpis.passRate.value, null)
    assert.equal(kpis.passRate.inconclusive, true)
    assert.equal(kpis.passRate.delta, null)
    assert.match(kpis.passRate.caption, /inconclusive/)
    assert.deepEqual(kpis.passRate.spark.values, [0.8, null])
    const { rows } = toRows(selectPoints(data, filters), UTC)
    assert.deepEqual(toSeries(rows).passRate, [0.8, null])
    assert.match(rows[1].detail, /5 not answered \(errors\) · inconclusive/)

    const crossed = parseTrends(
      fixtureTrends([
        run(45, { passRate: 0.7, errored: null, scoring: 'legacy' }),
        run(4, { passRate: 0.8 }),
      ]),
    )
    const across = computeKpis(crossed, filters, UTC)
    assert.equal(across.passRate.delta, null)
    assert.match(across.passRate.caption, /scored differently/)
    const legacyRow = toRows(selectPoints(crossed, filters, 'previous'), UTC)
      .rows[0]
    assert.match(legacyRow.detail, /scored before errors were counted apart/)

    // A Quick Check leaves blocked and unanswered questions out of its rate, so it is never the baseline of a
    // standard (Benchmark) run of the same suite, and a run that doesn't say its mode isn't either.
    const modes = parseTrends(
      fixtureTrends([
        run(45, { passRate: 1, scoringMode: 'quick_check' }),
        run(30, { passRate: 1, scoringMode: 'quick_check' }),
        run(20, { passRate: 1 }),
        run(4, { passRate: 0.6, scoringMode: 'standard' }),
      ]),
    )
    assert.deepEqual(
      modes.points.map((point) => point.scoringMode),
      ['quick_check', 'quick_check', null, 'standard'],
    )
    const mixed = computeKpis(modes, filters, UTC)
    assert.equal(mixed.passRate.delta, null)
    assert.match(mixed.passRate.caption, /scored differently/)
  })

  describe('small-sample guards', () => {
    const [base] = fixturePoints({ origin: 'lab', runs: 1 })
    const run = (daysAgo: number, patch: Partial<typeof base> = {}) => ({
      ...base,
      runId: `run-${daysAgo}`,
      finishedAt: new Date(
        Date.parse(FIXTURE_NOW) - daysAgo * DAY,
      ).toISOString(),
      errored: 0,
      scoring: 'current' as const,
      model: 'gpt-5.4',
      instructionsVersion: 'sha256:aaaaaaaaaaaa',
      datasetFingerprint: 'f'.repeat(16),
      ...patch,
    })
    const counted = (passed: number, scored: number) => ({
      passRate: passed / scored,
      scored,
      passed,
    })

    it('hides a change backed by fewer than three comparable earlier runs', () => {
      const data = parseTrends(
        fixtureTrends([run(45, counted(1, 5)), run(2, counted(5, 5))]),
      )
      const kpis = computeKpis(data, filters, UTC)
      assert.equal(kpis.passRate.value, 1)
      assert.equal(kpis.passRate.delta, null)
      assert.match(
        kpis.passRate.caption,
        /Only 1 comparable earlier run .* a change is shown from 3/,
      )
    })

    it('keeps the tone neutral while the 95% intervals overlap', () => {
      const small = computeKpis(
        parseTrends(
          fixtureTrends([
            run(45, counted(3, 5)),
            run(44, counted(3, 5)),
            run(43, counted(3, 5)),
            run(2, counted(5, 5)),
          ]),
        ),
        filters,
        UTC,
      ).passRate
      assert.equal(small.delta?.text, '+40 pts')
      assert.equal(small.delta?.tone, 'neutral')
      assert.match(small.caption, /within the uncertainty/)
      assert.match(small.caption, /5 of 5 answers passed; 95% interval/)
      assert.equal(small.small, true)
      assert.match(small.caption, /Small sample/)

      const large = computeKpis(
        parseTrends(
          fixtureTrends([
            run(45, counted(50, 100)),
            run(44, counted(50, 100)),
            run(43, counted(50, 100)),
            run(2, counted(95, 100)),
          ]),
        ),
        filters,
        UTC,
      ).passRate
      assert.equal(large.delta?.tone, 'good')
      assert.equal(large.small, false)
      assert.doesNotMatch(large.caption, /within the uncertainty|Small sample/)
    })

    it('stays neutral when the runs do not say how many answers were scored', () => {
      const kpi = computeKpis(
        parseTrends(
          fixtureTrends([
            run(45, { passRate: 0.5 }),
            run(44, { passRate: 0.5 }),
            run(43, { passRate: 0.5 }),
            run(2, { passRate: 0.95 }),
          ]),
        ),
        filters,
        UTC,
      ).passRate
      assert.equal(kpi.delta?.tone, 'neutral')
      assert.equal(kpi.interval, null)
    })

    it('keeps a pinned router apart from the default router on the same model', () => {
      const routed = { model: 'model-router' }
      const data = parseTrends(
        fixtureTrends([
          run(45, { ...counted(50, 100), ...routed }),
          run(44, { ...counted(50, 100), ...routed }),
          run(43, { ...counted(50, 100), ...routed }),
          run(2, {
            ...counted(95, 100),
            ...routed,
            variant: 'router pin:gpt-4.1',
          } as Partial<typeof base>),
        ]),
      )
      const kpis = computeKpis(data, filters, UTC)
      assert.equal(kpis.passRate.delta, null)
      assert.deepEqual(
        setupsOf(data, filters.agent)
          .map((setup) => setup.label)
          .sort(),
        [
          'model-router (router pin:gpt-4.1), instructions aaaaaaa',
          'model-router, instructions aaaaaaa',
        ],
      )
    })

    it('splits runs by model and instructions and never compares across them', () => {
      const data = parseTrends(
        fixtureTrends([
          run(45, counted(50, 100)),
          run(44, counted(50, 100)),
          run(43, counted(50, 100)),
          run(2, { ...counted(95, 100), model: 'gpt-5.4-mini' }),
        ]),
      )
      const kpis = computeKpis(data, filters, UTC)
      assert.equal(kpis.passRate.delta, null)
      assert.equal(kpis.typicalReplyMs.delta, null)
      assert.match(kpis.passRate.caption, /different model, instructions/)
      const setups = setupsOf(data, filters.agent)
      assert.deepEqual(setups.map((setup) => setup.label).sort(), [
        'gpt-5.4, instructions aaaaaaa',
        'gpt-5.4-mini, instructions aaaaaaa',
      ])
      const full = setups.find((setup) => setup.label.startsWith('gpt-5.4,'))!
      const one = { ...filters, setup: full.key }
      assert.deepEqual(
        selectPoints(data, one, 'previous').map((point) => point.model),
        ['gpt-5.4', 'gpt-5.4', 'gpt-5.4'],
      )
      assert.deepEqual(selectPoints(data, one), [])
      assert.equal(settle(data, { ...filters, setup: 'gone' }).setup, '')
    })

    it('drops counts that cannot be right', () => {
      const [point] = parseTrends(
        fixtureTrends([run(2, { scored: 3, passed: 4 })]),
      ).points
      assert.equal(point.scored, null)
      assert.equal(point.passed, null)
    })
  })

  it('reports a measure that no run in range has as not measured', () => {
    const data = parseTrends(
      fixtureTrends(fixturePoints({ runs: 3, unmeasured: [0, 1, 2] })),
    )
    const kpis = computeKpis(data, filters, UTC)
    assert.equal(kpis.passRate.value, null)
    assert.equal(kpis.costPer100.value, null)
    assert.equal(kpis.runs.value, 3)
  })
})
