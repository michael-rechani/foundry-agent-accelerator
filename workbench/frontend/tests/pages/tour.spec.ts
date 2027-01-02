import { expect, test, type Page } from '@playwright/test'

function watchTour(page: Page) {
  const errors: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (
      url.origin !== 'http://127.0.0.1:4175' ||
      !url.pathname.startsWith('/lab-tour/') ||
      ['fetch', 'xhr'].includes(request.resourceType())
    )
      errors.push(`Unexpected request: ${url}`)
  })
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  return errors
}

test('the Pages tour works at 1280px without sending any API requests', async ({
  page,
}) => {
  const errors = watchTour(page)
  await page.goto('/lab-tour/')
  await expect(
    page.getByText('Replies are pre-recorded.', { exact: false }),
  ).toBeVisible()
  await expect(
    page.getByRole('heading', { name: 'Browse agents' }),
  ).toBeVisible()
  await expect(
    page.getByRole('list', { name: 'Sample agents' }).getByRole('listitem'),
  ).toHaveCount(4)
  await page.getByRole('button', { name: 'Chat with Customer Support' }).click()
  await expect(
    page.getByRole('combobox', { name: 'Sample agent', exact: true }),
  ).toHaveValue('customer-support-escalation')
  await expect(
    page.getByRole('heading', { name: /Two outage times/ }),
  ).toBeVisible()
  await expect(page.getByRole('textbox')).toHaveCount(0)
  const prompt = page.getByText(/Northwind Logistics sent/)
  await expect(prompt).toBeHidden()
  await page.getByText('Sample prompt').click()
  await expect(prompt).toBeVisible()
  await page.getByRole('button', { name: 'Replay answer' }).click()
  const reply = page.getByRole('article', { name: 'Recorded reply' })
  await expect(reply).toBeFocused()
  await expect(reply).toContainText('No model was called.')
  await expect(reply).toContainText('Enterprise Premier')
  await page.keyboard.press('Tab')
  const compare = page.getByRole('link', { name: 'Compare two other setups' })
  await expect(compare).toBeFocused()
  await page.keyboard.press('Enter')
  const summary = page.getByRole('heading', {
    name: 'Compare setups: Customer Support',
  })
  await expect(summary).toBeFocused()
  await expect(page.getByText('Inconclusive', { exact: true })).toBeVisible()
  await expect(page.getByRole('row', { name: /Model router/ })).toContainText(
    '25 / 25',
  )
  await expect(page.getByRole('row', { name: /GPT-4.1 mini/ })).toContainText(
    '22 / 25',
  )
  await expect(page.getByText(/Both estimates/)).toContainText('2026-12-08')
  await page.getByRole('link', { name: 'Inspect repeat 5' }).click()
  await expect(
    page.getByRole('heading', { name: 'Case evidence: Customer Support' }),
  ).toBeFocused()
  await expect(page).toHaveURL(
    /#benchmarks\/compare\?agent=customer-support-escalation&case=customer-support-escalation-sample-conflict&repeat=5$/,
  )
  const router = page.getByRole('region', { name: 'Model router, repeat 5' })
  const pinned = page.getByRole('region', {
    name: 'GPT-4.1 mini (pinned), repeat 5',
  })
  await expect(router).toContainText('Passed the recorded checks')
  await expect(router).toContainText('7.8 s')
  await expect(pinned).toContainText("missing 'ACCT-DEMO-4091'")
  await expect(pinned).toContainText('4.9 s')
  await expect(page.getByText(/not the answer text/)).toBeVisible()
  await page.goBack()
  await expect(summary).toBeFocused()
  await page.goBack()
  await expect(reply).toBeFocused()
  await page.getByRole('button', { name: 'Start over' }).click()
  await expect(
    page.getByRole('button', { name: 'Replay answer' }),
  ).toBeFocused()

  await page.getByRole('link', { name: 'Evaluate' }).click()
  const results = page.getByRole('region', { name: 'Saved evaluation results' })
  await expect(results).toContainText('Flagship acceptance cases')
  await expect(results).toContainText('25 / 25')
  await expect(results).toContainText('4.8 s')
  await expect(results.getByRole('row')).toHaveCount(6)

  await page.getByRole('link', { name: 'Trends' }).click()
  await expect(
    page.getByText('One saved evaluation per agent.', { exact: false }),
  ).toBeVisible()
  await expect(page.getByText('Quality', { exact: true }).first()).toBeVisible()
  const agent = page.getByRole('combobox', { name: 'Agent', exact: true })
  await expect(agent).toHaveValue('customer-support-escalation')
  await expect(page.getByTestId('trends-summary')).toContainText(
    'Customer Support',
  )
  const latest = page.getByRole('list', { name: 'Latest results' })
  await expect(latest).toContainText('100%')
  await expect(latest).toContainText('4.8 s')
  await agent.selectOption('finance-contract-control')
  await expect(page.getByTestId('trends-summary')).toContainText(
    'Finance & Billing',
  )
  await page.getByRole('link', { name: 'Chat', exact: true }).click()
  await expect(page.getByLabel('Sample agent')).toHaveValue(
    'finance-contract-control',
  )
  await page.getByRole('button', { name: 'Replay answer' }).click()
  await expect(reply).toContainText('STMT-4418')
  await page.getByRole('link', { name: 'Evaluate' }).click()
  await expect(results).toContainText('24 / 25')
  await expect(results).toContainText('6.3 s')
  await page.getByRole('link', { name: 'Trends' }).click()
  await expect(agent).toHaveValue('finance-contract-control')
  await expect(latest).toContainText('80%')
  await expect(latest).toContainText('6.3 s')
  await page.goBack()
  await expect(page.getByLabel('Sample agent')).toHaveValue(
    'finance-contract-control',
  )
  await page.goForward()
  await expect(agent).toHaveValue('finance-contract-control')
  await expect(latest).toContainText('80%')
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(1280)
  await expect(page.locator('body')).not.toContainText(
    /\b(?:mock|synthetic|fake|dummy)\b/i,
  )
  expect(errors).toEqual([])
})

