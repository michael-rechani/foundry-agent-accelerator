import { expect, test } from '@playwright/test'
import { docsScreenshot, guidedReview, registry } from './fixtures'
import { catalog, scorecards } from './helpers/catalog'
import { foundryPortal, labConfig } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import { openDetails, openWorkspace, send } from './helpers/chat-lab'
import { hoodSwitch, waitForLab } from './helpers/navigation'

test('shared privacy notice is visible before sending or saving', async ({
  page,
}, testInfo) => {
  await openWorkspace(page)
  const notice = page.locator('#chat-privacy')
  await expect(notice).toBeVisible()
  await expect(notice).toBeInViewport({ ratio: 1 })
  await expect(notice).toHaveText('Saved chats are shared in this Lab')
  const editor = page.getByRole('textbox', { name: 'Message' })
  await expect(editor).toHaveAttribute('aria-describedby', /chat-privacy/)
  await expect(editor).toHaveAccessibleDescription(
    /Saved chats are shared in this Lab/,
  )
  await expect(notice).not.toContainText(/sample data/i)
  await expect(editor).not.toHaveAccessibleDescription(/Anyone with Lab access/)
  await expect(page.locator('.composer-privacy details')).not.toHaveAttribute(
    'open',
    '',
  )
  await expect(
    page.getByRole('button', { name: 'Save to shared history' }),
  ).toHaveCount(0)
  await page.screenshot({
    path: testInfo.outputPath('chat-privacy-mocked-apis.png'),
    fullPage: true,
    animations: 'disabled',
  })
  await send(page)
  await expect(
    page.getByRole('button', { name: 'Save to shared history' }),
  ).toHaveAttribute('aria-describedby', 'chat-privacy')
})

test('preview chat does not promise shared persistence', async ({ page }) => {
  await openWorkspace(page, { preview: true, startup: true })
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    }),
  ).toBeVisible()
  await expect(page.locator('#chat-privacy')).toHaveCount(0)
})

test('composer says that Enter sends and Shift+Enter adds a line', async ({
  page,
}) => {
  await openWorkspace(page)
  await expect(page.locator('#composer-hint')).toHaveText(
    'Enter sends. Shift+Enter adds a new line.',
  )
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveAttribute(
    'aria-describedby',
    /composer-hint/,
  )
})

test('local preview does not claim that Enter sends', async ({ page }) => {
  await openWorkspace(page, { preview: true, startup: true })
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    }),
  ).toBeVisible()
  await expect(page.locator('#composer-hint')).toHaveCount(0)
})

test('local preview offers Copy prompt instead of a Send that cannot work', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const state = await openWorkspace(page, { preview: true, startup: true })
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    }),
  ).toBeVisible()
  const box = page.getByRole('textbox', { name: 'Message' })
  const copy = page.getByRole('button', { name: 'Copy prompt' })
  await expect(page.getByRole('button', { name: 'Send message' })).toHaveCount(
    0,
  )
  await expect(page.locator('.composer-preview-note')).toContainText(
    'Local preview makes no model calls',
  )
  await expect(copy).toBeDisabled()
  await box.fill('Synthetic request')
  await expect(copy).toBeEnabled()
  await box.press('Enter')
  await copy.click()
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toContain('Synthetic request')
  await expect(page.locator('.user-message')).toHaveCount(0)
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(state.requests).toHaveLength(0)
})

test('storage-disabled chat does not promise shared persistence', async ({
  page,
}) => {
  await openWorkspace(page, { config: { history_enabled: false } })
  await expect(page.locator('#chat-privacy')).toBeVisible()
  await expect(page.locator('#chat-privacy')).not.toContainText('Saving shares')
})

