import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { guidedReview } from './fixtures'
import { openSteps, openWorkspace, send } from './helpers/chat-lab'
import { creationCapability } from './helpers/lab-config'
import { openChat, openSection, openSharedHistory } from './helpers/navigation'

test('sharing details sit in the composer and the top bar has no shared-lab badge', async ({
  page,
}, testInfo) => {
  await openWorkspace(page, { config: { reviews_enabled: true } })
  await expect(page.getByTitle('About this shared lab')).toHaveCount(0)
  await expect(page.locator('.environment-badge')).toHaveCount(0)
  const summary = page.getByText('Privacy & billing')
  const privacy = page.locator('.composer-privacy')
  const sharedAccess = privacy.getByText('Anyone with access to this Lab can')
  await expect(privacy).toContainText('Saved chats are shared in this Lab')
  await expect(privacy).not.toContainText(/sample data/i)
  await expect(sharedAccess).toBeHidden()
  await summary.click()
  await expect(sharedAccess).toBeVisible()
  await expect(privacy).toContainText(
    'Anyone with access to this Lab can view or edit saved chats and saved reviews.',
  )
  await expect(privacy).not.toContainText(
    'No user sign-in or per-user access controls.',
  )
  await expect(privacy).not.toContainText(
    'Private networking does not isolate users.',
  )
  await expect(privacy).not.toContainText(/sample data/i)
  await expect(privacy).toContainText(
    'Saved chats expire 30 days after their last update.',
  )
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({
    path: testInfo.outputPath('sharing-details.png'),
  })
  await summary.press('Enter')
  await expect(sharedAccess).toBeHidden()
})

test('sharing details describe enabled services without promising disabled history', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: {
      history_enabled: false,
      reviews_enabled: true,
      agent_creation: creationCapability(),
    },
  })
  const privacy = page.locator('.composer-privacy')
  await expect(page.locator('#chat-privacy')).toHaveText('Chat history is off')
  await privacy.getByText('Privacy & billing').click()
  await expect(privacy).toContainText('view or edit saved reviews')
  await expect(privacy).not.toContainText('saved chats')
  await expect(privacy).toContainText(
    'Published agents are shared across this Lab and require an operator key.',
  )
})

test('sharing details mention saved chats without disabled reviews', async ({
  page,
}) => {
  await openWorkspace(page, { config: { reviews_enabled: false } })
  const privacy = page.locator('.composer-privacy')
  await privacy.getByText('Privacy & billing').click()
  await expect(privacy).toContainText(
    'Anyone with access to this Lab can view or edit saved chats.',
  )
  await expect(privacy).not.toContainText('saved reviews')
})

test('sharing details omit saved records when both services are disabled', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: { history_enabled: false, reviews_enabled: false },
  })
  const privacy = page.locator('.composer-privacy')
  await privacy.getByText('Privacy & billing').click()
  // Dictation's note depends on the browser, so it is checked in voice-input.
  const records = privacy.locator('details > p:not(.dictation-note)')
  await expect(records).toHaveText([
    "Use example data; sample agents don't connect to your systems.",
    'Live replies use Foundry models and may incur charges.',
  ])
  await expect(page.locator('#chat-billing')).toHaveText(
    'Live reply · may incur charges',
  )
  await expect(privacy).not.toContainText('Anyone with access to this Lab can')
  await expect(privacy).not.toContainText('Saved chats expire')
})

test('disconnected preview does not claim connected shared storage', async ({
  page,
}) => {
  await openWorkspace(page, { preview: true, startup: true })
  await expect(
    page.getByRole('heading', { level: 1, name: guidedReview.label }),
  ).toBeVisible()
  await expect(page.getByTitle('About this shared lab')).toHaveCount(0)
  await expect(page.getByText('Local preview', { exact: true })).toBeVisible()
  await expect(page.locator('.environment-badge')).toHaveAttribute(
    'title',
    'No model calls or server saving',
  )
  await expect(page.locator('.composer-preview-note')).toContainText(
    'Local preview makes no model calls',
  )
  await expect(
    page.getByRole('complementary', { name: 'Lab data boundary' }),
  ).toHaveCount(0)
})

