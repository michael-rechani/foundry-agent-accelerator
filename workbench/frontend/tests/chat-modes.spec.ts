import { type Page, expect, test } from '@playwright/test'
import { guidedReview, registry } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'

const caseHelper = registry.find(
  (item) => item.id === 'finance-contract-control',
)!
const twoAgents = { agents: [guidedReview, caseHelper] }

const editor = (page: Page) =>
  page.getByRole('textbox', { name: 'Message', exact: true })

test('empty chat stays clean without duplicate helper footers and sends nothing', async ({
  page,
}) => {
  const state = await openWorkspace(page, { config: twoAgents })
  await expect(page.locator('.conversation-view.is-empty')).toBeVisible()
  await expect(page.locator('.welcome-footer-actions')).toHaveCount(0)
  await expect(page.locator('.agent-picker')).toBeEnabled()
  expect(state.requests).toEqual([])
})

test('the topbar agent picker opens the agent list and a pick changes the agent', async ({
  page,
}) => {
  await openWorkspace(page, { config: twoAgents })
  await page.locator('.agent-picker').click()
  const list = page.getByRole('dialog', { name: 'Choose an agent' })
  await expect(list).toBeVisible()
  await expect(list.getByRole('searchbox')).toBeFocused()
  await list.getByRole('button', { name: new RegExp(caseHelper.label) }).click()
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    caseHelper.label,
  )
  await expect(list).toHaveCount(0)
})

test('starter pills step aside once the box has typed text and return when it is empty', async ({
  page,
}) => {
  await openWorkspace(page, { config: twoAgents })
  await expect(page.locator('.prompt-options button')).not.toHaveCount(0)
  await editor(page).fill('Fictional text I typed myself')
  await expect(page.locator('.prompt-options')).toHaveCount(0)

  await editor(page).fill('')
  await expect(page.locator('.prompt-options button')).not.toHaveCount(0)
})