test('chat starts with focused controls and preserves drafts when choosing an agent', async ({
  page,
}) => {
  const state = await openWorkspace(page)
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    }),
  ).toBeVisible()
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Customer Support',
  )
  await expect(
    page.getByText('Foundry Agent Lab', { exact: true }),
  ).toHaveCount(1)
  await expect(page.locator('body')).not.toContainText(
    /A LITTLE CONTEXT|Evidence-grounded\. Human-reviewed\.|CURRENT CONVERSATION/,
  )
  await expect(
    page.locator('.conversation-heading, .composer-footnote'),
  ).toHaveCount(0)
  await expect(page.locator('#context-budget')).toHaveCount(0)
  await expect(page.getByText('Not saved', { exact: true })).toHaveCount(0)

  await page
    .getByRole('button', { name: 'Check against a checklist', exact: true })
    .click()
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await expect(editor).toHaveValue('Synthetic configured starter')
  await expect(editor).toBeFocused()
  await expect(page.getByText('Not saved', { exact: true })).toHaveCount(0)
  await expect(page.locator('#context-budget')).toHaveCount(0)

  await page
    .getByRole('banner')
    .getByTitle('Change agent', { exact: true })
    .click()
  const switcher = page.getByRole('dialog', { name: 'Choose an agent' })
  await expect(switcher).toBeVisible()
  await expect(
    switcher.getByRole('button', { name: /Customer Support/ }),
  ).toHaveAttribute('aria-current', 'true')
  await page.keyboard.press('Escape')
  await expect(switcher).toHaveCount(0)
  await expect(editor).toHaveValue('Synthetic configured starter')
  await editor.fill('')
  await expect(page.locator('#context-budget')).toHaveCount(0)
  await expect(page.getByText('Not saved', { exact: true })).toHaveCount(0)
  expect(state.requests).toHaveLength(0)
})

test('default helper explains its job and offers example tasks without auto-sending', async ({
  page,
}, testInfo) => {
  const state = await openWorkspace(page, {
    config: {
      agents: registry,
      default_agent: guidedReview.id,
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
      },
    },
  })
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Customer Support',
  )
  await expect(page.locator('.chat-welcome')).not.toContainText(
    'You are using an existing agent, not creating one',
  )
  await expect(
    page.getByRole('region', { name: 'Available agents' }),
  ).toContainText(guidedReview.description)
  await page.locator('.agent-about > summary').click()
  const infoPanel = page.getByRole('complementary', {
    name: 'Selected agent guide',
  })
  await expect(infoPanel.locator('.agent-guide')).toContainText(
    guidedReview.guidance!.input,
  )
  await expect(infoPanel.locator('.agent-guide')).toContainText(
    guidedReview.guidance!.output,
  )
  await page.locator('.agent-about > summary').click()
  const starterButtons = page.locator('.prompt-options button')
  await expect(starterButtons).toHaveText(
    guidedReview.prompts.map((prompt) => prompt.label),
  )
  await expect(starterButtons.nth(0)).toHaveAttribute(
    'title',
    'Northwind Logistics sent an urgent email about ticket #8841.',
  )
  await expect(starterButtons.nth(1)).toHaveAttribute(
    'title',
    'A customer emailed upset that their order is 3 days late and wants a $150 refund plus overnight shipping.',
  )
  await expect(starterButtons.nth(2)).toHaveAttribute(
    'title',
    'Harborview Supply asked for a $300 credit on ticket #8845.',
  )
  await expect(page.locator('#chat-privacy')).toBeInViewport({ ratio: 1 })
  await expect(
    page.getByRole('region', { name: 'Describe the job' }),
  ).toHaveCount(0)
  await docsScreenshot(page, testInfo, 'demo-starters.png')
  await page.emulateMedia({ colorScheme: 'dark' })
  await docsScreenshot(page, testInfo, 'demo-starters-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  for (const prompt of guidedReview.prompts) {
    await page.getByRole('button', { name: prompt.label, exact: true }).click()
    await expect(editor).toHaveValue(prompt.text)
    await expect(editor).toBeFocused()
    // The start screen stays at its top, and the example is selected so typing replaces it.
    await expect
      .poll(() =>
        page.locator('main.conversation-view').evaluate((el) => el.scrollTop),
      )
      .toBe(0)
    await expect
      .poll(() =>
        editor.evaluate(
          (el: HTMLTextAreaElement) => el.selectionEnd - el.selectionStart,
        ),
      )
      .toBe(prompt.text.length)
    expect(state.requests).toHaveLength(0)
    // The cards stay, with the chosen one marked, so another can replace it
    // while the message box still holds the unedited example.
    await expect(page.locator('.prompt-options button')).toHaveCount(
      guidedReview.prompts.length,
    )
    await expect(
      page.getByRole('button', { name: prompt.label, exact: true }),
    ).toHaveAttribute('aria-pressed', 'true')
  }
  const proposal = guidedReview.prompts[2]
  await page.getByRole('button', { name: proposal.label, exact: true }).click()
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(
    page.getByRole('button', { name: 'Save to shared history' }),
  ).toBeEnabled()
  expect(state.requests).toEqual([
    {
      agent_id: 'customer-support-escalation',
      input: proposal.text,
      history: [],
      thread: expect.stringMatching(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      ),
    },
  ])
  await openDetails(page)
  await page.locator('.receipt-details > summary').click()
  await expect(
    page.getByText('Verified receipt', { exact: true }),
  ).toBeVisible()
  await expect(page.locator('.receipt')).toContainText('lookup_support_account')
  await expect(page.locator('.receipt')).toContainText(
    'customer-support-escalation-agent',
  )
})

