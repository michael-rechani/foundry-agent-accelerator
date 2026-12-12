import { expect, test } from '@playwright/test'
import { support, templates } from './helpers/catalog'
import { openLibrary, openPreviewInChat } from './helpers/library-lab'
import { followLink, openChat, workspaceNav } from './helpers/navigation'

test('preview explains that nothing is published and catalog failures can be retried', async ({
  page,
}) => {
  const state = await openLibrary(page, {
    preview: true,
    catalogFailure: true,
    hash: '#create',
  })
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Create from a template' }),
  ).toBeVisible()
  state.failCatalog = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.locator('.creation-template')).toHaveCount(templates.length)
  await workspaceNav(page)
    .getByRole('button', { name: /^Request log/ })
    .click()
  await expect(page.locator('.secondary-view')).toContainText(/preview/i)
})

test('a library preview says what the agent will return while the answer is on its way', async ({
  page,
}) => {
  await page.clock.install()
  const state = await openLibrary(page, {
    libraryPreview: true,
    stallChat: true,
  })
  await openPreviewInChat(page, support.label)
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue(support.sample_input)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.chat.length).toBe(1)
  expect(state.chat[0].agent_id).toBe(`library-${support.id}`)
  const waiting = page
    .getByRole('status')
    .filter({ hasText: 'working on your request' })
  await expect(waiting).toContainText(support.label)
  await expect(waiting).toContainText("You'll get:")
  await expect(waiting).toContainText(support.output)
  await expect(waiting).not.toContainText('Still working')
})

test('a library preview stays free of sample-data and in-progress pills in Chat', async ({
  page,
}) => {
  await openLibrary(page, { libraryPreview: true })
  await openPreviewInChat(page, support.label)
  const readiness = page.locator('.progress-pill')
  await expect(readiness).toHaveCount(0)
})

test('a library preview offers to create that agent and opens Create with it chosen', async ({
  page,
}) => {
  const state = await openLibrary(page, { libraryPreview: true })
  await openPreviewInChat(page, support.label)
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue(support.sample_input)
  // A preview can't be saved, so Create takes the place of the Save button.
  await expect(
    page.getByRole('button', { name: 'Save to shared history' }),
  ).toHaveCount(0)
  // Trying the agent comes first, so Create isn't styled as the main action.
  const classes = await page
    .getByRole('button', { name: 'Create this agent', exact: true })
    .evaluateAll((buttons) => buttons.map((button) => button.className))
  expect(classes.length).toBeGreaterThan(0)
  expect(classes.join(' ')).not.toMatch(/topbar-accent|primary/)
  await page
    .getByRole('button', { name: 'Create this agent', exact: true })
    .click()
  await expect(
    page.getByRole('heading', {
      name: 'Create from a template',
      exact: true,
    }),
  ).toBeVisible()
  await expect(
    page.locator('.creation-template[aria-pressed="true"]'),
  ).toContainText(support.label)
  await expect(
    page.getByRole('textbox', { name: 'What should your agent help with?' }),
  ).toHaveValue(support.example_request)
  // Moving between the pages sends, prepares and creates nothing.
  expect(state.chat).toHaveLength(0)
  expect(state.drafts).toBe(0)
  expect(state.creations).toBe(0)
})

test('on a wide screen the topbar and About this agent offer preview details and creation', async ({
  page,
}) => {
  const state = await openLibrary(page, { libraryPreview: true })
  await openPreviewInChat(page, support.label)
  await expect(page.locator('.agent-preview-badge')).toHaveText(
    'Library preview',
  )
  await expect(
    page.getByRole('button', { name: 'Create this agent', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(1)
  await page.locator('.agent-about > summary').click()
  const infoPanel = page.getByRole('complementary', {
    name: 'Selected agent guide',
  })
  await expect(infoPanel).toContainText('nothing is created until you confirm')
  // A preview can't be saved, so Create takes the place of the Save button.
  await expect(
    page.getByRole('button', { name: 'Save to shared history' }),
  ).toHaveCount(0)
  await page
    .getByRole('button', { name: 'Create this agent', exact: true })
    .click()
  await expect(
    page.getByRole('heading', {
      name: 'Create from a template',
      exact: true,
    }),
  ).toBeVisible()
  await expect(
    page.locator('.creation-template[aria-pressed="true"]'),
  ).toContainText(support.label)
  expect(state.chat).toHaveLength(1)
  expect(state.drafts).toBe(0)
  expect(state.creations).toBe(0)
})

test('Chat has no creation pointer and cannot create an agent itself', async ({
  page,
}) => {
  const state = await openLibrary(page)
  await openChat(page)
  const welcome = page.locator('.chat-welcome')
  await expect(welcome).toBeVisible()
  await expect(welcome).not.toContainText('Need something else?')
  await expect(
    welcome.getByRole('button', { name: 'Create an agent' }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Create this agent', exact: true }),
  ).toHaveCount(0)
  await followLink(page, '#create')
  await expect(
    page.getByRole('heading', {
      name: 'Create from a template',
      exact: true,
    }),
  ).toBeVisible()
  expect(state.chat).toHaveLength(0)
  expect(state.drafts).toBe(0)
  expect(state.creations).toBe(0)
})

test('without agent creation, Chat shows no Create pointer or button', async ({
  page,
}) => {
  await openLibrary(page, { libraryPreview: true, withoutCreation: true })
  await openChat(page)
  await expect(page.locator('.chat-welcome')).toBeVisible()
  await expect(page.locator('.chat-welcome')).not.toContainText(
    'Need something else?',
  )
  await expect(
    page
      .locator('.chat-welcome')
      .getByRole('button', { name: 'Create an agent' }),
  ).toHaveCount(0)
  await openPreviewInChat(page, support.label)
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue(support.sample_input)
  await expect(
    page.getByRole('button', { name: 'Create this agent', exact: true }),
  ).toHaveCount(0)
  await page.getByRole('button', { name: 'Send message' }).click()
  const save = page.getByRole('button', { name: 'Save to shared history' })
  await expect(save).toBeDisabled()
  await expect(save).toHaveAttribute('title', "Preview chats can't be saved.")
})
