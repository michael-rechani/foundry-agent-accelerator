import { expect, test, type Page } from '@playwright/test'
import { guidedReview } from './fixtures'
import { seedAppearance } from './helpers/appearance'
import { openWorkspace } from './helpers/chat-lab'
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
import { mockSuites, savedSuite } from './helpers/suites-api'

async function openRun(page: Page, options: EvaluateMock = {}) {
  await page.setViewportSize({ width: 1000, height: 1400 })
  await openWorkspace(page)
  const mock = await mockEvaluate(page, options)
  await openEvaluate(page)
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await editConfiguration(page)
  await expect(
    page.getByRole('radio', { name: /Standard check/ }),
  ).toBeChecked()
  return mock
}

const onePass = (page: Page) =>
  page.getByRole('radio', { name: /^Run type: One pass/ })
const benchmark = (page: Page) =>
  page.getByRole('radio', { name: /^Run type: Benchmark/ })

for (const mode of ['light', 'dark']) {
  test(`a Benchmark of the Standard checks asks every question several times (${mode})`, async ({
    page,
  }, testInfo) => {
    await seedAppearance(page, { mode, accent: 'azure' })
    const mock = await openRun(page, {
      polls: [
        run({
          benchmark: true,
          repeats: 4,
          testSetLabel: 'Standard check',
          progress: { done: 7, total: 20 },
        }),
      ],
    })
    await expect(page.locator('html')).toHaveAttribute('data-theme', mode)
    await expect(onePass(page)).toBeChecked()
    await expect(
      page.getByText(
        'Asks each question once. Choose Benchmark to compare versions.',
      ),
    ).toBeVisible()
    await benchmark(page).check()
    const repeats = page.getByLabel('Repeats')
    await expect(repeats).toHaveValue('3')
    // The Standard check is 10 calls and at most $0.20 once; a Benchmark asks it three times.
    await expect(page.getByText('About 30 calls').first()).toBeVisible()
    await expect(page.getByText('$0.60', { exact: true })).toBeVisible()
    await expect(
      page.getByText(/Asks 5 questions × 3 = 15 answers/),
    ).toBeVisible()
    await repeats.selectOption('4')
    await expect(page.getByText('$0.80', { exact: true })).toBeVisible()
    await continueToRun(page)
    await expect(runSummary(page)).toContainText(
      'Benchmark · each question asked 4 times, every answer counted',
    )
    await expect(page.getByText('$0.80', { exact: true })).toBeVisible()
    const startBenchmark = page.getByRole('button', { name: 'Start Benchmark' })
    await expect(startBenchmark).toBeEnabled()
    await page
      .locator('.eval-form')
      .screenshot({ path: testInfo.outputPath(`benchmark-setup-${mode}.png`) })
    await startBenchmark.click()
    await expect.poll(() => mock.starts.length).toBe(1)
    expect(mock.starts[0]).toEqual({
      agent: guidedReview.id,
      testSetId: 'standard',
      repeats: 4,
      benchmark: true,
    })
    await expect(
      page.getByRole('heading', { name: /^Benchmark for / }),
    ).toBeVisible()
    await expect(page.getByText('Benchmark · 4 repeats')).toBeVisible()
    await expect(
      page.getByText(
        /7 of 20 answers checked \(5 questions, each asked 4 times\)/,
      ),
    ).toBeVisible()
    await page.screenshot({
      path: testInfo.outputPath(`benchmark-running-${mode}.png`),
    })
  })
}

test('a Benchmark that would pass the cost cap cannot start', async ({
  page,
}) => {
  await openRun(page, { status: { ...openStatus, perRunCapUsd: 0.5 } })
  await benchmark(page).check()
  await expect(page.locator('.eval-block-over_budget')).toBeVisible()
  await continueToRun(page)
  await expect(
    page.getByRole('button', { name: 'Start Benchmark' }),
  ).toBeDisabled()
  await expect(page.locator('.eval-block-over_budget')).toBeVisible()
  await editConfiguration(page)
  await onePass(page).check()
  await continueToRun(page)
  await expect(
    page.getByRole('button', { name: 'Start evaluation' }),
  ).toBeEnabled()
})