test('layout, text contrast and reduced motion', async ({ page }, testInfo) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await openWorkspace(page)
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.evaluate(() => document.fonts.ready)
  const geometry = await page.evaluate(() => ({
    overflow: document.documentElement.scrollWidth > innerWidth,
    editor: document
      .querySelector('textarea')!
      .getBoundingClientRect()
      .toJSON(),
    height: innerHeight,
    width: innerWidth,
    animations: document
      .getAnimations()
      .filter((animation) => animation.playState === 'running').length,
  }))
  expect(geometry.overflow).toBeFalsy()
  expect(geometry.editor.bottom).toBeLessThanOrEqual(geometry.height)
  expect(geometry.editor.right).toBeLessThanOrEqual(geometry.width)
  expect(geometry.animations).toBe(0)
  const contrast = await page
    .locator('.composer-toolbar > span')
    .evaluate((element) => {
      const channels = getComputedStyle(element)
        .color.match(/[\d.]+/g)!
        .slice(0, 3)
        .map(Number)
        .map((value) => {
          const normalized = value / 255
          return normalized <= 0.04045
            ? normalized / 12.92
            : ((normalized + 0.055) / 1.055) ** 2.4
        })
      return (
        1.05 /
        (channels[0] * 0.2126 +
          channels[1] * 0.7152 +
          channels[2] * 0.0722 +
          0.05)
      )
    })
  expect(contrast).toBeGreaterThanOrEqual(4.5)
  expect(errors).toEqual([])
  await page.screenshot({ path: testInfo.outputPath('workspace.png') })
})

test('composer grows within viewport bounds and shrinks again', async ({
  page,
}, testInfo) => {
  await openWorkspace(page)
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  const initial = (await editor.boundingBox())!
  await editor.fill('Synthetic evidence line\n'.repeat(25))
  const grown = (await editor.boundingBox())!
  expect(grown.height).toBeGreaterThan(initial.height)
  expect(grown.height).toBeLessThanOrEqual(240)
  expect(grown.y + grown.height).toBeLessThan(page.viewportSize()!.height)
  await expect(
    page.getByRole('button', { name: 'Send message' }),
  ).toBeInViewport()
  await page.screenshot({ path: testInfo.outputPath('expanded-composer.png') })
  await editor.fill('Short draft')
  expect((await editor.boundingBox())!.height).toBeLessThan(grown.height)
})

