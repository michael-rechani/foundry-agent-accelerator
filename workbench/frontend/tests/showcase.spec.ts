import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { guidedReview, registry, screenshot } from './fixtures'
import { catalog } from './helpers/catalog'
import { openWorkspace } from './helpers/chat-lab'
import { creationCapability, labConfig } from './helpers/lab-config'
import { expectFitsViewport } from './helpers/layout'
import { mockApi } from './helpers/mock-api'
import { demoScenarios } from '../src/demo-scenarios'

test('loading a demo preserves unsaved work until confirmed and never auto-sends', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await editor.fill('Keep my existing draft')
  const confirm = page.getByRole('dialog', {
    name: 'Open this example in a new chat?',
  })
  await page
    .locator('.showcase-tile')
    .first()
    .getByRole('button', { name: 'Try example' })
    .click()
  await expect(confirm).toContainText('Your unsaved draft will be cleared.')
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(confirm).toHaveCount(0)
  await expect(editor).toHaveValue('Keep my existing draft')

  await page
    .locator('.showcase-tile')
    .first()
    .getByRole('button', { name: 'Try example' })
    .click()
  await confirm.getByRole('button', { name: 'Open example' }).click()
  await expect(editor).toHaveValue(demoScenarios[0].input)
  await expect(page.locator('.demo-run-guide')).toContainText(
    'Expected findings, not a live result',
  )
  expect(state.requests).toEqual([])
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.requests.length).toBe(1)
  expect(state.requests[0]).toEqual({
    agent_id: guidedReview.id,
    input: demoScenarios[0].input,
    history: [],
    thread: expect.stringMatching(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    ),
  })
})

test('demo test path loads prompts without sending and keeps pass marks in the tab', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  const scenario = demoScenarios[0]
  await page
    .locator('.showcase-tile')
    .first()
    .getByRole('button', { name: 'Try example' })
    .click()
  const guide = page.locator('.demo-run-guide')
  await guide.locator('summary').click()
  const total = scenario.steps.reduce(
    (sum, step) => sum + step.expect.length,
    0,
  )
  const summary = guide.locator('.demo-check-summary')
  await expect(summary).toHaveText(`0 of ${total} checks passed`)

  // Loading a step only fills the message box.
  const box = page.getByRole('textbox', { name: 'Message', exact: true })
  await guide.getByRole('button', { name: /Load step 2:/ }).click()
  await expect(box).toHaveValue(scenario.steps[1].prompt)
  await expect(guide).toBeVisible()
  expect(state.requests).toEqual([])

  await guide
    .getByRole('checkbox', { name: scenario.steps[0].expect[0] })
    .check()
  await guide
    .getByRole('checkbox', { name: scenario.steps[1].expect[0] })
    .check()
  await expect(summary).toHaveText(`2 of ${total} checks passed`)

  // Export carries the marks; starting fresh clears them.
  const downloadPromise = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export conversation' }).click()
  const download = await downloadPromise
  const payload = JSON.parse(await readFile((await download.path())!, 'utf8'))
  expect(payload.demo.summary).toBe(`2 of ${total} checks passed`)
  expect(
    payload.demo.checks.filter((c: { passed: boolean }) => c.passed),
  ).toHaveLength(2)
  await guide
    .getByRole('button', { name: 'Start fresh with this example' })
    .click()
  const confirm = page.locator('dialog.confirm-dialog')
  if (await confirm.count()) {
    await confirm.getByRole('button', { name: 'Open example' }).click()
  }
  await expect(summary).toHaveText(`0 of ${total} checks passed`)
  expect(state.requests).toEqual([])
})

test('presenter controls keep sharing details accessible', async ({
  page,
}, testInfo) => {
  const state = await openWorkspace(page)
  await page
    .locator('.showcase-tile')
    .first()
    .getByRole('button', { name: 'Try example' })
    .click()
  const presenter = page.getByRole('button', { name: 'Presenter view' })
  await presenter.click()
  await expect(presenter).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.chat-app')).toHaveClass(/presenter-view/)
  await expect(page.locator('.demo-run-guide')).toHaveAttribute('open', '')
  await expect(
    page.getByRole('button', { name: 'Start fresh with this example' }),
  ).toBeVisible()
  await page.getByText('Privacy & billing').click()
  await expect(
    page
      .locator('.composer-privacy')
      .getByText('Anyone with access to this Lab can'),
  ).toBeVisible()
  await page.getByText('Privacy & billing').click()
  await screenshot(page, testInfo, 'presenter-view.png')
  // The example is untouched, so starting it again asks nothing.
  await page
    .getByRole('button', { name: 'Start fresh with this example' })
    .click()
  await expect(page.locator('dialog.confirm-dialog')).toHaveCount(0)
  expect(state.requests).toEqual([])
  await presenter.click()
  await expect(presenter).toHaveAttribute('aria-pressed', 'false')
})

