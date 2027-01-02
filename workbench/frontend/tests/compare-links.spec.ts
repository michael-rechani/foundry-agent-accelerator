import { expect, test, type Page } from '@playwright/test'
import { openWorkspace } from './helpers/chat-lab'
import { mockComparisons } from './helpers/compare-api'
import { creationCapability } from './helpers/lab-config'
import { benchmarkPage, openBenchmarks } from './helpers/navigation'

test.use({
  storageState: { cookies: [], origins: [] },
  viewport: { width: 1440, height: 900 },
})

const runs =
  'runs=lab-run-support-v1,lab-run-support-v2&base=lab-run-support-v1'

async function openCompare(page: Page, entra = false) {
  await openWorkspace(
    page,
    entra
      ? {
          config: { agent_creation: creationCapability({ entra: 'readonly' }) },
        }
      : undefined,
  )
  const state = await mockComparisons(page)
  await page.route('**/api/evaluate/runs/*/text', (route) =>
    route.fulfill({ status: 404, json: { error: 'text_not_found' } }),
  )
  await openBenchmarks(page)
  await benchmarkPage(page, 'Compare').click()
  return state
}

async function compareTwo(page: Page) {
  for (const label of ['Support agent v1', 'Support agent v2'])
    await page
      .getByRole('checkbox', { name: new RegExp(`^Pick ${label} Jun`) })
      .check()
  await page.getByRole('button', { name: 'Compare 2 runs' }).click()
  await expect(page.getByRole('tab', { name: 'Summary' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
}

const follow = (page: Page, query: string) =>
  page.evaluate((query) => {
    window.location.hash = `#benchmarks/compare?${query}`
  }, query)

const header = (page: Page, name: string) =>
  page.locator('.cmp-tests thead tr:last-child th', { hasText: name })

test('hides and shows Table columns from the keyboard', async ({ page }) => {
  await openCompare(page)
  await compareTwo(page)
  await page.getByRole('tab', { name: 'Table' }).click()
  const picker = page.locator('.cmp-columns > summary')
  await expect(picker).toHaveText('Columns')
  const sort = page.getByRole('button', { name: 'Sort by baseline time' })
  await sort.click()
  const cells = page.locator('.cmp-tests tbody tr').first().locator('th, td')
  await expect(cells).toHaveCount(8)

  await picker.focus()
  await page.keyboard.press('Enter')
  const time = page.getByRole('checkbox', {
    name: 'Baseline typical reply time',
  })
  for (let step = 0; step < 3; step++) await page.keyboard.press('Tab')
  await expect(time).toBeFocused()
  await page.keyboard.press('Space')
  await expect(sort).toHaveCount(0)
  await expect(cells).toHaveCount(7)
  await expect(header(page, 'Test')).toBeVisible()
  await expect(header(page, 'Change')).toBeVisible()
  await expect(page).not.toHaveURL(/sort=/)
  await page.keyboard.press('Escape')
  await expect(picker).toBeFocused()
  await expect(picker).toHaveText('Columns · 1 hidden')
  await expect(time).toBeHidden()

  await picker.click()
  for (const box of await page.locator('.cmp-columns input').all())
    await box.uncheck()
  await expect(cells).toHaveCount(2)
  await expect(picker).toHaveText('Columns · 6 hidden')
  await time.check()
  await expect(cells).toHaveCount(3)
  await page.getByRole('heading', { name: 'Every test' }).click()
  await expect(time).toBeHidden()
})

test('copies a link that opens the same view without adding history', async ({
  page,
}) => {
  await openCompare(page)
  await compareTwo(page)
  const steps = await page.evaluate(() => window.history.length)
  await page.getByRole('tab', { name: 'Table' }).click()
  await page.locator('.cmp-filters').getByLabel('Category').selectOption({
    index: 1,
  })
  await page.getByRole('button', { name: 'Sort by compared time' }).click()
  await page.locator('.cmp-columns > summary').click()
  await page
    .getByRole('checkbox', { name: 'Compared est. cost per answer' })
    .uncheck()
  await page.getByRole('tab', { name: 'Side by side' }).click()
  await page.getByRole('button', { name: 'Next test' }).click()
  const opened = await page.locator('.cmp-side-nav').innerText()
  const id = await page.locator('.cmp-results [role=tabpanel] h2').innerText()
  expect(await page.evaluate(() => window.history.length)).toBe(steps)

  await page.evaluate(() => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: async (text: string) => {
          document.body.dataset.copied = text
        },
      },
    })
  })
  await page.getByRole('button', { name: 'Copy link' }).click()
  await expect(page.locator('.cmp-copy [role=status]')).toHaveText(
    'Link copied.',
  )
  const copied = await page.evaluate(() => document.body.dataset.copied ?? '')
  expect(copied).toBe(page.url())
  const params = new URLSearchParams(copied.split('?')[1])
  expect(Object.fromEntries(params)).toMatchObject({
    runs: 'lab-run-support-v1,lab-run-support-v2',
    base: 'lab-run-support-v1',
    vs: 'lab-run-support-v2',
    view: 'side',
    sort: 'compared-time',
    case: id,
    hide: 'compared-cost',
  })

  await page.goto('about:blank')
  await page.goto(copied)
  await expect(page.locator('.cmp-results h2', { hasText: id })).toBeFocused()
  await expect(page.locator('.cmp-side-nav')).toHaveText(opened, {
    useInnerText: true,
  })
  await expect(page.locator('.cmp-results [role=alert]')).toHaveCount(0)
  await page.getByRole('tab', { name: 'Table' }).click()
  await expect(
    page.locator('.cmp-filters').getByLabel('Category'),
  ).not.toHaveValue('')
  await expect(page.locator('.cmp-columns > summary')).toHaveText(
    'Columns · 1 hidden',
  )
  await expect(
    page.locator('.cmp-tests th[aria-sort=descending]').getByRole('button'),
  ).toHaveAccessibleName('Sort by compared time')
})