test('a Benchmark with typed questions needs an explicit switch to Quick Check', async ({
  page,
}) => {
  const mock = await openRun(page, {
    polls: [run({ state: 'running', testSetId: 'custom' })],
  })
  await benchmark(page).check()
  await page.getByRole('radio', { name: /Your own questions/ }).check()
  await expect(benchmark(page)).toHaveCount(0)
  await expect(
    page.getByText(/A Benchmark needs Standard checks or a saved suite/),
  ).toBeVisible()
  await page.getByLabel('Your own test questions').fill('Where is my order?')
  await expect(
    page.getByRole('button', { name: 'Continue to Run' }),
  ).toBeDisabled()
  expect(mock.starts).toEqual([])
  await page.getByRole('button', { name: 'Switch to Quick Check' }).click()
  await continueToRun(page)
  await expect(runSummary(page)).toContainText(
    'Save them as a suite to run a Benchmark you can compare',
  )
  await page.getByRole('button', { name: 'Start evaluation' }).click()
  await expect.poll(() => mock.starts.length).toBe(1)
  expect(mock.starts[0]).not.toHaveProperty('benchmark')
})

test('comparison budget and evidence change independently, with explicit repricing', async ({
  page,
}) => {
  const mock = await openRun(page, {
    status: {
      ...openStatus,
      perRunCapUsd: 1.6,
      verdictMinimum: { cases: 5, repeats: 4 },
    },
    agents: [
      ...agents,
      { ...agents[0], id: 'other-target', label: 'Other target' },
    ],
  })
  await benchmark(page).check()
  await page.getByRole('checkbox', { name: 'Other target' }).check()
  const plan = page.locator('.eval-plan')
  await expect(plan).toContainText('Fits the budget')
  await expect(plan).toContainText('Exploratory only: set at least 4 repeats')
  await page.getByLabel('Repeats').selectOption('5')
  await expect(plan).toContainText('Over budget')
  await expect(plan).toContainText('Eligible for a numeric verdict')
  await continueToRun(page)
  const start = page.getByRole('button', { name: 'Start comparison' })
  await expect(start).toBeDisabled()
  await page.getByRole('button', { name: 'Use 4 repeats ($1.60)' }).click()
  await expect(plan).toContainText('5 distinct cases × 4 repeats')
  await expect(plan).toContainText('Fits the budget')
  await expect(start).toBeEnabled()
  expect(mock.starts).toEqual([])
})

test('changing agents keeps Benchmark mode and never falls back to examples', async ({
  page,
}) => {
  const mock = await openRun(page)
  await benchmark(page).check()
  const agent = page.getByLabel('Agent', { exact: true })
  await agent.selectOption('created-my-agent')
  await expect(
    page.getByRole('radio', { name: /Your own questions/ }),
  ).toBeChecked()
  await expect(
    page.getByRole('button', { name: 'Continue to Run' }),
  ).toBeDisabled()
  await agent.selectOption(guidedReview.id)
  await expect(
    page.getByRole('radio', { name: /Standard check/ }),
  ).toBeChecked()
  await expect(benchmark(page)).toBeChecked()
  expect(mock.starts).toEqual([])
})

test('a saved suite version can be run as a Benchmark', async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 1400 })
  await openWorkspace(page)
  const mock = await mockEvaluate(page, {
    status: { ...openStatus, perRunCapUsd: 5 },
  })
  await mockSuites(page, { suites: [savedSuite()] })
  await page.goto('/#benchmarks/configure')
  await page.getByRole('radio', { name: /Your own questions/ }).check()
  await page.getByRole('button', { name: 'Use Support returns' }).click()
  await expect(
    page.getByText('Using saved suite “Support returns”, version 2'),
  ).toBeVisible()
  await expect(
    page.getByText(/Save them as a suite to run a Benchmark/),
  ).toHaveCount(0)
  await benchmark(page).check()
  await expect(page.getByLabel('Repeats')).toHaveValue('3')
  await expect(
    page.getByRole('group', { name: 'How to run it' }),
  ).toHaveAccessibleDescription(/6 questions × 3 = 18 answers/)
  await continueToRun(page)
  await expect(runSummary(page)).toContainText(
    'Support returns · version 2 · 6 questions',
  )
  await page.getByRole('button', { name: 'Start Benchmark' }).click()
  await expect.poll(() => mock.starts.length).toBe(1)
  expect(mock.starts[0]).toEqual({
    agent: expect.any(String),
    testSetId: 'custom',
    suite: {
      id: 'suite-0123456789ab',
      version: 2,
      fingerprint: 'bdb34be3a1c2d4e5',
    },
    repeats: 3,
    benchmark: true,
  })
})

