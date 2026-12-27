import { expect, test } from '@playwright/test'

test('the Pages tour works at 1280px without sending any API requests', async ({
  page,
}) => {
  const requests: string[] = []
  const errors: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (
      url.origin !== 'http://127.0.0.1:4175' ||
      !url.pathname.startsWith('/lab-tour/')
    )
      requests.push(request.url())
  })
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })

  await page.goto('/lab-tour/')
  await expect(
    page.getByText('Replies are pre-recorded.', { exact: false }),
  ).toBeVisible()
  await expect(
    page.getByRole('heading', { name: 'Agent library' }),
  ).toBeVisible()
  await expect(
    page.getByRole('list', { name: 'Sample agents' }).getByRole('listitem'),
  ).toHaveCount(4)
  await page.getByRole('button', { name: 'Chat with Customer Support' }).click()
  await expect(
    page.getByRole('combobox', { name: 'Sample agent', exact: true }),
  ).toHaveValue('customer-support-escalation')
  await expect(page.getByRole('button', { name: 'Send' })).toBeDisabled()
  await page.getByRole('button', { name: 'Use suggested prompt' }).click()
  await expect(page.getByLabel('Selected prompt')).toHaveValue(
    /Northwind Logistics/,
  )
  await page.getByRole('button', { name: 'Send' }).click()
  const reply = page.getByRole('article', { name: 'Recorded reply' })
  await expect(reply).toContainText('No model was called.')
  await expect(reply).toContainText('Enterprise Premier')

  await page.getByRole('link', { name: 'Evaluate' }).click()
  const results = page.getByRole('region', { name: 'Saved evaluation results' })
  await expect(results).toContainText('Flagship acceptance cases')
  await expect(results).toContainText('25 / 25')
  await expect(results.getByRole('row')).toHaveCount(6)

  await page.getByRole('link', { name: 'Trends' }).click()
  await expect(
    page.getByText('One saved evaluation per agent.', { exact: false }),
  ).toBeVisible()
  await expect(page.getByText('Quality', { exact: true }).first()).toBeVisible()
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(1280)
  await expect(page.locator('body')).not.toContainText(
    /\b(?:mock|synthetic|fake|dummy)\b/i,
  )
  expect(requests).toEqual([])
  expect(errors).toEqual([])
})

test('the Architecture Explorer still occupies the Pages root', async ({
  page,
}) => {
  await page.goto('/')
  await expect(page).toHaveTitle(/Azure Private Infrastructure/)
  await expect(
    page.getByRole('heading', { name: 'Azure Infrastructure & Traffic Flow' }),
  ).toBeVisible()
})
