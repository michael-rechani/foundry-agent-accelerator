import { type Page, expect, test } from '@playwright/test'
import { guidedReview, registry } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { workspaceNav } from './helpers/navigation'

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

test('What can I create? lives in the Agent library header with no model call', async ({
  page,
}) => {
  const state = await openWorkspace(page, { config: twoAgents })
  await workspaceNav(page)
    .getByRole('button', { name: /^Agents/ })
    .click()
  const toggle = page
    .locator('.library-hero')
    .getByRole('button', { name: /What can I create\?/ })
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  const guide = page.getByRole('region', { name: 'What can I create?' })
  await expect(guide).toContainText('Agents you can use')
  await expect(guide).toContainText(guidedReview.label)
  expect(state.requests).toEqual([])

  await toggle.click()
  await expect(guide).toHaveCount(0)
})

test('choosing an agent from What can I create? starts a chat with it', async ({
  page,
}) => {
  await openWorkspace(page, { config: twoAgents })
  await workspaceNav(page)
    .getByRole('button', { name: /^Agents/ })
    .click()
  await page
    .locator('.library-hero')
    .getByRole('button', { name: /What can I create\?/ })
    .click()
  await page.getByRole('button', { name: `Use ${caseHelper.label}` }).click()
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    caseHelper.label,
  )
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
