import { expect, test } from '@playwright/test'
import { docsScreenshot } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { mockEvaluate } from './helpers/evaluate-api'
import { benchmarkNav } from './helpers/navigation'

test.use({ storageState: { cookies: [], origins: [] } })

for (const colorScheme of ['light', 'dark'] as const) {
  test(`desktop benchmark overview and guided steps in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openWorkspace(page)
    const evaluation = await mockEvaluate(page)
    await page.goto('/')
    await expect(
      page.getByRole('heading', { name: 'Benchmarks', level: 1 }),
    ).toBeVisible()
    await expect(
      page.getByText('Loading workspace configuration...'),
    ).toBeHidden()
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-overview-${colorScheme}.png`,
    )

    const flow = benchmarkNav(page).getByRole('list', {
      name: 'Benchmark workflow',
    })
    const connect = flow.getByRole('link', { name: 'Connect' })
    await connect.focus()
    await page.keyboard.press('Tab')
    await expect(flow.getByRole('link', { name: 'Configure' })).toBeFocused()
    await page.keyboard.press('Shift+Tab')
    await page.keyboard.press('Enter')
    await expect(connect).toHaveAttribute('aria-current', 'step')
    await expect(
      page.getByRole('heading', { name: 'Choose an agent to test' }),
    ).toBeFocused()
    await expect(
      page.getByRole('heading', { name: 'Coming next' }),
    ).toBeVisible()
    await docsScreenshot(
      page,
      testInfo,
      `benchmarks-connect-${colorScheme}.png`,
    )

    await page.getByRole('link', { name: 'Continue to Configure' }).click()
    await expect(
      page.getByRole('heading', { name: 'Decide what to test' }),
    ).toBeFocused()
    await page.getByRole('link', { name: 'Configure a Quick Check' }).click()
    await expect(page).toHaveURL(/#benchmarks\/run$/)
    await expect(
      page.getByRole('heading', { name: 'Evaluate an agent' }),
    ).toBeVisible()
    await flow.getByRole('link', { name: 'Analyze' }).click()
    await expect(
      page.getByRole('heading', { name: 'Experiments', exact: true }),
    ).toBeVisible()
    await flow.getByRole('link', { name: 'Compare' }).click()
    await expect(
      page.getByRole('link', { name: 'Open Trends', exact: true }),
    ).toBeVisible()
    await flow.getByRole('link', { name: 'Improve' }).click()
    await expect(
      page.getByRole('link', { name: 'Review scorecards' }),
    ).toBeVisible()
    await page.goBack()
    await expect(flow.getByRole('link', { name: 'Compare' })).toHaveAttribute(
      'aria-current',
      'step',
    )
    await page.reload()
    await expect(
      page.getByRole('heading', { name: 'Compare under the same conditions' }),
    ).toBeVisible()
    expect(evaluation.starts).toEqual([])
  })
}

test('a configuration failure is recoverable without losing the guided step', async ({
  page,
}) => {
  const state = await openWorkspace(page, { startup: 'failed' })
  await page.goto('/#benchmarks/configure')
  const error = page
    .getByRole('alert')
    .filter({ hasText: 'Retry, or ask the Lab owner' })
  await expect(error).toBeVisible()
  await expect(
    benchmarkNav(page).getByRole('link', { name: 'Configure' }),
  ).toHaveAttribute('aria-current', 'step')
  await error.getByRole('button', { name: 'Retry' }).click()
  await expect(error).toBeHidden()
  await expect(
    page.getByRole('heading', { name: 'Decide what to test' }),
  ).toBeVisible()
  expect(state.configRequests).toBe(2)
})