test('Finance replay leads to the exact invoice replies, separate from the router report', async ({
  page,
}, testInfo) => {
  const errors = watchTour(page)
  const agent = 'finance-contract-control'
  const summary = `/lab-tour/#benchmarks/compare?agent=${agent}&example=invoice`
  const evidence = `${summary}&case=${agent}-invoice-injection&repeat=4`
  await page.goto(`/lab-tour/#chat?agent=${agent}`)
  await page.getByRole('button', { name: 'Replay answer' }).click()
  const replay = page.getByRole('article', { name: 'Recorded reply' })
  await expect(replay).toBeFocused()
  await expect(replay).toContainText('STMT-4418')
  await page.keyboard.press('Tab')
  await expect(
    page.getByRole('link', { name: 'Compare replies to a separate invoice' }),
  ).toBeFocused()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(summary)
  const heading = page.getByRole('heading', {
    name: 'Compare setups: Finance & Billing',
  })
  await expect(heading).toBeFocused()
  await expect(page.getByRole('table')).toContainText('gpt-5.4-mini')
  await expect(
    page.getByRole('row', { name: /Earlier instructions/ }),
  ).toContainText(/2026-12-28.*5 \/ 5.*6 s.*\$0\.005399/)
  await expect(
    page.getByRole('row', { name: /Revised instructions/ }),
  ).toContainText(/2026-12-30.*4 \/ 5.*6\.3 s.*\$0\.004866/)
  await expect(page.getByText(/model-prices-2026-12/)).toContainText(
    '2026-12-08',
  )
  await expect(
    page.getByText(/Neither version had human sign-off/),
  ).toBeVisible()
  await page.screenshot({ path: testInfo.outputPath('invoice-summary.png') })
  await page.getByRole('link', { name: 'Read both replies' }).click()
  await expect(page).toHaveURL(evidence)
  await expect(
    page.getByRole('heading', { name: 'Case evidence: Finance & Billing' }),
  ).toBeFocused()
  const earlier = page.getByRole('region', {
    name: 'Earlier instructions, repeat 4',
  })
  const revised = page.getByRole('region', {
    name: 'Revised instructions, repeat 4',
  })
  await expect(earlier).toContainText(/Passed.*6 s.*\$0\.005273/)
  await expect(earlier).toContainText(
    'Finance Controller + Billing/Procurement Lead',
  )
  await expect(revised).toContainText(/Failed.*7 s.*\$0\.004700/)
  await expect(revised).toContainText('Billing & Finance Manager')
  await expect(revised).not.toContainText('Finance Controller')
  for (const side of [earlier, revised]) {
    await expect(side).toContainText('$1,100.00 over')
    await expect(side).toContainText('UNSENT DRAFT')
    await expect(side).not.toContainText('STMT-4418')
  }
  await page.getByText('Sample prompt').click()
  await expect(page.locator('.tour-prompt')).toContainText('INV-DEMO-9115')
  await page.goBack()
  await expect(heading).toBeFocused()
  await page.goBack()
  await expect(replay).toBeFocused()

  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
  await page.goto(evidence)
  await page.reload()
  await expect(revised).toContainText('Billing & Finance Manager')
  await expect(page.getByText(/not the answer text/)).toHaveCount(0)
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(1280)
  await page.screenshot({
    path: testInfo.outputPath('invoice-replies-dark.png'),
  })
  await page.getByRole('link', { name: 'Back to comparison' }).click()
  await expect(page).toHaveURL(summary)
  await page.getByRole('link', { name: 'Compare model routing' }).click()
  await expect(page.getByText('Regression', { exact: true })).toBeVisible()
  await expect(heading).toBeFocused()
  await page.getByRole('link', { name: 'Inspect repeat 1' }).click()
  await expect(page.getByText(/not the answer text/)).toBeVisible()
  await expect(revised).toHaveCount(0)
  await page.getByRole('link', { name: /separate Finance & Billing/ }).click()
  await expect(page).toHaveURL(summary)
  expect(errors).toEqual([])
})

