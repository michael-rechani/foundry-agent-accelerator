import { type Page, expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { guidedReview, registry, screenshot } from './fixtures'
import { catalog } from './helpers/catalog'
import { openWorkspace, send } from './helpers/chat-lab'
import { creationCapability, labConfig } from './helpers/lab-config'
import { expectFitsViewport } from './helpers/layout'
import { mockApi } from './helpers/mock-api'
import {
  landingActions,
  openAgentLibrary,
  openChat,
  revealAgentActions,
  tryExampleWithAgent,
} from './helpers/navigation'
import { demoScenarios } from '../src/demo-scenarios'

const customizeButton = (page: Page, label: string) =>
  page.getByRole('button', { name: `Customize ${label} in the designer` })

test('desktop entry puts the editable prompt first, with sample and import entries after it', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1432, height: 776 })
  const state = await openWorkspace(page, {
    config: { agents: registry, default_agent: registry[0].id },
  })
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await expect(editor).toBeInViewport({ ratio: 1 })
  await expect(page.locator('.prompt-options')).toBeInViewport({ ratio: 1 })
  await expect(landingActions(page)).toBeInViewport({ ratio: 1 })
  // The chat page lists no agent cards; agents live in the Agent library.
  await expect(page.locator('.showcase-tile')).toHaveCount(0)
  await expect(page.locator('.try-showcase')).toHaveCount(0)
  const beforeEntries = await editor.evaluate((node, selector) => {
    const entries = document.querySelector(selector)!
    return Boolean(
      node.compareDocumentPosition(entries) & Node.DOCUMENT_POSITION_FOLLOWING,
    )
  }, '.landing-actions')
  expect(beforeEntries).toBe(true)
  await editor.focus()
  await page.keyboard.type('Review this fictional request.')
  await expect(editor).toBeFocused()
  await expect(editor).toHaveValue('Review this fictional request.')
  await page.setViewportSize({ width: 1000, height: 776 })
  await expect(editor).toBeInViewport({ ratio: 1 })
  expect(
    await page
      .locator('.conversation-view')
      .evaluate((node) => node.scrollWidth <= node.clientWidth),
  ).toBe(true)
  expect(state.requests).toEqual([])
})

test('Choose agent opens the Agent library, which lists every agent', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    config: { agents: registry, default_agent: registry[0].id },
  })
  const tile = landingActions(page).getByRole('button', {
    name: 'Choose agent',
  })
  await expect(tile).toBeVisible()
  await tile.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/#library$/)
  await expect(
    page.getByRole('heading', { level: 1, name: 'Browse agents' }),
  ).toBeVisible()
  await expect(page.locator('.library-row')).toHaveCount(registry.length)
  for (const item of registry) {
    await expect(
      page.getByRole('button', { name: new RegExp(`Chat with ${item.label}`) }),
    ).toBeVisible()
  }
  expect(state.requests).toEqual([])
})

test('an agent without a bundled example keeps Chat as its primary action', async ({
  page,
}) => {
  const agent = {
    ...guidedReview,
    id: 'catalog-agent-without-example',
    label: 'Catalog specialist',
  }
  const state = await openWorkspace(page, {
    config: { agents: [agent], default_agent: agent.id },
  })
  await openAgentLibrary(page)
  const row = page.locator('.library-row')
  await expect(row.locator('.try-card-action-primary')).toHaveText('Chat')
  await expect(row.getByRole('button', { name: /Try an example/ })).toHaveCount(
    0,
  )
  await row
    .getByRole('button', { name: 'Chat with Catalog specialist' })
    .click()
  await expect(page).toHaveURL(/#chat$/)
  expect(state.requests).toEqual([])
})

test('after the first turn the start entries step aside and the conversation carries on', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    config: { agents: registry, default_agent: registry[0].id },
  })
  await expect(landingActions(page)).toBeVisible()
  await send(page, 'Review this fictional request.')
  await expect(landingActions(page)).toHaveCount(0)
  await expect(page.locator('.chat-welcome')).toHaveCount(0)
  await expect(page.locator('.user-message')).toHaveCount(1)
  await expect(page.locator('.assistant-message')).toHaveCount(1)
  expect(state.requests).toHaveLength(1)

  // A follow-up still goes to the same agent, with the history so far.
  await send(page, 'And a follow-up.')
  await expect(page.locator('.assistant-message')).toHaveCount(2)
  expect(state.requests).toHaveLength(2)
  expect(state.requests[1]).toMatchObject({
    agent_id: registry[0].id,
    input: 'And a follow-up.',
  })

  // A new chat brings the calm start screen back.
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  await page.getByRole('button', { name: 'Start new chat' }).click()
  await expect(landingActions(page)).toBeVisible()
})