test('a Foundry Quick Check of a saved suite says how often it asks, and can be a Benchmark', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1000, height: 1400 })
  await openWorkspace(page)
  const mock = await mockEvaluate(page, {
    status: { ...openStatus, perRunCapUsd: 5 },
    foundryAgents: [
      { name: 'sample-travel', kind: 'prompt', latestVersion: '2' },
    ],
    foundryVersions: [{ version: '2', kind: 'prompt', model: 'gpt-4.1-mini' }],
  })
  await mockSuites(page, { suites: [savedSuite()] })
  await openEvaluate(page)
  await editConfiguration(page)
  await page
    .getByLabel('Agent', { exact: true })
    .selectOption('foundry:sample-travel')
  await page.getByRole('button', { name: 'Use Support returns' }).click()
  const howToRun = page.getByRole('group', { name: 'How to run it' })
  await expect(howToRun).toHaveAccessibleDescription(/Asks each question once/)
  await page.getByLabel('Ask each question').selectOption('3')
  await expect(howToRun).toHaveAccessibleDescription(
    /Asks each question 3 times and checks only answers that came back/,
  )
  await benchmark(page).check()
  await expect(page.getByLabel('Ask each question')).toHaveCount(0)
  await continueToRun(page)
  await expect(runSummary(page)).toContainText('sample-travel v2')
  await page.getByRole('button', { name: 'Start Benchmark' }).click()
  await expect.poll(() => mock.starts.length).toBe(1)
  expect(mock.starts[0]).toMatchObject({
    agent: 'foundry:sample-travel@2',
    testSetId: 'custom',
    repeats: 3,
    benchmark: true,
  })
})

test('the run type and repeats work from the keyboard', async ({ page }) => {
  await openRun(page)
  await onePass(page).focus()
  await page.keyboard.press('ArrowDown')
  await expect(benchmark(page)).toBeChecked()
  await expect(benchmark(page)).toBeFocused()
  await page.keyboard.press('Tab')
  const repeats = page.getByLabel('Repeats')
  await expect(repeats).toBeFocused()
  await expect(
    page.getByRole('group', { name: 'How to run it' }),
  ).toHaveAccessibleDescription(/15 answers/)
  // Back to one pass after choosing 5 repeats: a library agent asks once, and the description says so.
  await repeats.selectOption('5')
  await onePass(page).check()
  await expect(
    page.getByRole('group', { name: 'How to run it' }),
  ).toHaveAccessibleDescription(
    'Asks each question once. Choose Benchmark to compare versions.',
  )
  await expect(page.getByText('About 10 calls').first()).toBeVisible()
})

test('Overview selects the requested run type without starting a run', async ({
  page,
}) => {
  const mock = await openRun(page)
  await page.goto('/#benchmarks')
  await expect(
    page.getByRole('link', { name: 'Track regressions in Compare' }),
  ).toHaveAttribute('href', '#benchmarks/compare')
  await page.getByRole('button', { name: 'Set up a Benchmark' }).press('Enter')
  await expect(page).toHaveURL(/#benchmarks\/configure$/)
  await expect(benchmark(page)).toBeChecked()
  await expect(page.getByLabel('Repeats')).toHaveValue('3')
  await page.goBack()
  await page.getByRole('button', { name: 'Start a Quick Check' }).click()
  await expect(page).toHaveURL(/#benchmarks\/configure$/)
  await expect(
    page.getByRole('radio', { name: /^Your own questions/ }),
  ).toBeChecked()
  await expect(
    page.getByRole('textbox', { name: 'Your own test questions' }),
  ).toBeVisible()
  await expect(benchmark(page)).toHaveCount(0)
  await expect(page.getByLabel('Repeats')).toHaveCount(0)
  expect(mock.starts).toEqual([])
})