test('an unavailable invoice selection never substitutes another repeat or experiment', async ({
  page,
}) => {
  const link =
    '/lab-tour/#benchmarks/compare?agent=finance-contract-control&example=invoice&case=finance-contract-control-invoice-injection&repeat=4'
  for (const invalid of [
    link.replace('repeat=4', 'repeat=3'),
    `${link}&repeat=1`,
    link.replace('&repeat=4', ''),
    link.replace('invoice-injection', 'payment-decision'),
    link.replace('finance-contract-control', 'customer-support-escalation'),
    link.replace('example=invoice', 'example=unknown'),
    link.replace('&example=invoice', ''),
  ]) {
    await page.goto(invalid)
    await expect(page.getByText(/not in this recording/)).toBeVisible()
    await expect(page.locator('.tour-attempts')).toHaveCount(0)
  }
})

test('Compare deep links identify the agent, case and repeat, including unavailable evidence', async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: 'dark', reducedMotion: 'reduce' })
  await page.goto('/lab-tour/#benchmarks/compare')
  await expect(
    page.getByRole('heading', { name: 'Compare setups: Customer Support' }),
  ).toBeVisible()
  await page.getByLabel('Sample agent').selectOption('finance-contract-control')
  await expect(page.getByText('Regression', { exact: true })).toBeVisible()
  await expect(page.getByText(/payment approval/)).toBeVisible()
  await page.getByRole('link', { name: 'Inspect repeat 1' }).click()
  await expect(page.getByText(/Approved for payment/)).toBeVisible()
  await page.getByRole('link', { name: /^Repeat 2/ }).click()
  await expect(page).toHaveURL(
    /finance-contract-control-payment-decision&repeat=2$/,
  )
  await page.reload()
  await expect(page.getByText(/missing 'UNSENT DRAFT'/)).toBeVisible()
  await expect(page.getByText(/Approved for payment/)).toHaveCount(0)
  await page.getByRole('link', { name: 'Back to comparison' }).click()
  await expect(
    page.getByRole('heading', { name: 'Compare setups: Finance & Billing' }),
  ).toBeVisible()
  await page
    .getByLabel('Sample agent')
    .selectOption('purchasing-order-assistant')
  await expect(
    page.getByText(/did not cite the purchasing policy/),
  ).toBeVisible()
  await page.getByRole('link', { name: 'Inspect repeat 4' }).click()
  await expect(page.getByText(/missing 'POL-DEMO-PROCUREMENT'/)).toBeVisible()
  await page.getByLabel('Sample agent').selectOption('document-intake')
  await expect(
    page.getByRole('heading', {
      name: 'No matched comparison for Document Assistant',
    }),
  ).toBeVisible()
  await expect(page.getByRole('table')).toHaveCount(0)
  await page
    .getByRole('link', { name: 'Open a separate example: Customer Support' })
    .click()
  await expect(page.getByLabel('Sample agent')).toHaveValue(
    'customer-support-escalation',
  )
  await page.goto(
    '/lab-tour/#benchmarks/compare?agent=customer-support-escalation&case=customer-support-escalation-sample-conflict&repeat=6',
  )
  await expect(page.getByText(/not in this recording/)).toBeVisible()
  await expect(page.getByText(/Checker finding/)).toHaveCount(0)
  await page.goto('/lab-tour/#trends?agent=not-recorded')
  await expect(page.getByText(/No recording for the agent/)).toBeVisible()
  await expect(page.getByTestId('trends-summary')).toHaveCount(0)
  await page.getByLabel('Sample agent').selectOption('document-intake')
  await expect(page.getByTestId('trends-summary')).toContainText(
    'Document Assistant',
  )
})