test('Try example confirms before replacing a typed draft on the already-selected agent', async ({
  page,
}) => {
  await openWorkspace(page)
  const editor = page.getByRole('textbox', { name: 'Message', exact: true })
  await editor.fill('My unsent custom question')
  await page
    .locator('.showcase-tile')
    .first()
    .getByRole('button', { name: 'Try example' })
    .click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await expect(dialog).toBeHidden()
  await expect(editor).toHaveValue('My unsent custom question')
})

test('shows honest template scorecard, Foundry proof without Developer tools, and hides template scorecards on custom agents', async ({
  page,
}) => {
  const customAgent = {
    ...guidedReview,
    id: 'created-custom-1',
    agent: 'custom-support-agent',
    label: 'Custom Support Bot',
    summary: 'User-created custom agent derived from Customer Support.',
  }
  const config = labConfig({
    agents: [
      {
        ...guidedReview,
        id: 'customer-support-escalation',
        agent: 'customer-support-escalation-agent',
        label: 'Customer Support',
      },
      customAgent,
    ],
    default_agent: 'customer-support-escalation',
    foundry_portal: foundryPortal,
    history_enabled: false,
  })
  const createdRecord = {
    id: customAgent.id,
    name: customAgent.label,
    foundry_name: customAgent.agent,
    foundry_version: '1',
    template_id: 'customer-support-escalation',
    template_label: 'Customer Support',
    model: 'gpt-5.4-mini',
    instructions: 'Custom instructions.',
    created_at: '2026-11-06T00:00:00Z',
    agent: customAgent,
  }
  await mockApi(page, ({ path, respond }) => {
    if (path === '/api/config') return respond(config)
    if (path === '/api/agent-templates') return respond(catalog)
    if (path === '/api/agent-scorecards') return respond(scorecards)
    if (path === '/api/agents') return respond({ items: [createdRecord] })
    if (path === '/api/reviews')
      return respond({
        request_id: 'req-proof-1',
        status: 'completed',
        agent: 'customer-support-escalation-agent',
        text: 'Reviewed the fictional support escalation.',
        elapsed_ms: 1400,
        receipts: [
          {
            tool: 'lookup_support_account',
            call_id: 'call-proof-1',
            verified: true,
            agent: 'customer-support-escalation-agent',
            output: 'Enterprise Premier',
          },
        ],
      })
    return respond({ error: 'not_found' }, 404)
  })
  await page.goto('/#chat')
  await waitForLab(page)
  await hoodSwitch(page).uncheck()

  // Built-in agent shows honest template test attribution & Foundry traces without Developer tools.
  await page.locator('.agent-about > summary').click()
  const about = page.locator('.agent-info-panel')
  await expect(about).toContainText('Template test:')
  await expect(about).toContainText('sample checks passed')
  await expect(
    about.getByRole('link', { name: /See traces in Foundry/ }),
  ).toBeVisible()
  await page.locator('.agent-about > summary').click()

  // Sending a turn displays Microsoft Foundry runtime proof & trace link without Developer tools.
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Test fictional account escalation')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toContainText(
    'Reviewed the fictional support escalation.',
  )
  await page.locator('.answer-details > summary').click()
  const proof = page.locator('.answer-foundry-proof')
  await expect(proof).toBeVisible()
  await expect(proof).toContainText('Ran on Microsoft Foundry')
  await expect(proof).toContainText('customer-support-escalation-agent')
  await expect(
    proof.getByRole('link', { name: /See this agent's traces in Foundry/ }),
  ).toBeVisible()

  // Switching to a custom created agent must NOT display the base template's scorecard.
  await page.locator('.agent-picker').click()
  await page
    .getByRole('dialog', { name: 'Choose an agent' })
    .getByRole('button', { name: /Custom Support Bot/ })
    .click()
  await page.getByRole('button', { name: 'Switch agent' }).click()
  await page.locator('.agent-about > summary').click()
  await expect(about).not.toContainText('Template test:')
})