test('loading a demo preserves unsaved work until confirmed and never auto-sends', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await editor.fill('Keep my existing draft')
  const confirm = page.getByRole('dialog', {
    name: 'Open this example in a new chat?',
  })
  await tryExampleWithAgent(page, guidedReview.label)
  await expect(confirm).toContainText('Your unsaved draft will be cleared.')
  await confirm.getByRole('button', { name: 'Cancel' }).click()
  await expect(confirm).toHaveCount(0)
  await openChat(page)
  await expect(editor).toHaveValue('Keep my existing draft')

  await tryExampleWithAgent(page, guidedReview.label)
  await confirm.getByRole('button', { name: 'Open example' }).click()
  await expect(page).toHaveURL(/#chat$|^[^#]*\/$/)
  await expect(editor).toHaveValue(demoScenarios[0].input)
  await expect(page.locator('.demo-run-guide')).toContainText(
    'Expected findings, not a live result',
  )
  const sendMessage = page.getByRole('button', { name: 'Send message' })
  await expect(page.getByText('Live reply · may incur charges')).toBeVisible()
  await expect(sendMessage).toHaveAccessibleDescription(
    'Live reply · may incur charges',
  )
  expect(state.requests).toEqual([])
  await sendMessage.click()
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
  await tryExampleWithAgent(page, guidedReview.label)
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
  await tryExampleWithAgent(page, guidedReview.label)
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

test('library Customize opens the designer with the Live Agent Canvas preloaded and sends nothing', async ({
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

  await openAgentLibrary(page)
  await expect(page.locator('.library-row')).toHaveCount(4)
  for (const agent of registry) {
    await expect(customizeButton(page, agent.label)).toBeVisible()
  }

  // A Chat draft is safe. Only replacing a Design draft needs confirmation.
  await openChat(page)
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await editor.fill('Unsent draft before customizing')
  await landingActions(page)
    .getByRole('button', { name: 'Design an agent' })
    .click()
  await editor.fill('Unsent design before customizing')
  await openAgentLibrary(page)
  await customizeButton(page, 'Finance & Billing').click()
  const dialog = page.getByRole('dialog', {
    name: 'Customize Finance & Billing in the designer?',
  })
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toHaveCount(0)
  await expect(page).toHaveURL(/#library$/)
  await openChat(page)
  await expect(editor).toHaveValue('Unsent draft before customizing')
  await landingActions(page)
    .getByRole('button', { name: 'Resume design' })
    .click()
  await expect(editor).toHaveValue('Unsent design before customizing')

  // Confirming switches to #build with the Live Agent Canvas preloaded and composer empty.
  await openAgentLibrary(page)
  await customizeButton(page, 'Finance & Billing').click()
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
  await openChat(page)
  await expect(editor).toHaveValue('Unsent draft before customizing')
  await expect(canvas).toBeHidden()
})

test('library Customize falls back to Create agent when designer is off', async ({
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
    if (path === '/api/chat' && request.method() === 'POST') {
      chatRequests.push(request.postDataJSON())
      return respond({ error: 'unexpected_chat_request' }, 500)
    }
    return respond({ error: 'unexpected_test_request' }, 404)
  })
  await page.goto('/#chat')
  await expect(landingActions(page)).toBeVisible()
  // Import needs the designer, so only the sample entry is offered.
  await expect(landingActions(page).getByRole('button')).toHaveCount(1)

  await openAgentLibrary(page)
  await customizeButton(page, 'Document Assistant').click()
  await expect(page).toHaveURL(/#create$/)
  await expect(
    page
      .getByRole('region', { name: 'Starting templates' })
      .getByRole('button', { name: /Document Assistant/ }),
  ).toHaveAttribute('aria-pressed', 'true')
  expect(chatRequests).toEqual([])
})

test('library Customize is hidden when neither designer nor agent creation is enabled', async ({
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
  await expect(
    landingActions(page).getByRole('button', { name: /Import an agent/ }),
  ).toHaveCount(0)
  await openAgentLibrary(page)
  await expect(page.locator('.library-row')).toHaveCount(4)
  await expect(page.locator('.try-card-action-remix')).toHaveCount(0)
})

test('library actions keep a clear hierarchy and readable contrast across looks', async ({
  page,
}) => {
  await openWorkspace(page, {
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
  await openAgentLibrary(page)

  const rows = page.locator('.library-row')
  await expect(rows).toHaveCount(4)

  for (const row of await rows.all()) {
    await expect(row.locator('.library-actions > button:visible')).toHaveCount(
      2,
    )
    await expect(row.locator('.library-more summary')).toBeVisible()
    await expect(row.locator('.library-more button:visible')).toHaveCount(0)
    await expect(row.locator('.try-card-action-primary')).toHaveText('Chat')
  }
  const summary = rows.nth(0).locator('.library-more summary')
  await summary.focus()
  await page.keyboard.press('Tab')
  expect(
    await rows.nth(0).evaluate((row) => row.contains(document.activeElement)),
  ).toBe(false)
  await summary.focus()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Tab')
  await expect(
    rows.nth(0).getByRole('button', { name: /^Voice with / }),
  ).toBeFocused()

  const firstActions = rows.nth(0).locator('.library-actions button')
  await expect(firstActions).toHaveText([
    'Chat',
    'Customize',
    'Voice',
    'Load example prompt',
    'Evaluate',
  ])
  await expect(
    rows.nth(0).locator('.library-actions .try-card-action-primary'),
  ).toHaveText('Chat')
  await expect(
    rows.nth(0).locator('.library-actions .try-card-action-example'),
  ).toHaveText('Load example prompt')
  await expect(
    rows.nth(0).locator('.library-actions .try-card-action-remix'),
  ).toHaveText('Customize')
  for (const agent of registry) await revealAgentActions(page, agent.label)

  const looksToCheck: Array<{ look: string; theme: 'light' | 'dark' }> = [
    { look: 'classic', theme: 'light' },
    { look: 'classic', theme: 'dark' },
    { look: 'aurora', theme: 'dark' },
    { look: 'console', theme: 'dark' },
  ]

  await page.emulateMedia({ reducedMotion: 'reduce' })

  for (const { look, theme } of looksToCheck) {
    await page.evaluate(
      async ({ nextLook, nextTheme }) => {
        document.documentElement.dataset.look = nextLook
        document.documentElement.dataset.theme = nextTheme
        await Promise.all(
          document.getAnimations().map((animation) => {
            animation.finish()
            return animation.finished
          }),
        )
      },
      { nextLook: look, nextTheme: theme },
    )
    await expectFitsViewport(page)

    const audit = await page.evaluate(() => {
      type Color = [number, number, number, number]
      const parse = (value: string): Color => {
        const n = value.match(/[\d.]+/g)!.map(Number)
        if (value.startsWith('color(srgb'))
          return [n[0] * 255, n[1] * 255, n[2] * 255, n[3] ?? 1]
        return [n[0], n[1], n[2], n[3] ?? 1]
      }
      const over = (front: Color, back: Color): Color => [
        front[0] * front[3] + back[0] * (1 - front[3]),
        front[1] * front[3] + back[1] * (1 - front[3]),
        front[2] * front[3] + back[2] * (1 - front[3]),
        1,
      ]
      const luminance = ([r, g, b]: Color) => {
        const linear = (v: number) => {
          const u = v / 255
          return u <= 0.04045 ? u / 12.92 : ((u + 0.055) / 1.055) ** 2.4
        }
        return 0.2126 * linear(r) + 0.7152 * linear(g) + 0.0722 * linear(b)
      }
      const ratio = (a: Color, b: Color) => {
        const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
        return (hi + 0.05) / (lo + 0.05)
      }
      const effectiveBackground = (element: Element): Color => {
        const layers: Color[] = []
        let current: Element | null = element
        while (current) {
          const bg = parse(getComputedStyle(current).backgroundColor)
          if (bg[3] > 0) layers.push(bg)
          current = current.parentElement
        }
        return layers.reduceRight<Color>(
          (acc, layer) => over(layer, acc),
          [255, 255, 255, 1],
        )
      }
      const minContrast = (selector: string) =>
        Math.min(
          ...Array.from(document.querySelectorAll(selector)).map((el) => {
            const bg = effectiveBackground(el)
            const fg = over(parse(getComputedStyle(el).color), bg)
            return ratio(fg, bg)
          }),
        )

      const primary = document.querySelector('.try-card-action-primary')!
      const voice = document.querySelector('.try-card-action-voice')!
      const remix = document.querySelector('.try-card-action-remix')!
      return {
        primaryBg: getComputedStyle(primary).backgroundColor,
        voiceBg: getComputedStyle(voice).backgroundColor,
        remixBg: getComputedStyle(remix).backgroundColor,
        primaryContrast: minContrast('.try-card-action-primary'),
        voiceContrast: minContrast('.try-card-action-voice'),
        remixContrast: minContrast('.try-card-action-remix'),
      }
    })

    expect(audit.primaryBg).not.toBe('rgba(0, 0, 0, 0)')
    expect(audit.remixBg).toBe('rgba(0, 0, 0, 0)')
    expect(audit.primaryBg).not.toBe(audit.voiceBg)
    expect(audit.primaryContrast).toBeGreaterThanOrEqual(4.5)
    expect(audit.voiceContrast).toBeGreaterThanOrEqual(4.5)
    expect(audit.remixContrast).toBeGreaterThanOrEqual(4.5)
  }
})
