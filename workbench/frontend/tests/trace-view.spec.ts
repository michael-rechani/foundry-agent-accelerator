import { expect, test } from '@playwright/test'
import { openWorkspace, send } from './helpers/chat-lab'

const routing = {
  mode: 'auto',
  action: 'multi',
  target_agent_id: 'customer-support-escalation',
  target_label: 'Customer Support + Finance & Billing',
  target_agent_ids: ['customer-support-escalation', 'finance-contract-control'],
  target_labels: ['Customer Support', 'Finance & Billing'],
  fallback: false,
  triage_ms: 300,
}

const timings = {
  total_ms: 6500,
  triage_ms: 300,
  specialist_ms: 6200,
  specialists: [
    {
      id: 'customer-support-escalation',
      label: 'Customer Support',
      elapsed_ms: 1800,
      status: 'completed',
    },
    {
      id: 'finance-contract-control',
      label: 'Finance & Billing',
      elapsed_ms: 6000,
      status: 'completed',
    },
  ],
}

test('Trace opens from an answer, moves by keyboard and fills the detail panel', async ({
  page,
}, testInfo) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await openWorkspace(page, {
    elapsedMs: 6500,
    routing,
    timings,
    receipts: [
      {
        tool: 'review_contract',
        call_id: 'call-1',
        verified: true,
        agent: 'finance-contract-control-agent',
        output: 'Synthetic specialist output.',
      },
    ],
  })
  await send(page)

  const open = page.getByRole('button', { name: 'Trace', exact: true })
  await expect(open).toHaveAttribute('aria-expanded', 'false')
  // The button shares the activity line, so a closed trace adds no height.
  const activity = page.locator('.answer-details > summary')
  const [buttonBox, summaryBox] = await Promise.all([
    open.boundingBox(),
    activity.boundingBox(),
  ])
  expect(Math.abs(buttonBox!.y - summaryBox!.y)).toBeLessThan(6)
  await page
    .locator('.answer-details')
    .locator('xpath=..')
    .screenshot({ path: testInfo.outputPath('trace-closed.png') })
  await open.click()
  await expect(
    page.getByRole('button', { name: 'Hide trace' }),
  ).toHaveAttribute('aria-expanded', 'true')

  const tree = page.getByRole('tree', { name: 'Steps in this turn' })
  await expect(tree).toBeVisible()
  const items = tree.getByRole('treeitem')
  await expect(items.first()).toContainText('Turn')
  await expect(items.filter({ hasText: 'Routing decision' })).toBeVisible()
  await expect(items.filter({ hasText: 'Customer Support' })).toBeVisible()
  await expect(items.filter({ hasText: 'Finance & Billing' })).toBeVisible()

  // Totals and the slowest step sit above the tree.
  const kpis = page.locator('.trace-kpis')
  await expect(kpis).toContainText('6.50 s')
  await expect(kpis.locator('.tone-slow')).toContainText('Finance & Billing')

  // The turn is selected first; arrow keys move between rows.
  await items.first().focus()
  await expect(items.first()).toHaveAttribute('aria-selected', 'true')
  await page.keyboard.press('ArrowDown')
  await expect(items.nth(1)).toBeFocused()
  await expect(items.nth(1)).toHaveAttribute('aria-selected', 'true')
  const detail = page.locator('.trace-detail')
  await expect(detail.locator('h4')).toHaveText('Routing decision')
  await expect(detail).toContainText('300 ms')

  await items.filter({ hasText: 'Finance & Billing' }).click()
  await expect(detail.locator('h4')).toHaveText('Finance & Billing')
  await expect(detail).toContainText('6.00 s')
  await expect(detail).toContainText('Slowest step')

  // The tool call sits under its specialist and carries a receipt.
  const tool = tree.locator('.kind-tool')
  await expect(tool).toHaveCount(1)
  await expect(tool).toHaveAttribute('aria-level', '3')
  await tool.click()
  await expect(
    detail.locator('summary', { hasText: 'Tool receipt' }),
  ).toBeVisible()
  await expect(detail).toContainText('Verified')

  // Collapse and expand the turn from the keyboard.
  await items.first().focus()
  await page.keyboard.press('ArrowLeft')
  await expect(items.first()).toHaveAttribute('aria-expanded', 'false')
  await expect(items).toHaveCount(1)
  await page.keyboard.press('ArrowRight')
  await expect(items.first()).toHaveAttribute('aria-expanded', 'true')
  expect(await items.count()).toBeGreaterThan(3)

  // Detail sections collapse.
  const overview = detail.locator('summary', { hasText: 'Overview' })
  await overview.click()
  await expect(detail.locator('details').first()).not.toHaveAttribute('open')

  await page
    .locator('.trace-view')
    .screenshot({ path: testInfo.outputPath('trace-light.png') })
  await page.emulateMedia({ colorScheme: 'dark' })
  await page
    .locator('.trace-view')
    .screenshot({ path: testInfo.outputPath('trace-dark.png') })
})
