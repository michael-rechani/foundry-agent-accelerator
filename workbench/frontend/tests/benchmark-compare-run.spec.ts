import { expect, test, type Page } from '@playwright/test'
import { guidedReview } from './fixtures'
import { seedAppearance } from './helpers/appearance'
import { openWorkspace } from './helpers/chat-lab'
import { mockComparisons } from './helpers/compare-api'
import {
  agents,
  mockEvaluate,
  openStatus,
  run,
  type EvaluateMock,
} from './helpers/evaluate-api'
import {
  continueToRun,
  editConfiguration,
  openEvaluate,
  runSummary,
} from './helpers/navigation'

const twin = {
  id: 'support-twin',
  label: 'Support twin',
  kind: 'library',
  testSetIds: ['standard', 'samples', 'custom'],
}

const comparisonId = 'lab-compare-20261220090000-abcdef'

type Target = {
  agent: string
  label: string
  runId: string | null
  state: string | null
}

const comparison = (state: string, targets: Target[], extra = {}) => ({
  runId: comparisonId,
  comparisonId,
  kind: 'comparison',
  state,
  testSetId: 'standard',
  testSetLabel: 'Standard check',
  repeats: 3,
  baseline: guidedReview.id,
  capUsd: 5,
  spentUsd: 0.42,
  targets,
  ...extra,
})

const first = (state: string | null, runId: string | null = null) => ({
  agent: guidedReview.id,
  label: guidedReview.label,
  runId,
  state,
})
const second = (state: string | null, runId: string | null = null) => ({
  agent: twin.id,
  label: twin.label,
  runId,
  state,
})

// Answers the comparison routes. The comparison reads each answer in `answers` once; the last one repeats.
async function mockComparisonRun(page: Page, answers: unknown[]) {
  const state = { starts: [] as unknown[], stops: 0, polled: 0, advance: 0 }
  await page.route('**/api/evaluate/comparisons**', async (route) => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (request.method() === 'POST' && path.endsWith('/comparisons')) {
      state.starts.push(request.postDataJSON())
      return route.fulfill({ status: 202, json: { comparisonId } })
    }
    if (path.endsWith('/stop')) {
      state.stops++
      state.advance = answers.length - 1
      return route.fulfill({ json: { state: 'stopped' } })
    }
    state.polled++
    return route.fulfill({
      json: answers[Math.min(state.advance, answers.length - 1)],
    })
  })
  return state
}

async function openRun(page: Page, options: EvaluateMock = {}) {
  await page.setViewportSize({ width: 1000, height: 1400 })
  await openWorkspace(page)
  const mock = await mockEvaluate(page, {
    agents: [...agents, twin],
    status: { ...openStatus, perRunCapUsd: 5 },
    ...options,
  })
  await openEvaluate(page)
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await editConfiguration(page)
  await page.getByRole('radio', { name: /^Run type: Benchmark/ }).check()
  return mock
}

