import { expect, test, type Page } from '@playwright/test'
import { screenshot } from './fixtures'
import { labConfig, modeFor } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import {
  benchmarkPage,
  openExperiments,
  waitForLab,
  workspaceNav,
} from './helpers/navigation'
import {
  fixturePoints,
  fixtureTrends,
  type FixtureResponse,
} from './helpers/trends-api'

test.use({ timezoneId: 'UTC' })

type Reply =
  | { body: FixtureResponse }
  | { status: number }
  | { abort: true }
  | { fail: number; then: FixtureResponse }

async function openTrends(
  page: Page,
  reply: Reply,
  reports: [id: string, createdAt: string][] = [],
) {
  const state = { trends: [] as string[], paths: [] as string[], failed: 0 }
  const config = labConfig({ mode: modeFor(false), history_enabled: false })
  await mockApi(page, async ({ route, path, request, respond }) => {
    if (path === '/api/config') return respond(config)
    if (path === '/api/evaluate/trends') {
      state.trends.push(request.url())
      expect(request.method()).toBe('GET')
      expect(request.headers()['x-workbench-request']).toBe('1')
      if ('abort' in reply) return route.abort()
      if ('body' in reply) return respond(reply.body)
      if ('status' in reply) return respond({ error: 'trends' }, reply.status)
      if ('fail' in reply) {
        if (state.failed < reply.fail) {
          state.failed++
          return respond({ error: 'busy' }, 503)
        }
        return respond(reply.then)
      }
      return respond({ error: 'unreachable' }, 404)
    }
    state.paths.push(path)
    if (path === '/api/experiments')
      return respond({
        reports: reports.map(([id, created_at]) => ({
          id,
          title: id,
          created_at,
          mode: 'recorded',
          case_count: 10,
          config_count: 1,
          baseline_label: 'Baseline',
          agents: ['support-agent'],
          verdicts: { ok: 1, regression: 0, inconclusive: 0 },
        })),
      })
    return respond({ error: 'unexpected_test_request' }, 404)
  })
  await page.goto('/#trends')
  await waitForLab(page)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Trends', exact: true }),
  ).toBeVisible()
  return state
}

const tile = (page: Page, name: string) =>
  page
    .locator('.ev-tile')
    .filter({ has: page.getByText(name, { exact: true }) })
const chart = (page: Page, name: string) =>
  page.locator('figure.ev-ts').filter({ has: page.getByLabel(name) })
const points = (page: Page, name: string) =>
  chart(page, name).locator('.ev-ts-point')
const filters = (page: Page) =>
  page.getByRole('search', { name: 'Trend filters' })
const summary = (page: Page) => page.getByTestId('trends-summary')

const twoAgents = () =>
  fixtureTrends([
    ...fixturePoints({ agent: 'support-agent', runs: 12 }),
    ...fixturePoints({
      agent: 'sales-agent',
      runs: 5,
      testSet: 'pricing',
      origin: 'lab',
    }),
  ])