test('bundled fictional inputs stay aligned with the downloadable demo sources', async () => {
  for (const [id, filename] of [
    ['support-escalation', 'customer-support-escalation'],
    ['finance-control', 'finance-contract-control'],
    ['form-extraction', 'document-intake'],
    ['purchasing-orders', 'purchasing-order-assistant'],
  ]) {
    const source = await readFile(
      new URL(`../../../docs/demo-inputs/${filename}.txt`, import.meta.url),
      'utf8',
    )
    expect(demoScenarios.find((item) => item.id === id)!.input).toBe(
      source.replaceAll('\r\n', '\n').trim(),
    )
  }
})

test('flagship Customize opens Build your own with the Live Agent Canvas preloaded and sends nothing', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    config: {
      agents: registry,
      default_agent: registry[0].id,
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
      },
    },
  })

  await expect(page.locator('.showcase-tile')).toHaveCount(4)
  for (const agent of registry) {
    await expect(
      page.getByRole('button', {
        name: `Customize ${agent.label} in Build your own`,
      }),
    ).toBeVisible()
  }

  // Typing a draft triggers confirmation before leaving to Build your own.
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await editor.fill('Unsent draft before customizing')
  await page
    .getByRole('button', {
      name: 'Customize Finance & Billing in Build your own',
    })
    .click()
  const dialog = page.getByRole('dialog', {
    name: 'Customize Finance & Billing in Build your own?',
  })
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page).toHaveURL(/#chat$|^[^#]*\/$/)
  await expect(editor).toHaveValue('Unsent draft before customizing')

  // Confirming switches to #build with the Live Agent Canvas preloaded and composer empty.
  await page
    .getByRole('button', {
      name: 'Customize Finance & Billing in Build your own',
    })
    .click()
  await dialog.getByRole('button', { name: 'Customize agent' }).click()

  await expect(page).toHaveURL(/#build$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Remix Finance & Billing' }),
  ).toBeVisible()
  await expect(editor).toHaveValue('')
  await expect(
    page.getByRole('group', { name: 'Quick remix ideas' }),
  ).toBeVisible()

  const canvas = page.getByRole('complementary', { name: 'Live agent canvas' })
  await expect(canvas).toBeVisible()
  await expect(canvas).toContainText(
    'finance-contract-control.foundry-agent.json',
  )
  await expect(
    canvas.getByRole('region', { name: 'Agent spec' }),
  ).toContainText('Finance & Billing')
  expect(state.requests).toEqual([])
  await expectFitsViewport(page)
})

test('flagship Customize falls back to Create agent when designer is off', async ({
  page,
}) => {
  // Fallback: library_preview disabled, agent_creation enabled -> opens #create with template preselected.
  const chatRequests: unknown[] = []
  const fallbackConfig = labConfig({
    agents: registry,
    default_agent: registry[0].id,
    history_enabled: true,
    library_preview: {
      enabled: false,
      reason: 'not_configured',
      agent: 'lab-library-preview',
    },
    agent_creation: creationCapability(),
  })
  await mockApi(page, ({ request, path, respond }) => {
    if (path === '/api/config') return respond(fallbackConfig)
    if (path === '/api/health/dependencies')
      return respond({ status: 'ready', foundry: 'ready', cosmos: 'ready' })
    if (path === '/api/agent-templates') return respond(catalog)
    if (path === '/api/agents') return respond({ items: [], limit: 5 })
    if (path === '/api/conversations')
      return respond({ items: [], cursor: null })
    if (path === '/api/review-runs') return respond({ items: [], cursor: null })
    if (path === '/api/chat' && request.method() === 'POST') {
      chatRequests.push(request.postDataJSON())
      return respond({ error: 'unexpected_chat_request' }, 500)
    }
    return respond({ error: 'unexpected_test_request' }, 404)
  })
  await page.goto('/#chat')
  await expect(page.locator('.showcase-tile')).toHaveCount(4)

  await page
    .getByRole('button', {
      name: 'Customize Document Assistant in Build your own',
    })
    .click()
  await expect(page).toHaveURL(/#create$/)
  await expect(
    page
      .getByRole('region', { name: 'Starting templates' })
      .getByRole('button', { name: /Document Assistant/ }),
  ).toHaveAttribute('aria-pressed', 'true')
  expect(chatRequests).toEqual([])
})

test('flagship Customize is hidden when neither designer nor agent creation is enabled', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: {
      agents: registry,
      default_agent: registry[0].id,
      library_preview: {
        enabled: false,
        reason: 'not_configured',
        agent: 'lab-library-preview',
      },
    },
  })
  await expect(page.locator('.showcase-tile')).toHaveCount(4)
  await expect(page.locator('.showcase-action-customize')).toHaveCount(0)
})
