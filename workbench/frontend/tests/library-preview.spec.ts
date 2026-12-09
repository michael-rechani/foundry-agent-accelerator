import { expect, test } from '@playwright/test'
import { support, templates } from './helpers/catalog'
import { openAgent, openLibrary } from './helpers/library-lab'
import { followLink, openChat, workspaceNav } from './helpers/navigation'
import { demoScenarios } from '../src/demo-scenarios'

test('preview explains that nothing is published and catalog failures can be retried', async ({
  page,
}) => {
  const state = await openLibrary(page, { preview: true, catalogFailure: true })
  await expect(page.getByRole('alert')).toBeVisible()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Agent library' }),
  ).toBeVisible()
  state.failCatalog = false
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect(page.locator('.library-card')).toHaveCount(templates.length)
  await openAgent(page, support.label)
  await page.getByRole('tab', { name: 'Try it' }).click()
  await expect(page.getByRole('tabpanel')).toContainText(
    'Local preview: you can prepare and review a setup, but nothing is published.',
  )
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
  await openAgent(page, support.label)
  await page.getByRole('tab', { name: 'Try it' }).click()
  await page
    .getByRole('tabpanel')
    .getByRole('button', { name: 'Try it in Chat' })
    .click()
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

test('a sample-data preview says "Sample data · Ready to try" in the library and in Chat', async ({
  page,
}) => {
  await openLibrary(page, { libraryPreview: true })
  await openAgent(page, support.label)
  const readiness = page.locator(
    '.library-badge, .library-progress, .progress-pill',
  )
  await expect(
    page.locator('.library-badge', { hasText: 'Sample data · Ready to try' }),
  ).toHaveCount(1)
  // The badge carries the explanation; the page has no amber banner.
  await expect(
    page.locator('.library-badge', { hasText: 'Sample data · Ready to try' }),
  ).toHaveAttribute(
    'title',
    /Runs on sample data so you can try it live in Chat/,
  )
  await expect(page.locator('.library-progress')).toHaveCount(0)
  await expect(readiness.filter({ hasText: /in progress/i })).toHaveCount(0)

  await page.getByRole('button', { name: 'Try it in Chat' }).click()
  const pill = page.locator('.progress-pill')
  await expect(pill).toHaveText('Sample data · Ready to try')
  await expect(pill).toHaveAttribute(
    'title',
    /Runs on sample data so you can try it live in Chat/,
  )
  await expect(readiness.filter({ hasText: /in progress/i })).toHaveCount(0)
})

test('a library preview offers to create that agent and opens Create with it chosen', async ({
  page,
}) => {
  const state = await openLibrary(page, { libraryPreview: true })
  await openAgent(page, support.label)
  await page.getByRole('button', { name: 'Try it in Chat' }).click()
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
    page.getByRole('heading', { name: 'Create an agent', exact: true }),
  ).toBeVisible()
  await expect(
    page.locator('.creation-template[aria-pressed="true"]'),
  ).toContainText(support.label)
  await expect(
    page.getByRole('textbox', { name: 'What should the agent help with?' }),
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
  await openAgent(page, support.label)
  await page.getByRole('button', { name: 'Try it in Chat' }).click()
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
    page.getByRole('heading', { name: 'Create an agent', exact: true }),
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
    page.getByRole('heading', { name: 'Create an agent', exact: true }),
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
  await workspaceNav(page)
    .getByRole('button', { name: /^Agents/ })
    .click()
  await openAgent(page, support.label)
  await page.getByRole('button', { name: 'Try it in Chat' }).click()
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

test('with library previews on, the finance guided demo runs as a library preview', async ({
  page,
}) => {
  const finance = demoScenarios.find((item) => item.id === 'finance-control')!
  const state = await openLibrary(page, {
    libraryPreview: true,
    hash: '#demos',
  })
  await page
    .getByRole('navigation', { name: 'Demo scenarios' })
    .getByRole('button', { name: /Finance & contract control/ })
    .click()
  const note = page.locator('.demo-execution-note')
  await expect(note).toContainText(
    `Uses the ${finance.templateLabel} library preview.`,
  )
  await expect(note).toContainText('Preview chats are not saved.')
  await expect(
    page.getByRole('button', { name: `Choose ${finance.templateLabel}` }),
  ).toHaveCount(0)
  await page.getByRole('button', { name: 'Load sample input' }).click()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue(finance.input)
  await expect(page.locator('.agent-picker')).toContainText(
    finance.templateLabel,
  )
  expect(state.chat).toEqual([])
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.chat.length).toBe(1)
  expect(state.chat[0]).toMatchObject({
    agent_id: 'library-finance-contract-control',
    input: finance.input,
  })
})

test('without library previews, the finance guided demo still offers to create the agent', async ({
  page,
}) => {
  const finance = demoScenarios.find((item) => item.id === 'finance-control')!
  const state = await openLibrary(page, { hash: '#demos' })
  await page
    .getByRole('navigation', { name: 'Demo scenarios' })
    .getByRole('button', { name: /Finance & contract control/ })
    .click()
  await expect(
    page.getByRole('button', { name: `Choose ${finance.templateLabel}` }),
  ).toBeVisible()
  await expect(
    page.getByRole('button', { name: 'Load sample input' }),
  ).toHaveCount(0)
  expect(state.chat).toEqual([])
})