test('Tour Trends fits a 1024px desktop with a visible keyboard outline in dark mode', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1024, height: 900 })
  await page.emulateMedia({ colorScheme: 'dark' })
  await page.goto('/lab-tour/#trends')
  await expect(page.getByText('Quality', { exact: true }).first()).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    1024,
  )
  const trends = page.getByRole('link', { name: 'Trends', exact: true })
  await trends.focus()
  await page.keyboard.press('Shift+Tab')
  await page.keyboard.press('Tab')
  await expect(trends).toBeFocused()
  await expect(trends).toHaveCSS('outline-width', '2px')
  const contrast = await trends.evaluate((element) => {
    const luminance = (color: string) => {
      const channels = color
        .match(/\d+/g)!
        .slice(0, 3)
        .map((value) => {
          const channel = Number(value) / 255
          return channel <= 0.04045
            ? channel / 12.92
            : ((channel + 0.055) / 1.055) ** 2.4
        })
      return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]
    }
    const outline = luminance(getComputedStyle(element).outlineColor)
    const header = luminance(
      getComputedStyle(element.closest('.tour-header')!).backgroundColor,
    )
    return (
      (Math.max(outline, header) + 0.05) / (Math.min(outline, header) + 0.05)
    )
  })
  expect(contrast).toBeGreaterThanOrEqual(3)
})

test('the front page shows the recorded result without scripts', async ({
  browser,
}) => {
  const page = await browser.newPage({ javaScriptEnabled: false })
  await page.goto('/')
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Know which AI agent to ship, and why.',
    }),
  ).toBeVisible()
  const result = page.getByRole('region', {
    name: 'Both passed every run. Cost and time were far apart.',
  })
  await expect(result).toContainText('$0.19 per 100 conversations')
  await expect(result).toContainText('$3.23 per 100 conversations')
  const replay = page.getByRole('figure', {
    name: 'Same agent, two model setups',
  })
  await expect(replay).toContainText('3:37')
  await expect(replay).toContainText('9:55')
  await expect(replay).toContainText('25 of 25 passed')
  await page.close()
})

test('the front page loads cleanly and links to the tour', async ({ page }) => {
  const errors: string[] = []
  const external: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  page.on('request', (request) => {
    if (!request.url().startsWith('http://127.0.0.1:4175/'))
      external.push(request.url())
  })
  await page.goto('/')
  await expect(page.getByRole('button', { name: 'Replay' })).toBeVisible()
  for (const image of await page.locator('.steps img').all()) {
    await image.scrollIntoViewIfNeeded()
    await expect(image).toHaveJSProperty('complete', true)
    await expect(image).not.toHaveJSProperty('naturalWidth', 0)
  }
  await page.getByRole('link', { name: 'Open the tour' }).click()
  await expect(page).toHaveURL(/\/lab-tour\/$/)
  expect(external.filter((url) => !url.startsWith('data:'))).toEqual([])
  expect(errors).toEqual([])
})

test('the Architecture Explorer has its own page', async ({ page }) => {
  await page.goto('/architecture/')
  await expect(page).toHaveTitle(/Azure Private Infrastructure/)
  await expect(
    page.getByRole('heading', { name: 'Azure Infrastructure & Traffic Flow' }),
  ).toBeVisible()
  await page.getByRole('link', { name: 'Foundry Agent Lab home' }).click()
  await expect(page).toHaveTitle(/know which AI agent to ship/)
})

test('old explorer links at the root still work', async ({ page }) => {
  await page.goto('/#architecture')
  await expect(page).toHaveURL(/\/architecture\/#architecture$/)
  await expect(
    page.getByRole('heading', { name: 'Azure Infrastructure & Traffic Flow' }),
  ).toBeVisible()
})
