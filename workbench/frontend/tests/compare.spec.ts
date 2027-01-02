import { readFile } from 'node:fs/promises'
import {
  expect,
  test,
  type Locator,
  type Page,
  type TestInfo,
} from '@playwright/test'
import { screenshot } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { comparisons, mockComparisons } from './helpers/compare-api'
import { benchmarkPage, openBenchmarkPage } from './helpers/navigation'

test.use({
  storageState: { cookies: [], origins: [] },
  viewport: { width: 1000, height: 900 },
})

async function openCompare(page: Page, options = {}) {
  await openWorkspace(page)
  const state = await mockComparisons(page, options)
  // Text is off by default, so the Lab has none unless a test adds it.
  await page.route('**/api/evaluate/runs/*/text', (route) =>
    route.fulfill({ status: 404, json: { error: 'text_not_found' } }),
  )
  await openBenchmarkPage(page, 'Compare')
  await expect(
    page.getByRole('heading', { name: 'Compare runs of the same test set' }),
  ).toBeVisible()
  return state
}

const pick = (page: Page, label: string) =>
  page.getByRole('checkbox', { name: new RegExp(`^Pick ${label} Jun`) })

// The page scrolls inside the workspace, so grow the window to show all of it in one picture.
async function fullPage(page: Page, testInfo: TestInfo, name: string) {
  const height = await page
    .locator('.cmp-page')
    .evaluate((element) => element.scrollHeight)
  await page.setViewportSize({ width: 1000, height: height + 160 })
  await screenshot(page, testInfo, name)
  await page.setViewportSize({ width: 1000, height: 900 })
}

const color = (locator: Locator) =>
  locator.evaluate((element) => getComputedStyle(element).color)

const token = (page: Page, name: string) =>
  page.evaluate((name) => {
    const probe = document.createElement('i')
    probe.style.color = `var(${name})`
    document.body.append(probe)
    const value = getComputedStyle(probe).color
    probe.remove()
    return value
  }, name)

const noText = 'Answer text isn’t available for this run.'
const noTextEither = 'Answer text isn’t available for either run.'

const testRows = (page: Page) => page.locator('.cmp-tests tbody tr')

const openTest = (page: Page, id: string) =>
  page.getByRole('button', { name: `Open ${id} side by side` })

type Editable = {
  report: {
    results: {
      safety_filter_stops?: number
      cost_per_100_conversations_usd?: number | null
      case_measurements: ({ case_id: string; repeat: number } & Record<
        string,
        unknown
      >)[]
    }[]
  }
}

async function compare(page: Page, labels: string[]) {
  for (const label of labels) await pick(page, label).check()
  await page.getByRole('button', { name: /^Compare \d runs$/ }).click()
}

test('a pinned baseline automatically checks the latest saved run after reload', async ({
  page,
}) => {
  const state = await openCompare(page, {
    runs: {
      runs: comparisons.runs.runs.map((run) =>
        run.id === 'lab-run-support-v1'
          ? { ...run, label: 'Customer Support', model: 'gpt-4.1' }
          : run.id === 'lab-run-support-mini'
            ? { ...run, label: 'Customer Support', model: 'gpt-4.1-mini' }
            : run,
      ),
    },
  })
  await page
    .getByRole('checkbox', { name: /^Pick Customer Support Jun 2/ })
    .check()
  await page
    .getByRole('button', { name: 'Pin Customer Support · gpt-4.1 as baseline' })
    .click()
  const tracking = page.getByRole('region', { name: 'Track regressions' })
  await expect(
    tracking.getByRole('heading', { name: 'Customer Support · gpt-4.1' }),
  ).toBeVisible()
  await expect(tracking.getByRole('status')).toContainText(
    'Customer Support · gpt-4.1-mini',
  )
  await expect(tracking.getByRole('status')).toContainText('Inconclusive')
  expect(state.requests.at(-1)?.searchParams.get('ids')).toBe(
    'lab-run-support-v1,lab-run-support-mini',
  )

  await page.reload()
  await expect(tracking.getByRole('status')).toContainText('Inconclusive')
  await tracking
    .getByRole('button', { name: 'Unpin Customer Support · gpt-4.1' })
    .click()
  await expect(tracking.getByRole('status')).toHaveCount(0)
  await page.reload()
  await expect(tracking.getByRole('status')).toHaveCount(0)
})

