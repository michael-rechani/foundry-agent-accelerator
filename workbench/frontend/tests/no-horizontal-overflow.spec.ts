import { expect, test, type Page } from '@playwright/test'
import { registry } from './fixtures'
import { openWorkspace, send } from './helpers/chat-lab'
import { labConfig, modeFor } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'
import { waitForLab } from './helpers/navigation'
import { fixtureTrends } from './helpers/trends-api'

// Real scrollbars, so a sliver of sideways overflow shows up as it does for a user.
test.use({
  timezoneId: 'UTC',
  launchOptions: { ignoreDefaultArgs: ['--hide-scrollbars'] },
})

const WIDTHS = [1000, 1440]

// Every scroll container on the page must fit, not only the document.
async function sidewaysOverflow(page: Page) {
  return page.evaluate(() => {
    const root = document.scrollingElement
    const over = (selector: string) =>
      [...document.querySelectorAll(selector)]
        .filter((el) => el.scrollWidth > el.clientWidth)
        .map((el) => el.className || el.tagName)
    return {
      root: root ? root.scrollWidth - root.clientWidth : -1,
      views: over('.secondary-view, .conversation-view, .conversation-stream'),
    }
  })
}

async function expectNoSidewaysScroll(page: Page) {
  await expect
    .poll(() => sidewaysOverflow(page))
    .toEqual({ root: 0, views: [] })
}

const autoConfig = {
  agents: registry,
  auto_route: {
    enabled: true,
    id: 'auto',
    label: 'Auto-route',
    targets: ['finance-contract-control', 'document-intake'],
  },
}

test.describe('no sideways scroll', () => {
  for (const width of WIDTHS) {
    test(`Chat, Agent library and Troubleshoot at ${width}px`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 })
      await openWorkspace(page, {
        config: autoConfig,
        usage: { input_tokens: 1000, output_tokens: 500, total_tokens: 1500 },
        elapsedMs: 1000,
        answer:
          'Result.\n\n```python\nprint("a very long line of code that should scroll inside the block and never widen the page " * 4)\n```',
      })
      await expectNoSidewaysScroll(page)
      await send(page)
      await expectNoSidewaysScroll(page)

      await page.goto('/#library')
      await expect(
        page.getByRole('heading', { name: 'Browse agents' }),
      ).toBeVisible()
      await expectNoSidewaysScroll(page)

      await page.goto('/#architecture')
      await expect(
        page.getByRole('heading', {
          level: 1,
          name: 'Live Troubleshooting Map',
        }),
      ).toBeVisible()
      await expectNoSidewaysScroll(page)

      await page.goto('/#voice')
      await expect(
        page.getByRole('heading', { name: 'Voice Call Practice' }),
      ).toBeVisible()
      await expectNoSidewaysScroll(page)
    })

    test(`Evaluate > Trends at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      const config = labConfig({
        mode: modeFor(false),
        history_enabled: false,
      })
      await mockApi(page, async ({ path, respond }) => {
        if (path === '/api/config') return respond(config)
        if (path === '/api/evaluate/trends') return respond(fixtureTrends())
        if (path === '/api/experiments') return respond({ reports: [] })
        return respond({ error: 'unexpected_test_request' }, 404)
      })
      await page.goto('/#trends')
      await waitForLab(page)
      await expect(page.locator('.ev-tile').first()).toBeVisible()
      await expectNoSidewaysScroll(page)
    })

    test(`Performance & pricing at ${width}px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await openWorkspace(page, {
        config: autoConfig,
        usage: { input_tokens: 1000, output_tokens: 500, total_tokens: 1500 },
        elapsedMs: 1000,
        answer: 'Result.',
      })
      const heading = page.getByRole('heading', {
        level: 1,
        name: 'Performance & pricing',
      })
      await page.goto('/#performance')
      await expect(heading).toBeVisible()
      await expect(
        page.getByRole('button', { name: /Chat/ }).last(),
      ).toBeVisible()
      await expectNoSidewaysScroll(page)

      await page.goto('/#chat')
      await send(page)
      await page.goto('/#performance')
      await expect(heading).toBeVisible()
      await expectNoSidewaysScroll(page)
    })
  }
})
