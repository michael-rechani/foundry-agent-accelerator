import { expect, test } from '@playwright/test'
import { guidedReview, registry } from './fixtures'
import { openWorkspace, send } from './helpers/chat-lab'
import {
  buildNav,
  openAgentLibrary,
  openChat,
  openLiveMap,
  openSection,
  landingActions,
  workspaceNav,
} from './helpers/navigation'

for (const width of [1000, 1440]) {
  test.describe(`desktop controls at ${width}px`, () => {
    test.use({ viewport: { width, height: 900 } })

    test('appearance keyboard choices and Escape preserve the current chat', async ({
      page,
    }) => {
      const state = await openWorkspace(page)
      const editor = page.getByRole('textbox', {
        name: 'Message',
        exact: true,
      })
      await editor.fill('Fictional draft kept while changing appearance')
      const control = page.getByTitle('Appearance', { exact: true })
      const panel = page.getByRole('complementary', {
        name: 'Appearance settings',
      })

      await control.focus()
      await page.keyboard.press('Enter')
      await expect(panel).toBeInViewport()
      await page.keyboard.press('Tab')
      await expect(panel.getByRole('radio', { name: 'System' })).toBeFocused()
      await page.keyboard.press('ArrowRight')
      await expect(panel.getByRole('radio', { name: 'Light' })).toBeChecked()
      await page.keyboard.press('Tab')
      await expect(panel.getByRole('radio', { name: 'Foundry' })).toBeFocused()
      await page.keyboard.press('ArrowRight')
      await expect(panel.getByRole('radio', { name: 'Orchid' })).toBeChecked()
      await page.keyboard.press('Tab')
      await expect(panel.getByRole('radio', { name: 'Classic' })).toBeFocused()
      await page.keyboard.press('ArrowRight')
      await expect(panel.getByRole('radio', { name: 'Aurora' })).toBeChecked()
      await page.keyboard.press('Escape')
      await expect(panel).toBeHidden()
      await expect(control).toBeFocused()
      await expect(editor).toHaveValue(
        'Fictional draft kept while changing appearance',
      )
      await expect(page.locator('.agent-picker')).toContainText(
        guidedReview.label,
      )
      await expect(page).toHaveURL(/#chat$/)
      await page.keyboard.press('Tab')
      await expect(control).not.toBeFocused()
      expect(state.requests).toEqual([])
    })

    test('Presenter can be entered and exited with the keyboard without resetting chat', async ({
      page,
    }) => {
      const state = await openWorkspace(page)
      await send(page, 'Fictional prompt before presenting')
      const editor = page.getByRole('textbox', {
        name: 'Message',
        exact: true,
      })
      await editor.fill('Fictional follow-up kept while presenting')
      const presenter = page.getByRole('button', { name: 'Presenter view' })
      const app = page.locator('.chat-app')

      await presenter.focus()
      await page.keyboard.press('Enter')
      await expect(presenter).toHaveAttribute('aria-pressed', 'true')
      await expect(app).toHaveClass(/\bpresenter-view\b/)
      await expect(presenter).toBeFocused()
      await page.keyboard.press('Space')
      await expect(presenter).toHaveAttribute('aria-pressed', 'false')
      await expect(app).not.toHaveClass(/\bpresenter-view\b/)
      await expect(presenter).toBeFocused()
      await expect(page.locator('.assistant-message')).toHaveCount(1)
      await expect(page.locator('.assistant-message')).toContainText(
        'Section 1 is missing a budget.',
      )
      await expect(editor).toHaveValue(
        'Fictional follow-up kept while presenting',
      )
      await expect(page.locator('.agent-picker')).toContainText(
        guidedReview.label,
      )
      expect(state.requests).toHaveLength(1)
    })

    test('Customize cancellation restores focus and library round-trips keep the loaded design', async ({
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
      const editor = page.getByRole('textbox', {
        name: 'Message',
        exact: true,
      })
      await editor.fill('Fictional draft before customizing')
      await landingActions(page)
        .getByRole('button', { name: 'Design an agent' })
        .click()
      await editor.fill('An existing design to protect')
      const customize = page.getByRole('button', {
        name: 'Customize Finance & Billing in the designer',
      })
      const dialog = page.getByRole('dialog', {
        name: 'Customize Finance & Billing in the designer?',
      })
      await openAgentLibrary(page)
      await customize.focus()
      await page.keyboard.press('Enter')
      await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
      await page.keyboard.press('Tab')
      await expect(
        dialog.getByRole('button', { name: 'Customize agent' }),
      ).toBeFocused()
      await page.keyboard.press('Shift+Tab')
      await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused()
      await page.keyboard.press('Escape')
      await expect(dialog).toHaveCount(0)
      await expect(customize).toBeFocused()
      await openChat(page)
      await expect(editor).toHaveValue('Fictional draft before customizing')
      await expect(page.locator('.agent-picker')).toContainText(
        registry[0].label,
      )

      await openAgentLibrary(page)
      await customize.focus()
      await page.keyboard.press('Enter')
      await dialog.getByRole('button', { name: 'Customize agent' }).click()
      await expect(page).toHaveURL(/#build$/)
      await expect(editor).toBeFocused()
      const canvas = page.getByRole('complementary', {
        name: 'Live agent canvas',
      })
      await expect(canvas).toContainText(
        'finance-contract-control.foundry-agent.json',
      )
      await editor.fill('Fictional design changes not sent')
      await buildNav(page)
        .getByRole('button', { name: 'Browse', exact: true })
        .click()
      await expect(
        page.getByRole('heading', { level: 1, name: 'Browse agents' }),
      ).toBeVisible()
      await page
        .getByRole('main')
        .getByRole('button', { name: 'New agent', exact: true })
        .click()
      await expect(canvas).toContainText(
        'finance-contract-control.foundry-agent.json',
      )
      await expect(editor).toHaveValue('Fictional design changes not sent')
      expect(state.requests).toEqual([])
    })

    test('Run live check disables duplicate activation, recovers after failure, and keeps the chat draft', async ({
      page,
    }) => {
      const state = await openWorkspace(page, {
        health: {
          body: {
            status: 'ready',
            foundry: 'ready',
            cosmos: 'ready',
            mcp: 'ready',
          },
        },
      })
      const editor = page.getByRole('textbox', {
        name: 'Message',
        exact: true,
      })
      await editor.fill('Fictional draft kept during dependency checks')
      let refreshes = 0
      let release: () => void = () => {
        throw new Error('The mocked live check has not started')
      }
      await page.route(
        '**/api/health/dependencies?refresh=1',
        async (route) => {
          refreshes++
          expect(route.request().headers()['x-workbench-request']).toBe('1')
          if (refreshes === 1) {
            await new Promise<void>((resolve) => {
              release = resolve
            })
            await route.fulfill({ status: 503, json: { error: 'unavailable' } })
            return
          }
          await route.fulfill({
            json: {
              status: 'ready',
              foundry: 'ready',
              cosmos: 'ready',
              mcp: 'ready',
              probed_live: true,
            },
          })
        },
      )
      await openLiveMap(page)
      const toolbar = page.getByRole('toolbar', {
        name: 'Troubleshooting actions',
      })
      const run = toolbar.getByRole('button', {
        name: 'Run live check',
        exact: true,
      })
      const health = page.locator('.arch-live-bar')
      await expect(health).toHaveAttribute('data-health', 'healthy')
      expect(state.healthRequests).toBe(1)
      await run.focus()
      await page.keyboard.press('Enter')
      const checking = toolbar.getByRole('button', {
        name: 'Checking...',
        exact: true,
      })
      await expect(checking).toBeDisabled()
      await page.keyboard.press('Enter')
      expect(refreshes).toBe(1)
      release()
      await expect(run).toBeEnabled()
      await expect(health).toHaveAttribute('data-health', 'error')
      await run.focus()
      await page.keyboard.press('Enter')
      await expect(health).toHaveAttribute('data-health', 'healthy')
      await expect(run).toBeEnabled()
      expect(refreshes).toBe(2)
      await openSection(page, 'Chat')
      await workspaceNav(page)
        .getByRole('button', { name: 'Conversation', exact: true })
        .click()
      await expect(editor).toHaveValue(
        'Fictional draft kept during dependency checks',
      )
      expect(state.requests).toEqual([])
    })
  })
}
