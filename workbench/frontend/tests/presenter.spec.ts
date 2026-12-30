import { expect, test, type Page } from '@playwright/test'
import { screenshot } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { mockComparisons } from './helpers/compare-api'
import { benchmarkPage, openBenchmarks } from './helpers/navigation'

test.use({
  storageState: { cookies: [], origins: [] },
  viewport: { width: 1920, height: 1080 },
})

async function present(page: Page, labels: string[]) {
  await openWorkspace(page)
  await mockComparisons(page)
  await page.route('**/api/evaluate/runs/*/text', (route) =>
    route.fulfill({ status: 404, json: { error: 'text_not_found' } }),
  )
  await openBenchmarks(page)
  await benchmarkPage(page, 'Compare').click()
  for (const label of labels)
    await page
      .getByRole('checkbox', { name: new RegExp(`^Pick ${label} Jun`) })
      .check()
  await page.getByRole('button', { name: /^Compare \d runs$/ }).click()
  await page
    .getByRole('button', { name: 'Presenter view', exact: true })
    .click()
}

// The whole slide has to be on screen: nothing to scroll to in front of a room.
const fits = (page: Page) =>
  expect
    .poll(() =>
      page
        .locator('.presenter-slide')
        .evaluate(
          (element) =>
            element.scrollHeight <= element.clientHeight &&
            element.scrollWidth <= element.clientWidth,
        ),
    )
    .toBe(true)

for (const colorScheme of ['light', 'dark'] as const) {
  test(`presenter shows every compared run with its verdict in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await present(page, [
      'Support agent v1',
      'Support agent v2',
      'Support agent v3',
    ])
    const slide = page.locator('.presenter-slide')
    const verdicts = page.getByRole('list', {
      name: 'Verdict for each compared run',
    })
    await expect(verdicts.getByRole('listitem')).toHaveCount(2)
    await expect(verdicts).toContainText('Compared run 1')
    await expect(verdicts).toContainText('Compared run 2')
    for (const [index, name] of [
      'headline',
      'scorecard',
      'comparison',
      'heatmap',
      'next',
    ].entries()) {
      if (index) await page.keyboard.press('ArrowRight')
      await expect(slide.getByRole('heading', { level: 1 })).toBeFocused()
      await expect(slide).not.toContainText(
        /lab-run|Support agent|winner|wins|best/i,
      )
      await fits(page)
      await page.evaluate(() => (document.activeElement as HTMLElement)?.blur())
      await screenshot(
        page,
        testInfo,
        `presenter-3-runs-${colorScheme}-${index + 1}-${name}.png`,
      )
      await slide.getByRole('heading', { level: 1 }).focus()
    }
  })

  test(`presenter opens a two-run comparison with its verdict in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await present(page, ['Support agent v1', 'Support agent v2'])
    const slide = page.locator('.presenter-slide')
    await expect(slide.getByRole('heading', { level: 1 })).toHaveText(
      'No regression found in the compared run',
    )
    const verdicts = page.getByRole('list', {
      name: 'Verdict for each compared run',
    })
    await expect(verdicts.getByRole('listitem')).toHaveCount(1)
    await expect(verdicts).toContainText('Within limits')
    await expect(verdicts).toContainText(
      'The compared run stays within the limits against the baseline.',
    )
    await expect(verdicts).toContainText('not proof that it is better')
    await expect(slide).toContainText('6 tests × 3 repeats per run')
    await expect(slide).toContainText('What was tested')
    await expect(slide).toContainText('not to production readiness')
    await expect(slide).not.toContainText(
      /lab-run|Support agent|winner|wins|best/i,
    )
    await fits(page)
    for (const [index, name] of [
      'headline',
      'scorecard',
      'comparison',
      'heatmap',
      'next',
    ].entries()) {
      if (index) await page.keyboard.press('ArrowRight')
      await expect(
        page.locator('.presenter-slide').getByRole('heading', { level: 1 }),
      ).toBeFocused()
      await page.evaluate(() => (document.activeElement as HTMLElement)?.blur())
      await screenshot(
        page,
        testInfo,
        `presenter-2-runs-${colorScheme}-${index + 1}-${name}.png`,
      )
      await page
        .locator('.presenter-slide')
        .getByRole('heading', { level: 1 })
        .focus()
    }
  })
}