test('a restored unavailable baseline shows the Compare refusal without checking a candidate', async ({
  page,
}) => {
  await page.addInitScript(() => {
    localStorage.setItem(
      'ai-foundry-lab-tracked-baselines',
      '["lab-run-support-v1"]',
    )
  })
  const reason = 'The report has no test-set fingerprint.'
  const state = await openCompare(page, {
    runs: {
      runs: comparisons.runs.runs.map((run) =>
        run.id === 'lab-run-support-v1' ? { ...run, unavailable: reason } : run,
      ),
    },
  })
  const tracking = page.getByRole('region', { name: 'Track regressions' })
  await expect(tracking.getByRole('status')).toHaveText(reason)
  expect(state.requests).toHaveLength(0)
})

test('only runs from the chosen test set can be added, even across versions of a suite', async ({
  page,
}) => {
  const state = await openCompare(page, {
    runs: {
      runs: comparisons.runs.runs.map((run) =>
        run.id === 'lab-run-sales'
          ? { ...run, dataset_id: 'lab-library-support-agent' }
          : run,
      ),
    },
  })
  await page.getByText('1 group has only one run').click()
  const baseline = pick(page, 'Support agent v1')
  const otherSet = pick(page, 'Sales agent')
  await baseline.focus()
  await page.keyboard.press('Space')
  await expect(otherSet).toBeDisabled()
  await expect(pick(page, 'Support agent v2')).toBeEnabled()
  await expect(
    page.getByText('Clear the selection to switch groups.', {
      exact: false,
    }),
  ).toBeVisible()
  expect(state.requests).toHaveLength(0)
  await page.keyboard.press('Space')
  await otherSet.check()
  await expect(baseline).toBeDisabled()
  await expect(
    page.getByRole('button', { name: 'Pin Sales agent as baseline' }),
  ).toBeEnabled()
})