test('says plainly what a link asks for that isn’t there', async ({ page }) => {
  const state = await openCompare(page)

  await follow(page, `${runs}&view=side&group=grounded&case=case-99`)
  await expect(
    page.getByRole('heading', { name: 'The test in this link isn’t here' }),
  ).toBeVisible()
  await expect(page.locator('.cmp-side-nav')).toHaveCount(0)
  await page.getByRole('button', { name: 'Show the first test' }).click()
  await expect(page.locator('.cmp-side-nav')).toContainText('Test 1 of 6')

  await follow(page, `${runs}&view=grid&change=nothing`)
  await expect(page.locator('.cmp-results [role=alert]')).toContainText(
    'Part of this link couldn’t be used: the view, the change filter.',
  )

  await follow(
    page,
    'runs=lab-run-support-v1,lab-run-gone&base=lab-run-support-v1',
  )
  await expect(
    page.getByRole('alert').filter({ hasText: 'isn’t available to you' }),
  ).toBeVisible()
  await expect(page.locator('.cmp-results')).toHaveCount(0)
  await expect(page.locator('.cmp-actions')).toContainText('1 of 4 picked')

  const asked = state.requests.length
  await follow(page, 'runs=lab-run-support-v1&base=lab-run-support-v1')
  await expect(page.getByRole('alert')).toContainText(
    'This link doesn’t name a comparison the Lab can open.',
  )
  await expect(page.locator('.cmp-results')).toHaveCount(0)
  expect(state.requests).toHaveLength(asked)
})