test('Chat leads the sidebar, starts a new chat and lists the latest saved chat', async ({
  page,
}) => {
  await openWorkspace(page)
  const nav = page.getByRole('navigation', { name: 'Workspace' })
  await expect(
    nav.getByRole('button', { name: 'Conversation', exact: true }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(nav.getByRole('list', { name: 'Recent chats' })).toHaveCount(0)
  await send(page, 'Review synthetic APP-9')
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  const recent = nav
    .getByRole('list', { name: 'Recent chats' })
    .getByRole('button')
  await expect(recent).toHaveText(['Review synthetic APP-9'])
  await expect(recent).toHaveAttribute('aria-current', 'true')
  await nav.getByRole('button', { name: 'New chat', exact: true }).click()
  await expect(page.locator('.chat-welcome')).toBeVisible()
  await expect(recent).not.toHaveAttribute('aria-current', 'true')
  await recent.click()
  await expect(page.getByText('Review synthetic APP-9').first()).toBeVisible()
  await expect(recent).toHaveAttribute('aria-current', 'true')
})

test('save, reopen, follow up, update and delete shared history', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  await send(page)
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect(
    page.getByText('Saved / shared', { exact: true }).filter({ visible: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  await openSharedHistory(page)
  await page.locator('.saved-open').click()
  const storedSteps = await openSteps(page)
  await expect(storedSteps.locator('.answer-step-state')).toHaveText([
    'Saved earlier',
  ])
  await expect(storedSteps.getByText('Confirmed', { exact: true })).toHaveCount(
    0,
  )
  await page.locator('.receipt-details > summary').click()
  await expect(
    page.locator('.receipt').getByText('Stored / not reverified'),
  ).toBeVisible()
  await expect(page.getByText('Verified receipt', { exact: true })).toHaveCount(
    0,
  )
  await send(page, 'What evidence is missing?')
  expect(state.requests[1].history.map((message) => message.role)).toEqual([
    'user',
    'assistant',
  ])
  expect(state.requests[1].thread).not.toBe(state.requests[0].thread)
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect(
    page.getByText('Saved / shared', { exact: true }).filter({ visible: true }),
  ).toBeVisible()
  expect(state.updates).toEqual(['v1'])
  expect(state.saves[1].turns.every((turn) => !('stored' in turn))).toBeTruthy()
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  await openSharedHistory(page)
  await page
    .getByRole('button', { name: 'Delete Review synthetic APP-1' })
    .click()
  const confirm = page.getByRole('dialog', {
    name: 'Delete this saved conversation?',
  })
  await expect(confirm).toContainText('removed from shared history')
  await confirm.getByRole('button', { name: 'Delete for everyone' }).click()
  await expect(page.getByText('No saved conversations')).toBeVisible()
  expect(state.deletes).toEqual(['v2'])
})

test('conflicting save preserves local replies and allows export', async ({
  page,
}) => {
  const state = await openWorkspace(page, { conflict: true })
  await send(page)
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect(
    page.getByText('Saved / shared', { exact: true }).filter({ visible: true }),
  ).toBeVisible()
  await send(page, 'Keep this local follow-up')
  expect(state.requests[1].thread).toBe(state.requests[0].thread)
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect(page.getByRole('status')).toContainText(
    'updated this shared chat in another tab',
  )
  await expect(
    page.getByText('Keep this local follow-up', { exact: true }),
  ).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Export conversation' }),
  ).toBeEnabled()
  await expect(
    page
      .getByText('Unsaved changes', { exact: true })
      .filter({ visible: true }),
  ).toBeVisible()
})

test('history timeout releases controls without losing the draft', async ({
  page,
}) => {
  await page.clock.install()
  await openWorkspace(page, { stalledHistory: true })
  await page.getByRole('textbox', { name: 'Message' }).fill('Keep this draft')
  await openSharedHistory(page)
  await expect(page.getByText('Loading history...')).toBeVisible()
  await page.clock.runFor(45001)
  await expect(page.getByRole('status')).toContainText(
    'History request stopped',
  )
  await openChat(page)
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
    'Keep this draft',
  )
  await expect(page.getByRole('button', { name: 'Send message' })).toBeEnabled()
})

test('draft export includes unsent text and reload warns', async ({ page }) => {
  await openWorkspace(page)
  const editor = page.getByRole('textbox', { name: 'Message' })
  await editor.fill('Unsent synthetic draft')
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export conversation' }).click()
  const download = await downloadPromise
  const payload = JSON.parse(await readFile((await download.path())!, 'utf8'))
  expect(payload.draft).toBe('Unsent synthetic draft')
  const dialogPromise = page.waitForEvent('dialog')
  void page.reload().catch(() => null)
  const dialog = await dialogPromise
  expect(dialog.type()).toBe('beforeunload')
  await dialog.dismiss()
  await expect(editor).toHaveValue('Unsent synthetic draft')
})

test('an expired save keeps the current conversation and does not retry', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  await send(page, 'Keep this synthetic chat')
  let attempts = 0
  await page.route('**/api/conversations', (route) => {
    if (route.request().method() !== 'POST') return route.fallback()
    attempts++
    return route.fulfill({ status: 401, body: '' })
  })
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect(page.getByRole('status')).toContainText(
    'Refresh to sign in and save — your current chat is still here.',
  )
  await expect(page.locator('.user-message')).toContainText(
    'Keep this synthetic chat',
  )
  expect(attempts).toBe(1)
  expect(state.saves).toHaveLength(0)
})

test('Entra owner-scoped history uses account-private copy and surfaces sign-in errors', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: {
      history_scope: 'owner',
      reviews_enabled: true,
    },
  })
  const privacy = page.locator('.composer-privacy')
  await page.getByText('Privacy & billing').click()
  await expect(privacy).toContainText(
    'Only your signed-in Microsoft Entra account can access your saved chats and your saved reviews.',
  )
  await expect(privacy).not.toContainText('Anyone with access to this Lab can')
  await openSection(page, 'Chat')
  const historyButton = page.getByRole('button', { name: /^Recent chats/ })
  await expect(historyButton).toBeVisible()
  await historyButton.click()
  await expect(
    page.getByRole('heading', { name: 'Saved conversations' }),
  ).toBeVisible()
  await expect(
    page.getByText(/Private to your signed-in account\./),
  ).toBeVisible()
  await page.route('**/api/conversations', async (route) => {
    if (route.request().method() === 'GET') {
      await route.fulfill({
        status: 403,
        contentType: 'application/json',
        body: JSON.stringify({ error: 'entra_signin_required' }),
      })
      return
    }
    await route.continue()
  })
  await historyButton.click()
  await expect(page.getByRole('status')).toContainText(
    'Sign in with Microsoft Entra ID to use saved history. Your current chat is still here.',
  )
})