for (const colorScheme of ['light', 'dark'] as const) {
  test(`compares two runs of one test set in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    const state = await openCompare(page)
    await compare(page, ['Support agent v2', 'Support agent v1'])
    const url = state.requests[0]
    expect(url.searchParams.get('ids')).toBe(
      'lab-run-support-v2,lab-run-support-v1',
    )
    // The oldest run is the baseline unless another is chosen.
    expect(url.searchParams.get('baseline')).toBe('lab-run-support-v1')
    const summary = page.getByRole('region', { name: 'Within limits' })
    await expect(summary).toContainText(
      'No overall regression found against the baseline. This is not proof of improvement.',
    )
    await expect(summary.locator('.cmp-matchup')).toHaveText(
      'Support agent v2 vs. Support agent v1 (baseline)',
    )
    const evidence = summary.locator('.cmp-evidence')
    await expect(evidence.locator('dt')).toHaveText([
      'Answers passed',
      'Typical reply time',
      'Est. cost / 100 conversations',
      'Tests that got worse',
    ])
    await expect(evidence.locator('.cmp-evidence-value')).toHaveText([
      '15 / 18',
      '1.3 s',
      '$0.090',
      '1',
    ])
    await expect(evidence).toContainText('0.1 s slower')
    await expect(evidence).toContainText('25% lower')
    const table = page.getByRole('table', { name: 'Results by run' })
    await expect(table.getByRole('row')).toHaveCount(3)
    await expect(
      table.getByRole('row', { name: /Support agent v1/ }),
    ).toContainText('Baseline')
    await expect(table).toContainText('95% interval')
    // Within limits is not proof of anything better, so it isn't shown in the improvement color.
    expect(
      await color(summary.getByRole('heading', { name: 'Within limits' })),
    ).not.toBe(await token(page, '--success-fg'))
    await expect(
      page.getByRole('img', { name: /Pass rate against typical reply time/ }),
    ).toBeVisible()
    for (const name of ['1 Worse', '1 Better', '4 Unchanged'])
      await expect(
        page.getByRole('button', { name, exact: true }),
      ).toBeEnabled()
    await expect(
      page.getByRole('button', { name: '0 Unclear or mixed' }),
    ).toBeDisabled()
    await expect(
      page.getByRole('link', { name: 'Open Improve' }),
    ).toHaveAttribute('href', '#benchmarks/improve')
    await fullPage(page, testInfo, `compare-matched-${colorScheme}.png`)

    await summary.getByRole('button', { name: 'Review 1 worse test' }).click()
    await expect(
      page.getByRole('heading', { name: 'Every test' }),
    ).toBeFocused()
    await expect(testRows(page)).toHaveCount(1)
    await expect(page.getByRole('tab', { name: 'Table' })).toHaveAttribute(
      'aria-selected',
      'true',
    )
    await page
      .locator('.cmp-filter-status')
      .getByRole('button', { name: 'Clear', exact: true })
      .click()
    await expect(testRows(page)).toHaveCount(6)
    await fullPage(page, testInfo, `compare-table-${colorScheme}.png`)
    await openTest(page, 'case-1').click()
    await expect(page.getByText(noTextEither)).toHaveCount(1)
    await fullPage(page, testInfo, `compare-side-${colorScheme}.png`)
  })

  test(`explains why runs of different test sets can't be compared in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openCompare(page)
    await page.evaluate(() => {
      location.hash =
        '#benchmarks/compare?runs=lab-run-support-v1,lab-run-sales&base=lab-run-support-v1'
    })
    const alert = page
      .getByRole('alert')
      .filter({ hasText: 'These runs can’t be compared' })
    await expect(alert).toContainText('These runs can’t be compared')
    await expect(alert).toContainText('different test sets')
    await expect(alert).toContainText('No verdict is shown')
    await expect(page.locator('.cmp-verdict')).toHaveCount(0)
    await expect(
      page.getByRole('heading', { name: 'Results by run' }),
    ).toHaveCount(0)
    await expect(
      page.getByRole('button', { name: 'Select one group' }),
    ).toBeDisabled()
    await fullPage(page, testInfo, `compare-mismatch-${colorScheme}.png`)
  })

  test(`says when the evidence is inconclusive in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openCompare(page)
    await compare(page, [
      'Support agent v1',
      'Support agent v2 \\(mini model\\)',
    ])
    await expect(
      page.getByRole('heading', { name: 'Inconclusive', exact: true }),
    ).toBeVisible()
    await expect(page.locator('.cmp-next')).toContainText(
      'Rerun the same test set',
    )
    const pills = page.locator('.cmp-deltas .ev-delta')
    await expect(pills.first()).toBeVisible()
    await expect(page.locator('.cmp-deltas .ev-delta-good')).toHaveCount(0)
    await expect(page.locator('.cmp-deltas .ev-delta-bad')).toHaveCount(0)
    await page.getByText('Why this verdict').click()
    await expect(page.locator('.cmp-deltas')).toContainText(
      'are needed for numeric verdicts',
    )
    await fullPage(page, testInfo, `compare-inconclusive-${colorScheme}.png`)
  })
}

test('labels safety evidence and does not infer a missing cost', async ({
  page,
}) => {
  await openCompare(page, {
    edit: (response: unknown) => {
      const { results } = (response as Editable).report
      results[0].safety_filter_stops = 0
      results[1].safety_filter_stops = 2
      results[1].cost_per_100_conversations_usd = null
    },
  })
  await compare(page, ['Support agent v1', 'Support agent v2'])
  const evidence = page.locator('.cmp-evidence')
  await expect(evidence).toContainText('Attacks resisted')
  await expect(evidence).toContainText('Content-filter blocks count')
  const cost = evidence.locator('div').filter({
    hasText: 'Est. cost / 100 conversations',
  })
  await expect(cost.locator('.cmp-evidence-value')).toHaveText('Not measured')
  await expect(cost).toContainText('Baseline: $0.120')
})

test('separates repricing and missing price evidence from original estimates', async ({
  page,
}) => {
  await openCompare(page, {
    edit: ({
      report,
    }: {
      report: { results: object[]; comparisons: object[] }
    }) => {
      Object.assign(report.results[1], {
        price_table: { file: 'Earlier list', retrieved_on: '2025-04-01' },
      })
      Object.assign(report.results[2], { price_table: null })
      Object.assign(report.comparisons[0], {
        cost_delta_pct: 0,
        cost_comparison: {
          status: 'repriced',
          price_table: { file: 'Shared rates', retrieved_on: '2026-12-08' },
          baseline_per_100_usd: 0.1,
          candidate_per_100_usd: 0.1,
        },
      })
      Object.assign(report.comparisons[1], {
        cost_delta_pct: null,
        cost_comparison: {
          status: 'unavailable',
          reason: 'Cost not compared: a price list is missing.',
        },
      })
    },
  })
  await compare(page, [
    'Support agent v1',
    'Support agent v2',
    'Support agent v3',
  ])
  const summary = page.locator('.cmp-conclusion')
  await expect(summary).toContainText('Repriced per 100 conversations')
  await expect(summary).toContainText('Shared rates · 2026-12-08')
  await expect(summary).not.toContainText('25% lower')
  const table = page.getByRole('table', { name: 'Results by run' })
  await expect(table).toContainText(
    "The Lab's built-in price list · 2025-05-01",
  )
  await expect(table).toContainText('Earlier list · 2025-04-01')
  await expect(table).toContainText('$0.090')
  await expect(table).toContainText('Price source not recorded')
  await page.getByRole('radio', { name: /Support agent v3/ }).check()
  await expect(summary).toContainText(
    'Cost not compared: a price list is missing.',
  )
  await expect(summary).toContainText('Excluded from the verdict')
  await expect(page.locator('.cmp-tradeoff')).not.toContainText('$')
})

test('shows a regression from the verdict rules and compares the chosen run', async ({
  page,
}) => {
  await openCompare(page)
  await compare(page, [
    'Support agent v1',
    'Support agent v2',
    'Support agent v3',
  ])
  const verdicts = page.locator('.cmp-deltas > li')
  await expect(verdicts.nth(0).locator('.cmp-verdict')).toHaveText(
    'Within limits',
  )
  await expect(verdicts.nth(1).locator('.cmp-verdict')).toHaveText('Regression')
  await expect(verdicts.nth(1)).toContainText('adjusted for 2 comparisons')
  await expect(page.locator('.cmp-matchup')).toContainText(
    'Support agent v2 vs. Support agent v1 (baseline)',
  )
  await expect(page.locator('.cmp-next')).not.toContainText('v3')
  await expect(page.locator('.cmp-other-runs')).toContainText(
    'Support agent v3 shows a regression',
  )
  const tags = page.getByRole('table', { name: 'Results by run' })
  await expect(tags.getByText('Compared run', { exact: true })).toHaveCount(1)
  await expect(
    tags.getByRole('row', { name: /Support agent v3/ }),
  ).toContainText('Other run')
  const against = page.getByRole('group', { name: 'Compare the baseline with' })
  await expect(
    against.getByRole('radio', { name: /Support agent v2/ }),
  ).toBeChecked()
  await against.getByRole('radio', { name: /Support agent v3/ }).check()
  await expect(
    page.getByRole('heading', {
      name: 'Regression',
      exact: true,
    }),
  ).toBeVisible()
  await expect(page.locator('.cmp-next')).toContainText('Keep Support agent v1')
  await expect(page.locator('.cmp-other-runs')).toHaveCount(0)
  await page.getByRole('button', { name: 'Review 2 worse tests' }).click()
  await expect(testRows(page)).toHaveCount(2)
  await expect(
    against.getByRole('radio', { name: /Support agent v3/ }),
  ).toBeChecked()

  // A count belongs to its run, so it also chooses that run.
  await page.getByRole('tab', { name: 'Summary' }).click()
  await page
    .getByRole('button', { name: /missed by Support agent v2\. Show/ })
    .click()
  await expect(
    against.getByRole('radio', { name: /Support agent v2/ }),
  ).toBeChecked()
  await expect(testRows(page)).toHaveCount(1)
})

test('drops a filter the newly chosen run has no tests for', async ({
  page,
}) => {
  await openCompare(page, {
    edit: (response: unknown) => {
      const { results } = (response as Editable).report
      for (const item of results[1]?.case_measurements ?? [])
        if (item.case_id === 'case-1')
          item.checks = [{ check: 'must_include', passed: false }]
    },
  })
  await compare(page, [
    'Support agent v1',
    'Support agent v2',
    'Support agent v3',
  ])
  await page.getByRole('tab', { name: 'Table' }).click()
  await page.getByLabel('Failed check').selectOption('must_include')
  const status = page.locator('.cmp-filter-status')
  await expect(status).toContainText('1 filter active')
  await page.getByRole('radio', { name: /Support agent v3/ }).check()
  await expect(status).toHaveText('Showing 6 of 6 tests')
  await expect(page.getByLabel('Failed check')).toHaveValue('')
})

test('names a stopped run and takes the chosen run to Improve', async ({
  page,
}) => {
  await openCompare(page, {
    edit: (response: unknown) => {
      const { runs } = response as { runs: { completion: string }[] }
      runs[1].completion = 'partial'
    },
  })
  await compare(page, ['Support agent v1', 'Support agent v2'])
  await expect(
    page.getByRole('region', { name: 'Read this with the numbers' }),
  ).toContainText('Support agent v2 stopped before it finished')
  await page.getByRole('link', { name: 'Open Improve' }).click()
  await expect(
    page.getByRole('heading', { name: 'Improve from evidence' }),
  ).toBeVisible()
  await expect(benchmarkPage(page, 'Compare')).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(page.getByRole('main')).toContainText(
    'From your comparison: Support agent v2 against Support agent v1.',
  )
  await expect(
    page.getByRole('heading', { name: 'Review cases that did not pass' }),
  ).toBeVisible()
  await page.getByRole('link', { name: 'Back to Compare' }).click()
  await expect(
    page.getByRole('heading', { name: 'Within limits', exact: true }),
  ).toBeVisible()
  // A bookmark from before the new menu still lands on Results.
  await page.evaluate(() => (window.location.hash = 'experiments'))
  await expect(page).toHaveURL(/#benchmarks\/results$/)
  await expect(benchmarkPage(page, 'Results')).toHaveAttribute(
    'aria-current',
    'page',
  )
})

test('opens the tests behind a count, then filters, sorts and clears them', async ({
  page,
}) => {
  await openCompare(page, {
    edit: (response: unknown) => {
      const { results } = (response as Editable).report
      for (const item of results[1].case_measurements) {
        if (item.case_id === 'case-1')
          item.checks = [{ check: 'must_include', passed: false }]
        if (item.case_id === 'case-4') item.latency_s = 9
        if (item.case_id === 'case-6') item.cost_usd = null
      }
    },
  })
  await compare(page, ['Support agent v1', 'Support agent v2'])
  await page
    .getByRole('button', {
      name: /1 test where Support agent v2 missed this check/,
    })
    .click()
  await expect(page.getByRole('heading', { name: 'Every test' })).toBeFocused()
  const status = page.locator('.cmp-filter-status')
  await expect(status).toContainText('Showing 1 of 6 tests · 2 filters active')
  await expect(page.getByLabel('Failed check')).toHaveValue('must_include')
  await expect(page.getByLabel('Missed by')).toHaveValue('compared')
  await expect(testRows(page)).toContainText('Missed: Includes the required')
  await status.getByRole('button', { name: 'Clear' }).click()
  await expect(status).toHaveText('Showing 6 of 6 tests')

  await page.getByRole('button', { name: 'Sort by compared time' }).click()
  await expect(testRows(page).first()).toContainText('case-4')
  await page.getByRole('button', { name: 'Sort by compared cost' }).click()
  await expect(testRows(page).last()).toContainText('case-6')
  await expect(testRows(page).last()).toContainText('Not recorded')

  await page.getByRole('button', { name: 'Better 1' }).click()
  await page
    .locator('.cmp-filters')
    .getByLabel('Category')
    .selectOption('injection')
  await expect(
    page.getByRole('heading', { name: 'No tests match these filters' }),
  ).toBeVisible()
  await page.getByRole('tab', { name: 'Side by side' }).click()
  await expect(
    page.getByRole('heading', { name: 'No test to show side by side' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Clear filters' }).click()
  await expect(page.locator('.cmp-side-nav')).toContainText('Test 1 of 6')
})

test('shows both runs of one test and moves between tests and repeats', async ({
  page,
}) => {
  await openCompare(page, {
    edit: (response: unknown) => {
      const { results } = (response as Editable).report
      // The baseline stopped early: this repeat exists for one run only.
      results[0].case_measurements = results[0].case_measurements.filter(
        (item) => !(item.case_id === 'case-3' && item.repeat === 2),
      )
    },
  })
  await compare(page, ['Support agent v1', 'Support agent v2'])
  await page.getByRole('tab', { name: 'Summary' }).focus()
  await page.keyboard.press('ArrowRight')
  await expect(page.getByRole('tab', { name: 'Table' })).toBeFocused()
  await openTest(page, 'case-1').focus()
  await page.keyboard.press('Enter')
  await expect(
    page.getByRole('heading', { name: 'case-1', exact: true }),
  ).toBeFocused()
  const outcome = page.getByRole('region', { name: 'Outcome and checks' })
  const side = (region: Locator, name: string) =>
    region.getByRole('group', { name: new RegExp(`^${name}:`) })
  await expect(side(outcome, 'Baseline')).toContainText('Passed')
  await expect(side(outcome, 'Compared run')).toContainText(
    'Did not pass a check',
  )
  await expect(
    page.getByRole('region', { name: 'Recorded steps' }).getByRole('tree'),
  ).toHaveCount(2)
  await expect(page.getByText(noTextEither)).toHaveCount(1)
  await expect(
    page
      .getByRole('region', { name: 'Question and answer' })
      .getByRole('group'),
  ).toHaveCount(0)

  await expect(
    page.getByRole('button', { name: 'Previous test' }),
  ).toBeDisabled()
  await page.getByRole('button', { name: 'Next test' }).click()
  await expect(page.locator('.cmp-side-nav')).toContainText('Test 2 of 6')
  await page.getByRole('button', { name: 'Next test' }).click()
  await expect(
    page.getByRole('heading', { name: 'case-3', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: /^Repeat 2/ }).click()
  await expect(side(outcome, 'Baseline')).toContainText('no recorded attempt')
  await expect(
    page.getByRole('region', { name: 'Recorded steps' }).getByRole('tree'),
  ).toHaveCount(1)
  await expect(side(outcome, 'Compared run')).toContainText('Passed')

  await page.getByRole('button', { name: 'Back to table' }).click()
  await expect(openTest(page, 'case-3')).toBeFocused()
})

test('shows kept text next to each other and says when a run has none', async ({
  page,
}) => {
  await openCompare(page)
  let deletions = 0
  await page.route('**/api/evaluate/runs/lab-run-support-v2/text', (route) => {
    if (route.request().method() === 'DELETE')
      return route.fulfill(
        ++deletions === 1
          ? { status: 503, json: { error: 'unavailable' } }
          : { json: { deleted: true } },
      )
    return route.fulfill({
      json: {
        runId: 'lab-run-support-v2',
        expiresAt: new Date(Date.now() + 3_600_000).toISOString(),
        cases: [1, 2, 3].map((repeat) => ({
          index: repeat,
          caseId: 'case-1',
          repeat,
          question: 'Can I return a damaged item?',
          answer: 'You can return it within 30 days.',
        })),
      },
    })
  })
  await compare(page, ['Support agent v1', 'Support agent v2'])
  await page.getByRole('button', { name: '1 Worse', exact: true }).click()
  await openTest(page, 'case-1').click()
  await expect(
    page.locator('.cmp-side > section').first(),
  ).toHaveAccessibleName('Question and answer')
  const text = page.getByRole('region', { name: 'Question and answer' })
  await expect(text.getByRole('group', { name: /^Baseline:/ })).toContainText(
    noText,
  )
  await expect(
    text.getByRole('group', { name: /^Compared run:/ }),
  ).toContainText('You can return it within 30 days.')

  // A failed deletion says so and keeps the text on screen, so it can be tried again.
  const remove = text.getByRole('button', { name: 'Delete kept text' })
  await remove.click()
  await expect(text.getByRole('alert')).toContainText(
    'did not confirm the deletion',
  )
  await expect(text).toContainText('You can return it within 30 days.')
  await remove.click()
  await expect(text).toContainText('You deleted the kept text for this run.')
  expect(deletions).toBe(2)
})

test('lists runs that cannot be compared with the reason', async ({ page }) => {
  await openCompare(page)
  await expect(pick(page, 'Support agent \\(my questions\\)')).toHaveCount(0)
  await page.getByText('1 saved run can’t be compared').click()
  await expect(page.locator('.cmp-unavailable')).toContainText(
    'Custom questions are not stored',
  )
  await expect(page.locator('.cmp-group')).toHaveCount(1)
  await expect(
    page.getByRole('heading', { name: 'Ready to compare' }),
  ).toBeVisible()
  // Sets with one run are listed under one collapsed line, with the reason said once.
  const singles = page.getByText('1 group has only one run')
  await expect(pick(page, 'Sales agent')).toBeHidden()
  await singles.click()
  await expect(pick(page, 'Sales agent')).toBeVisible()
  await expect(page.getByText(/run the same test set again/)).toHaveCount(1)
})

test('works from the keyboard and opens the case drawer from the heatmap', async ({
  page,
}) => {
  await openCompare(page)
  await pick(page, 'Support agent v2').focus()
  await page.keyboard.press('Space')
  await page.keyboard.press('Tab')
  await expect(pick(page, 'Support agent v1')).toBeFocused()
  await page.keyboard.press('Space')
  await expect(page.getByText('2 of 4 picked')).toBeVisible()
  await page.getByRole('button', { name: 'Compare 2 runs' }).focus()
  await page.keyboard.press('Enter')
  await page.getByRole('tab', { name: 'Table' }).click()
  await page.getByText('Every attempt of every run, as a heatmap').click()
  const flip = page
    .getByRole('button', {
      name: /^case-1, .*Support agent v2.*: Did not pass a check$/,
    })
    .first()
  await flip.focus()
  await page.keyboard.press('Enter')
  const drawer = page.getByRole('dialog', { name: 'Case details: case-1' })
  await expect(drawer).toBeVisible()
  await expect(drawer).toContainText('Check failure')
  await expect(drawer).toContainText('Text not stored for privacy')
  await page.keyboard.press('Escape')
  await expect(drawer).toBeHidden()
  await expect(flip).toBeFocused()
})

test('caps the picks at four and lets the baseline be chosen', async ({
  page,
}) => {
  const state = await openCompare(page)
  for (const label of [
    'Support agent v1',
    'Support agent v2',
    'Support agent v3',
    'Support agent v2 \\(mini model\\)',
  ])
    await pick(page, label).check()
  await page.getByText('1 group has only one run').click()
  await expect(pick(page, 'Sales agent')).toBeDisabled()
  await expect(page.getByText('Remove one to pick another.')).toBeVisible()
  await pick(page, 'Support agent v2 \\(mini model\\)').uncheck()
  await page.getByLabel('Baseline').selectOption('lab-run-support-v2')
  await page.getByRole('button', { name: 'Compare 3 runs' }).click()
  await expect.poll(() => state.requests.length).toBe(1)
  expect(state.requests[0].searchParams.get('baseline')).toBe(
    'lab-run-support-v2',
  )
})

test('has polished loading, empty and error states', async ({ page }) => {
  const held = await openCompare(page, { holdRuns: true })
  await expect(page.getByLabel('Loading saved runs')).toBeVisible()
  held.release()
  await expect(pick(page, 'Support agent v1')).toBeVisible()

  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await openCompare(page, { runs: { runs: [] } })
  await expect(
    page.getByRole('heading', { name: 'No runs can be compared yet' }),
  ).toBeVisible()
  await expect(
    page.getByRole('link', { name: 'Set up a Benchmark' }),
  ).toHaveAttribute('href', '#benchmarks/configure')
  const tracking = page.getByRole('region', { name: 'Track regressions' })
  await expect(tracking).toContainText('Once you have a Benchmark run')
  await expect(tracking).not.toContainText('under Change runs')

  await page.unrouteAll({ behavior: 'ignoreErrors' })
  await openCompare(page, { failRunsOnce: true })
  await expect(page.getByRole('alert')).toContainText(
    'The saved runs did not load.',
  )
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(pick(page, 'Support agent v1')).toBeVisible()
})

test('shows a loading state while comparing', async ({ page }) => {
  const state = await openCompare(page, { holdComparison: true })
  await compare(page, ['Support agent v1', 'Support agent v2'])
  await expect(page.getByLabel('Comparing runs')).toBeVisible()
  state.release()
  await expect(page.getByLabel('Comparing runs')).toBeHidden()
  await expect(
    page.getByRole('heading', { name: 'Within limits', exact: true }),
  ).toBeVisible()
})

for (const reducedMotion of ['reduce', 'no-preference'] as const)
  test(`moves to the results after Compare with motion ${reducedMotion}`, async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion })
    await page.setViewportSize({ width: 1000, height: 500 })
    await page.addInitScript(() => {
      const scroll = Element.prototype.scrollTo as (
        options?: ScrollToOptions,
      ) => void
      Element.prototype.scrollTo = function (options?: unknown) {
        if (this.matches('.cmp-page'))
          document.documentElement.dataset.scrolled = String(
            (options as ScrollToOptions).behavior,
          )
        scroll.call(this, options as ScrollToOptions)
      }
    })
    await openCompare(page)
    await compare(page, ['Support agent v1', 'Support agent v2'])
    const heading = page.locator('.cmp-page h2:focus')
    await expect(heading).toBeInViewport()
    await expect(page.locator('html')).toHaveAttribute(
      'data-scrolled',
      reducedMotion === 'reduce' ? 'auto' : 'smooth',
    )
    // Only the results pane scrolls, so the app header stays in place.
    await expect
      .poll(() => page.locator('.cmp-page').evaluate((pane) => pane.scrollTop))
      .toBeGreaterThan(0)
    expect(await page.evaluate(() => window.scrollY)).toBe(0)
  })

test('exports every compared run with its verdict in each format', async ({
  page,
}) => {
  await page.addInitScript(() => {
    window.print = () => {}
  })
  await openCompare(page)
  await compare(page, [
    'Support agent v1',
    'Support agent v2',
    'Support agent v3',
  ])
  const share = page.getByRole('group', { name: 'Export' })
  const save = async (name: string) => {
    const [file] = await Promise.all([
      page.waitForEvent('download'),
      share.getByRole('button', { name, exact: true }).click(),
    ])
    return readFile((await file.path())!, 'utf8')
  }
  for (const format of ['HTML', 'Markdown']) {
    const text = await save(format)
    expect(text).toContain('Compared run 1: Within limits')
    expect(text).toContain('Compared run 2: Regression')
    expect(text).not.toContain('Support agent')
  }
  const json = JSON.parse(await save('JSON'))
  expect(
    json.compared.map((run: { name: string; verdict: { label: string } }) => [
      run.name,
      run.verdict.label,
    ]),
  ).toEqual([
    ['Compared run 1', 'Within limits'],
    ['Compared run 2', 'Regression'],
  ])

  await page.getByLabel('Include names and identifiers').check()
  await share.getByRole('button', { name: 'Print or save as PDF' }).click()
  const print = page.getByTestId('report-print-view')
  await expect(print).toContainText(
    'Compared run 1: Support agent v2: Within limits',
  )
  await expect(print).toContainText(
    'Compared run 2: Support agent v3: Regression',
  )
})

test('exports the comparison redacted and presents it', async ({ page }) => {
  await openCompare(page)
  await compare(page, ['Support agent v1', 'Support agent v2'])
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    page
      .getByRole('group', { name: 'Export' })
      .getByRole('button', { name: 'Markdown', exact: true })
      .click(),
  ])
  const text = await readFile((await file.path())!, 'utf8')
  expect(text).not.toContain('lab-run-support')
  expect(text).not.toContain('Support agent v2')
  await page.getByRole('button', { name: 'Presenter view' }).click()
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('ArrowRight')
  await expect(
    page.getByRole('heading', { name: 'Comparison', exact: true }),
  ).toBeVisible()
  await expect(
    page.getByRole('table', {
      name: 'Change from the baseline',
    }),
  ).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(
    page.getByRole('heading', { name: 'Within limits', exact: true }),
  ).toBeVisible()
})