test('an Entra share link restores the selected test after the login return', async ({
  page,
}) => {
  await openCompare(page, true)
  await compareTwo(page)
  await follow(
    page,
    `${runs}&vs=lab-run-support-v2&view=side&group=grounded&case=case-1&repeat=2`,
  )
  await expect(page.getByRole('button', { name: /^Repeat 2/ })).toHaveAttribute(
    'aria-pressed',
    'true',
  )

  const canonical = page.url()
  await page.evaluate(() => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: async (text: string) => {
          document.body.dataset.copied = text
        },
      },
    })
  })
  await page.getByRole('button', { name: 'Copy link' }).click()
  await expect(page.locator('.cmp-copy [role=status]')).toHaveText(
    'Link copied.',
  )
  const copied = new URL(
    (await page.locator('body').getAttribute('data-copied')) ?? '',
  )
  expect(copied.pathname).toBe('/.auth/login/aad')
  const returnTo = copied.searchParams.get('post_login_redirect_uri')
  expect(returnTo).toMatch(/^\/\?compare=/)
  await page.route('**/.auth/login/aad?*', (route) =>
    route.fulfill({ status: 302, headers: { location: returnTo ?? '' } }),
  )

  await page.goto('/#benchmarks')
  await page.goto(copied.href)
  await expect(page).toHaveURL(canonical)
  await expect(page.getByRole('button', { name: /^Repeat 2/ })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await page.reload()
  await expect(page).toHaveURL(canonical)
  await expect(page.getByRole('button', { name: /^Repeat 2/ })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await page.goBack()
  await expect(page).toHaveURL(/#benchmarks$/)
})

test('an expired comparison asks for sign-in and retains the linked repeat on retry', async ({
  page,
}) => {
  await openCompare(page, true)
  await page.route(
    '**/api/comparisons?*',
    (route) => route.fulfill({ status: 401, body: '' }),
    { times: 1 },
  )
  const query = `${runs}&vs=lab-run-support-v2&view=side&group=grounded&case=case-1&repeat=2`
  await follow(page, query)
  const problem = page.locator('.cmp-page [role=alert]')
  await expect(problem).toContainText('Refresh the page to sign in again.')
  await expect(page.locator('.cmp-results')).toHaveCount(0)
  await problem.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('button', { name: /^Repeat 2/ })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  expect(new URL(page.url()).hash).toBe(`#benchmarks/compare?${query}`)
})

test('keeps a link honest while the comparison changes', async ({ page }) => {
  await openCompare(page)

  // Clearing filters never swaps in another test for the one asked for.
  await follow(
    page,
    `${runs}&view=side&group=grounded&case=case-99&change=unclear`,
  )
  await expect(
    page.getByRole('heading', { name: 'The test in this link isn’t here' }),
  ).toBeFocused()
  await expect(page.locator('.cmp-side-nav')).toHaveCount(0)

  // Another link for the same runs gets the focus too.
  await follow(page, `${runs}&view=table`)
  await expect(page.getByRole('heading', { name: 'Every test' })).toBeFocused()
  await follow(page, `${runs}&view=table&sort=name`)
  await expect(page.locator('.cmp-results [role=alert]')).toBeFocused()

  // A new baseline leaves the link behind, so the address is written afresh.
  await page.getByText('Change runs').click()
  await page.locator('.cmp-actions select').selectOption('lab-run-support-v2')
  await expect(page).not.toHaveURL(/sort=name/)
  await expect(page.locator('.cmp-results [role=alert]')).toHaveCount(0)

  // Back to the plain address shows the picker alone.
  await page.evaluate(() => {
    window.location.hash = '#benchmarks/compare'
  })
  await expect(page.locator('.cmp-results')).toHaveCount(0)
})

test('offers the link to copy by hand when the clipboard refuses', async ({
  page,
}) => {
  await openCompare(page)
  await compareTwo(page)
  await page.evaluate(() => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: () => Promise.reject(new Error('refused')) },
    })
  })
  await page.getByRole('button', { name: 'Copy link' }).click()
  await expect(page.locator('.cmp-copy [role=status]')).toContainText(
    'The browser didn’t allow copying.',
  )
  await expect(page.getByLabel('Link to this view')).toHaveValue(page.url())
})
