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
import { benchmarkNav, openBenchmarks } from './helpers/navigation'

test.use({
  storageState: { cookies: [], origins: [] },
  viewport: { width: 1000, height: 900 },
})

async function openCompare(page: Page, options = {}) {
  await openWorkspace(page)
  const state = await mockComparisons(page, options)
  await openBenchmarks(page)
  await benchmarkNav(page)
    .getByRole('link', { name: 'Compare', exact: true })
    .click()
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

async function compare(page: Page, labels: string[]) {
  for (const label of labels) await pick(page, label).check()
  await page.getByRole('button', { name: /^Compare \d runs$/ }).click()
}

test('a pinned baseline automatically checks the latest saved run after reload', async ({
  page,
}) => {
  const state = await openCompare(page)
  await pick(page, 'Support agent v1').check()
  await page
    .getByRole('button', { name: 'Pin Support agent v1 as baseline' })
    .click()
  const tracking = page.getByRole('region', { name: 'Track regressions' })
  await expect(tracking.getByRole('status')).toContainText('Inconclusive')
  expect(state.requests.at(-1)?.searchParams.get('ids')).toBe(
    'lab-run-support-v1,lab-run-support-mini',
  )

  await page.reload()
  await expect(tracking.getByRole('status')).toContainText('Inconclusive')
  await tracking.getByRole('button', { name: 'Unpin Support agent v1' }).click()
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
    await expect(page.locator('.cmp-next')).toContainText(
      'not proof that one is better',
    )
    const table = page.getByRole('table', { name: 'Results by run' })
    await expect(table.getByRole('row')).toHaveCount(3)
    await expect(
      table.getByRole('row', { name: /Support agent v1/ }),
    ).toContainText('Baseline')
    await expect(table).toContainText('95% interval')
    await expect(page.locator('.cmp-verdict')).toHaveText('Within limits')
    // Within limits is not proof of anything better, so it isn't shown in the improvement color.
    expect(await color(page.locator('.cmp-verdict'))).not.toBe(
      await token(page, '--success-fg'),
    )
    await expect(
      page.getByRole('img', { name: /Pass rate against typical reply time/ }),
    ).toBeVisible()
    await expect(
      page.getByRole('heading', { name: /Passed → did not pass · 1/ }),
    ).toBeVisible()
    await expect(
      page.getByRole('heading', { name: /Did not pass → passed · 1/ }),
    ).toBeVisible()
    await fullPage(page, testInfo, `compare-matched-${colorScheme}.png`)
  })

  test(`explains why runs of different test sets can't be compared in ${colorScheme}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ colorScheme })
    await openCompare(page)
    await compare(page, ['Support agent v1', 'Sales agent'])
    const alert = page.getByRole('alert')
    await expect(alert).toContainText('These runs can’t be compared')
    await expect(alert).toContainText('different test sets')
    await expect(alert).toContainText('No verdict is shown')
    await expect(page.locator('.cmp-verdict')).toHaveCount(0)
    await expect(
      page.getByRole('heading', { name: 'Results by run' }),
    ).toHaveCount(0)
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
    await expect(page.locator('.cmp-verdict')).toHaveText('Inconclusive')
    await expect(page.locator('.cmp-next')).toContainText('No verdict yet')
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

test('shows a regression from the verdict rules and its flipped cases', async ({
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
  await expect(page.locator('.cmp-next')).toContainText(
    'Support agent v3 shows a regression',
  )
  const flipsFor = page.getByLabel(/Compare Support agent v1 with/)
  await flipsFor.selectOption({ label: 'Support agent v3' })
  await expect(
    page.getByRole('heading', { name: /Passed → did not pass · 2/ }),
  ).toBeVisible()
})

test('lists runs that cannot be compared with the reason', async ({ page }) => {
  await openCompare(page)
  await expect(pick(page, 'Support agent \\(my questions\\)')).toHaveCount(0)
  await page.getByText('1 saved run can’t be compared').click()
  await expect(page.locator('.cmp-unavailable')).toContainText(
    'Custom questions are not stored',
  )
  await expect(page.locator('.cmp-group')).toHaveCount(2)
  await expect(page.getByText('Only one run of this test set.')).toBeVisible()
})

test('works from the keyboard and opens the case drawer', async ({ page }) => {
  await openCompare(page)
  await pick(page, 'Support agent v2').focus()
  await page.keyboard.press('Space')
  await page.keyboard.press('Tab')
  await expect(pick(page, 'Support agent v1')).toBeFocused()
  await page.keyboard.press('Space')
  await expect(page.getByText('2 of 4 picked')).toBeVisible()
  await page.getByRole('button', { name: 'Compare 2 runs' }).focus()
  await page.keyboard.press('Enter')
  const flip = page.getByRole('button', {
    name: 'case-1, compared run: Did not pass a check. Open case details',
  })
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
  await expect(tracking).not.toContainText('Pick a run below')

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
  await expect(page.locator('.cmp-verdict')).toHaveText('Within limits')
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
      name: 'Compared setup against the reference setup',
    }),
  ).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.locator('.cmp-verdict')).toHaveText('Within limits')
})