test.describe('Trends', () => {
  test('is listed under Benchmarks and shows the charts', async ({
    page,
  }, testInfo) => {
    await openTrends(page, { body: fixtureTrends() })
    await expect(benchmarkPage(page, 'Trends')).toHaveAttribute(
      'aria-current',
      'page',
    )
    await expect(tile(page, 'Pass rate')).toBeVisible()
    await expect(tile(page, 'Typical reply')).toBeVisible()
    await expect(tile(page, 'Estimated cost')).toBeVisible()
    await expect(tile(page, 'Runs')).toContainText('12')
    await expect(points(page, 'Pass rate')).toHaveCount(12)
    await expect(chart(page, 'Reply time').locator('.ev-lc-line')).toHaveCount(
      2,
    )
    await expect(
      points(page, 'Estimated cost per 100 conversations'),
    ).toHaveCount(12)
    await expect(chart(page, 'Pass rate')).toContainText('Readiness limit')
    await expect(summary(page)).toContainText('12 runs')
    await expect(page.locator('.ev-page [style]')).toHaveCount(0)
    await expect(page.getByText('Data as of')).toHaveCount(0)
    await screenshot(page, testInfo, 'trends-normal.png')
  })

  test('fits a 1000px window without scrolling sideways', async ({ page }) => {
    await page.setViewportSize({ width: 1000, height: 900 })
    await openTrends(page, { body: fixtureTrends() })
    await expect(tile(page, 'Runs')).toBeVisible()
    await expect(chart(page, 'Pass rate')).toContainText('Readiness limit')
    const widths = await page.evaluate(() => {
      const root = document.scrollingElement
      const view = document.querySelector('.secondary-view')
      return {
        root: root ? root.scrollWidth - root.clientWidth : -1,
        view: view ? view.scrollWidth - view.clientWidth : -1,
      }
    })
    expect(widths).toEqual({ root: 0, view: 0 })
  })

  test('wide desktop charts use more space without shifting the left edge', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await openTrends(page, { body: fixtureTrends() })
    const charts = page.locator('.tr-page .ev-charts')
    await expect(chart(page, 'Pass rate')).toBeVisible()
    const bounds = () =>
      charts.evaluate((node) => {
        const { left, right, width } = node.getBoundingClientRect()
        return { left, right, width }
      })
    const standard = await bounds()

    await page.setViewportSize({ width: 1920, height: 1080 })
    const wide = await bounds()
    expect(wide.left).toBeCloseTo(standard.left, 0)
    expect(wide.width).toBeGreaterThan(1400)
    expect(wide.right).toBeLessThan(1920)
  })

  test('desktop charts keep readable axes and keyboard tooltips inside each plot', async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1432, height: 776 })
    await openTrends(page, { body: fixtureTrends() })
    const quality = chart(page, 'Pass rate')
    await expect
      .poll(() =>
        quality
          .locator('.ev-lc-svg')
          .evaluate((node) =>
            Math.abs(
              node.clientWidth - (node as SVGSVGElement).viewBox.baseVal.width,
            ),
          ),
      )
      .toBeLessThan(2)
    const first = points(page, 'Pass rate').first()
    await first.focus()
    await page.keyboard.press('ArrowRight')
    await expect(points(page, 'Pass rate').nth(1)).toBeFocused()
    const tip = quality.locator('.ev-lc-tip')
    await expect(tip).toBeVisible()
    const plotBox = await quality.boundingBox()
    const tipBox = await tip.boundingBox()
    expect(plotBox && tipBox && tipBox.x >= plotBox.x - 1).toBe(true)
    expect(
      plotBox &&
        tipBox &&
        tipBox.x + tipBox.width <= plotBox.x + plotBox.width + 1,
    ).toBe(true)
  })

  test('can be reached from Results', async ({ page }) => {
    await openTrends(page, { body: fixtureTrends() })
    await openExperiments(page)
    await expect(page).toHaveURL(/#benchmarks\/results$/)
    await benchmarkPage(page, 'Trends').click()
    await expect(page).toHaveURL(/#benchmarks\/history$/)
    await expect(workspaceNav(page)).toBeVisible()
    await expect(tile(page, 'Runs')).toBeVisible()
  })

  test('marks an axis that does not start at zero and leaves it unfilled', async ({
    page,
  }) => {
    await openTrends(page, { body: fixtureTrends() })
    const quality = chart(page, 'Pass rate')
    await expect(quality).toContainText(/axis starts at [\d.]+%, not zero/)
    await expect(quality.locator('.ev-lc-break')).toHaveCount(1)
    await expect(quality.locator('.ev-lc-area')).toHaveCount(0)
  })

  test('says so plainly when no run has been recorded', async ({ page }) => {
    await openTrends(page, { body: fixtureTrends([]) })
    await expect(
      page.getByRole('heading', { name: 'No runs yet' }),
    ).toBeVisible()
    await expect(filters(page)).toHaveCount(0)
  })

  test('explains unconfigured monitoring and links to Evaluate when empty', async ({
    page,
  }) => {
    await openTrends(page, {
      body: { ...fixtureTrends([]), telemetryStatus: 'not_configured' },
    })
    await expect(page.locator('.ev-empty')).toContainText(
      'Private monitoring isn’t set up',
    )
    await page
      .locator('.ev-empty')
      .getByRole('button', { name: 'Evaluate an agent' })
      .click()
    await expect(page).toHaveURL(/#benchmarks\/run$/)
  })

  test('shows a labelled single value, not a line, with fewer than 3 points', async ({
    page,
  }) => {
    await openTrends(page, {
      body: fixtureTrends(fixturePoints({ runs: 2, spanDays: 5 })),
    })
    await expect(tile(page, 'Runs')).toContainText('2')
    await expect(chart(page, 'Pass rate').locator('.ev-lc-line')).toHaveCount(0)
    await expect(page.locator('.ev-lowdata-value').first()).toBeVisible()
    await expect(
      page.getByText('Run again to see a trend').first(),
    ).toBeVisible()
    await expect(page.locator('.ev-strip-svg')).toHaveCount(0)
  })

  test('leaves gaps for runs that measured nothing', async ({ page }) => {
    await openTrends(page, {
      body: fixtureTrends(fixturePoints({ runs: 9, unmeasured: [4] })),
    })
    const quality = chart(page, 'Pass rate')
    await expect(points(page, 'Pass rate')).toHaveCount(8)
    await expect(quality.locator('.ev-ts-dot')).toHaveCount(8)
    const table = quality.locator('table')
    await expect(table).toContainText('Not measured')
    await expect(table).not.toContainText('0%')
  })

  for (const [name, reply] of [
    ['404', { status: 404 }],
    ['a network error', { abort: true }],
  ] as const) {
    test(`shows a calm empty state on ${name}`, async ({ page }) => {
      const errors: string[] = []
      page.on('pageerror', (error) => errors.push(error.message))
      await openTrends(page, reply)
      await expect(
        page.getByRole('heading', { name: 'Trends are not available yet' }),
      ).toBeVisible()
      await expect(page.getByRole('alert')).toHaveCount(0)
      await expect(
        page.getByRole('button', { name: 'Check again' }),
      ).toBeVisible()
      expect(errors).toEqual([])
    })
  }

  test('offers a retry when loading fails', async ({ page }) => {
    const state = await openTrends(page, {
      fail: 1,
      then: fixtureTrends(),
    })
    await expect(page.getByRole('alert')).toContainText(
      'Trends could not be loaded',
    )
    await page.getByRole('button', { name: 'Try again' }).click()
    await expect(tile(page, 'Runs')).toContainText('12')
    expect(state.trends).toHaveLength(2)
  })

  test('notes how recent telemetry data is, only for telemetry', async ({
    page,
  }) => {
    await openTrends(page, {
      body: fixtureTrends(fixturePoints(), 'telemetry'),
    })
    await expect(
      page.getByText(/Data as of .*a few minutes behind/),
    ).toBeVisible()
  })

  test('filters by agent, range, test set and origin', async ({ page }) => {
    await openTrends(page, { body: twoAgents() })
    const bar = filters(page)
    const agent = bar.getByLabel('Agent')

    await agent.selectOption('support-agent')
    await expect(tile(page, 'Runs')).toContainText('12')

    await bar.getByRole('button', { name: '7 days' }).click()
    await expect(bar.getByRole('button', { name: '7 days' })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
    await expect(points(page, 'Pass rate')).toHaveCount(3)
    await bar.getByRole('button', { name: '90 days' }).click()
    await expect(points(page, 'Pass rate')).toHaveCount(12)

    await bar.getByRole('button', { name: 'Lab', exact: true }).click()
    await expect(
      page.getByRole('heading', { name: 'No runs match these filters' }),
    ).toBeVisible()
    await bar.getByRole('button', { name: 'All', exact: true }).click()
    await expect(points(page, 'Pass rate')).toHaveCount(12)

    await agent.selectOption('sales-agent')
    await expect(points(page, 'Pass rate')).toHaveCount(5)
    await expect(
      bar.getByLabel('Test set').locator('option:checked'),
    ).toHaveText('Automatic: pricing')
    await bar.getByLabel('Test set').selectOption('pricing')
    await expect(points(page, 'Pass rate')).toHaveCount(5)
    await bar.getByRole('button', { name: 'Reference' }).click()
    await expect(
      page.getByRole('heading', { name: 'No runs match these filters' }),
    ).toBeVisible()
  })

  test('warns about mixed charts and lets each custom run be selected', async ({
    page,
  }) => {
    const runs = fixturePoints({ origin: 'lab', runs: 3 }).map(
      (point, index) =>
        index === 0
          ? point
          : { ...point, testSet: point.runId.replace('lab-run-', 'custom-') },
    )
    await openTrends(page, { body: fixtureTrends(runs) })
    const warning = page.getByText('These charts mix different test sets.')
    const select = filters(page).getByLabel('Test set')
    await expect(select.locator('option:checked')).toHaveText(
      'Automatic: all test sets',
    )
    await expect(tile(page, 'Runs')).toContainText('3')
    await expect(warning).toBeVisible()
    await expect(
      select.getByRole('option', { name: /^Custom run / }),
    ).toHaveCount(2)
    await select.selectOption(runs[1].testSet)
    await expect(tile(page, 'Runs')).toContainText('1')
    await expect(warning).toHaveCount(0)
  })

  test('automatic test sets follow range and origin without hiding one-offs for good', async ({
    page,
  }) => {
    const reference = fixturePoints({ runs: 4, testSet: 'reference-set' })
    const lab = fixturePoints({ runs: 4, testSet: 'lab-set', origin: 'lab' })
    const [custom] = fixturePoints({
      origin: 'cli',
      testSet: 'custom-once',
      runs: 1,
    })
    await openTrends(page, {
      body: fixtureTrends([
        ...reference,
        ...lab,
        {
          ...custom,
          finishedAt: '2025-06-30T00:00:00.000Z',
        },
      ]),
    })
    const bar = filters(page)
    const select = bar.getByLabel('Test set')
    const selected = select.locator('option:checked')
    await expect(tile(page, 'Runs')).toContainText('4')
    await expect(
      page.getByText('5 other runs hidden.', { exact: false }),
    ).toBeVisible()
    await bar.getByRole('button', { name: '7 days' }).click()
    await expect(selected).toHaveText('Automatic: all test sets')
    await bar.getByRole('button', { name: '30 days' }).click()
    await bar.getByRole('button', { name: 'Lab', exact: true }).click()
    await expect(selected).toHaveText('Automatic: lab-set')
    await bar.getByRole('button', { name: 'Reference' }).click()
    await expect(selected).toHaveText('Automatic: reference-set')
    await bar.getByRole('button', { name: 'All', exact: true }).click()
    await page.getByRole('button', { name: 'Show all test sets' }).click()
    await expect(select).toBeFocused()
    await expect(tile(page, 'Runs')).toContainText('9')
    await bar.getByRole('button', { name: 'Lab', exact: true }).click()
    await expect(selected).toHaveText('All test sets')
  })

  test('groups by day above 60 points and says so', async ({ page }) => {
    await openTrends(page, {
      body: fixtureTrends(fixturePoints({ runs: 80, spanDays: 20 })),
    })
    await expect(page.getByText('One point per day').first()).toBeVisible()
    const count = await points(page, 'Pass rate').count()
    expect(count).toBeLessThanOrEqual(21)
    expect(count).toBeGreaterThan(10)
  })

  test('opens the report of a reference run, without the setup part', async ({
    page,
  }) => {
    const state = await openTrends(page, { body: fixtureTrends() }, [
      ['support-agent-report-012', '2025-06-01T12:00:00Z'],
      ['newer-report', '2025-06-29T12:00:00Z'],
    ])
    await points(page, 'Pass rate').last().click()
    await expect(page).toHaveURL(/#benchmarks\/results$/)
    await expect
      .poll(() => state.paths)
      .toContain('/api/experiments/support-agent-report-012')
    expect(state.paths.some((path) => path.includes(':'))).toBe(false)
  })

  test('opens a saved Lab report but not a telemetry-only report', async ({
    page,
  }) => {
    const runs = fixturePoints({ origin: 'lab', runs: 6 })
    runs[0].hasReport = false
    const state = await openTrends(page, {
      body: fixtureTrends(runs, 'telemetry'),
    })
    const quality = points(page, 'Pass rate')
    const telemetryPoint = quality.first()
    await expect(telemetryPoint).toHaveAttribute('role', 'img')
    await expect(telemetryPoint).not.toHaveAttribute(
      'aria-label',
      /Open the report/,
    )
    await telemetryPoint.click()
    await telemetryPoint.press('Enter')
    await expect(page).toHaveURL(/#benchmarks\/history$/)
    expect(state.paths).not.toContain(`/api/evaluate/runs/${runs[0].runId}`)
    await expect(quality.last()).toHaveAttribute(
      'aria-label',
      /Open the report/,
    )
    await quality.last().click()
    await expect(page).toHaveURL(
      /#benchmarks\/run\?run=lab-run-20250606120000-000005$/,
    )
    await expect
      .poll(() =>
        state.paths.some((path) =>
          path.includes('lab-run-20250606120000-000005'),
        ),
      )
      .toBe(true)
  })

  test('keeps command-line runs as their own origin and opens their report', async ({
    page,
  }) => {
    const cli = fixturePoints({ origin: 'cli', runs: 2 }).map((point) => ({
      ...point,
      cases: 3,
      plannedCases: null,
      completion: 'unknown' as const,
    }))
    const state = await openTrends(
      page,
      {
        body: {
          ...fixtureTrends([...fixturePoints({ runs: 4 }), ...cli]),
          telemetryStatus: 'not_configured',
        },
      },
      [['quick-check-support-agent-2', '2025-06-27T12:00:00Z']],
    )
    const bar = filters(page)
    await bar.getByRole('button', { name: 'Command line', exact: true }).click()
    await expect(
      bar.getByRole('button', { name: 'Command line', exact: true }),
    ).toHaveAttribute('aria-pressed', 'true')
    await expect(
      page.getByText('Showing locally available reports and saved Lab runs.'),
    ).toBeVisible()
    await expect(points(page, 'Pass rate')).toHaveCount(0)
    await expect(
      points(page, 'Estimated cost per 100 conversations'),
    ).toHaveCount(0)
    await expect(tile(page, 'Runs')).toContainText('2')
    await page.getByText('2 with unknown completion').click()
    const entries = page.getByText(
      'Command-line Quick Check, completion not recorded: 3 cases attempted',
    )
    await expect(entries).toHaveCount(2)
    await page
      .getByRole('listitem')
      .filter({ hasText: 'Command-line Quick Check, completion not recorded' })
      .first()
      .getByRole('button', { name: 'Open the report' })
      .click()
    await expect(page).toHaveURL(/#benchmarks\/results$/)
    await expect
      .poll(() =>
        state.paths.some((path) =>
          /^\/api\/experiments\/quick-check-support-agent-\d$/.test(path),
        ),
      )
      .toBe(true)
  })

  test('does not warn about mixed charts because of command-line runs it does not draw', async ({
    page,
  }) => {
    const lab = fixturePoints({ origin: 'lab', runs: 3 })
    const cli = fixturePoints({ origin: 'cli', runs: 2 }).map(
      (point, index) => ({
        ...point,
        testSet: `cli-custom-${index}`,
        model: `other-model-${index}`,
        plannedCases: null,
        completion: 'unknown' as const,
      }),
    )
    await openTrends(page, { body: fixtureTrends([...lab, ...cli]) })
    await filters(page)
      .getByLabel('Test set')
      .selectOption({ label: 'All test sets' })
    await expect(tile(page, 'Runs')).toContainText('5')
    await expect(points(page, 'Pass rate')).toHaveCount(3)
    await expect(page.getByText('2 with unknown completion')).toBeVisible()
    await expect(
      page.getByText('These charts mix different test sets.'),
    ).toHaveCount(0)
    await expect(
      page.getByText('These charts mix runs with different models'),
    ).toHaveCount(0)
  })

  test('labels a partial run without treating its pass rate as readiness', async ({
    page,
  }) => {
    const runs = fixturePoints({ origin: 'lab', runs: 5 })
    runs[3].passRate = 0.8
    Object.assign(runs[4], { cases: 1, completion: 'partial', passRate: 1 })
    await openTrends(page, { body: fixtureTrends(runs) })
    await expect(tile(page, 'Pass rate')).toContainText('80%')
    await expect(points(page, 'Pass rate')).toHaveCount(4)
    await page.getByText('1 partial run excluded from comparisons').click()
    await expect(
      page.getByText(/Partial run: 1 of 40 cases attempted/),
    ).toBeVisible()
  })

  test('points are reachable and operable from the keyboard', async ({
    page,
  }) => {
    const state = await openTrends(page, { body: fixtureTrends() })
    const all = points(page, 'Pass rate')
    await all.first().focus()
    await expect(all.first()).toBeFocused()
    await page.keyboard.press('ArrowRight')
    await expect(all.nth(1)).toBeFocused()
    await page.keyboard.press('End')
    await expect(all.last()).toBeFocused()
    await expect(all.last()).toHaveAttribute('aria-label', /Pass rate|%/)
    await page.keyboard.press('Enter')
    await expect(page).toHaveURL(/#benchmarks\/results$/)
    expect(state.trends.length).toBeGreaterThan(0)
  })

  test('shows run, date and value on hover', async ({ page }) => {
    await openTrends(page, { body: fixtureTrends() })
    await points(page, 'Pass rate').nth(4).hover()
    await expect(chart(page, 'Pass rate').locator('.ev-lc-tip')).toBeVisible()
  })

  test('works in the dark theme', async ({ page }, testInfo) => {
    await page.emulateMedia({ colorScheme: 'dark' })
    await openTrends(page, { body: twoAgents() })
    await expect(tile(page, 'Pass rate')).toBeVisible()
    await screenshot(page, testInfo, 'trends-dark.png')
  })
})