for (const mode of ['light', 'dark']) {
  test(`one Benchmark over two targets opens in Compare with its baseline (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    await openRun(page, {
      polls: [
        run({ runId: 'lab-run-support-v1', benchmark: true, repeats: 3 }),
      ],
    })
    const runs = await mockComparisonRun(page, [
      comparison('running', [
        first('running', 'lab-run-support-v1'),
        second(null),
      ]),
      comparison('done', [
        first('done', 'lab-run-support-v1'),
        second('done', 'lab-run-support-v2'),
      ]),
    ])
    const compare = await mockComparisons(page)
    const others = page.getByRole('group', {
      name: 'Compare with other targets',
    })
    await expect(others).toBeVisible()
    // Only Lab agents that offer the same test set can be compared on it.
    await expect(others.getByRole('checkbox')).toHaveCount(1)
    await others.getByRole('checkbox', { name: twin.label }).check()
    const baseline = others.getByLabel('Baseline')
    await expect(baseline).toHaveValue(guidedReview.id)
    // The Standard check is at most $0.20 once; three repeats on two targets.
    await expect(page.getByText('For all 2 targets together.')).toBeVisible()
    await expect(page.getByText('$1.20', { exact: true })).toBeVisible()
    await page.locator('.eval-form').screenshot({
      path: testInfo.outputPath(`compare-run-configure-${mode}.png`),
    })
    await continueToRun(page)
    // Run shows what Configure set up, with the baseline marked.
    const summary = runSummary(page)
    await expect(summary).toContainText('Targets')
    await expect(
      summary.getByRole('listitem').filter({ hasText: guidedReview.label }),
    ).toContainText('Baseline')
    await expect(summary).toContainText(twin.label)
    await expect(page.getByText('$1.20', { exact: true })).toBeVisible()
    const start = page.getByRole('button', { name: 'Start comparison' })
    await expect(start).toBeEnabled()
    await page.locator('.eval-form').screenshot({
      path: testInfo.outputPath(`compare-run-setup-${mode}.png`),
    })
    await start.click()
    await expect.poll(() => runs.starts.length).toBe(1)
    expect(runs.starts[0]).toEqual({
      targets: [guidedReview.id, twin.id],
      testSetId: 'standard',
      repeats: 3,
      baseline: guidedReview.id,
    })
    const title = page.getByRole('heading', {
      name: 'Comparison of 2 targets',
    })
    await expect(title).toBeFocused()
    const list = page.locator('.eval-comparison-targets')
    await expect(list.getByRole('listitem').first()).toContainText('Baseline')
    await expect(list.getByRole('listitem').last()).toContainText(
      'Waiting for the target before it',
    )
    await page.screenshot({
      path: testInfo.outputPath(`compare-run-running-${mode}.png`),
    })
    runs.advance = 1
    const open = page.getByRole('button', { name: 'Open in Compare' })
    await expect(open).toBeVisible({ timeout: 10_000 })
    await page.screenshot({
      path: testInfo.outputPath(`compare-run-done-${mode}.png`),
    })
    await open.click()
    await expect.poll(() => compare.requests.length).toBeGreaterThan(0)
    const url = compare.requests[0]
    expect(url.searchParams.get('ids')?.split(',').sort()).toEqual([
      'lab-run-support-v1',
      'lab-run-support-v2',
    ])
    expect(url.searchParams.get('baseline')).toBe('lab-run-support-v1')
    await expect(
      page
        .getByRole('table', { name: 'Results by run' })
        .getByRole('row', { name: /Support agent v1/ }),
    ).toContainText('Baseline')
  })
}

test('the total for every target must fit the cap', async ({ page }) => {
  await openRun(page, { status: { ...openStatus, perRunCapUsd: 1 } })
  await expect(page.locator('.eval-block-over_budget')).toHaveCount(0)
  await page
    .getByRole('group', { name: 'Compare with other targets' })
    .getByRole('checkbox', { name: twin.label })
    .check()
  await expect(page.locator('.eval-block-over_budget')).toBeVisible()
  await continueToRun(page)
  await expect(
    page.getByRole('button', { name: 'Start comparison' }),
  ).toBeDisabled()
  await expect(page.locator('.eval-block-over_budget')).toBeVisible()
})

test('stopping a comparison stops the targets still to run', async ({
  page,
}) => {
  await openRun(page)
  const runs = await mockComparisonRun(page, [
    comparison('running', [first('running', 'run-1'), second(null)]),
    comparison('stopped', [first('stopped', 'run-1'), second(null)], {
      stopReason: 'user',
      message: 'You stopped the comparison. The targets after it did not run.',
    }),
  ])
  await page
    .getByRole('group', { name: 'Compare with other targets' })
    .getByRole('checkbox', { name: twin.label })
    .check()
  await continueToRun(page)
  await page.getByRole('button', { name: 'Start comparison' }).click()
  await page.getByRole('button', { name: 'Stop the comparison' }).click()
  await expect.poll(() => runs.stops).toBe(1)
  await expect(
    page.getByText(
      'You stopped the comparison. The targets after it did not run.',
    ),
  ).toBeVisible()
  await expect(page.getByText('Not run', { exact: true })).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Open in Compare' }),
  ).toHaveCount(0)
  await expect(
    page.getByText('Compare needs at least two targets that finished.', {
      exact: false,
    }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Back to Run' }).click()
  await expect(
    page.getByRole('button', { name: /Start (comparison|Benchmark)/ }),
  ).toBeVisible()
})
