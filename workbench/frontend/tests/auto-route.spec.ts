import { type Page, expect, test } from '@playwright/test'
import { registry } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'

declare global {
  interface Window {
    __autoSse?: {
      body: Record<string, unknown>
      push: (chunk: string) => void
      close: () => void
    }
  }
}

const autoConfig = {
  agents: registry,
  auto_route: {
    enabled: true,
    id: 'auto',
    label: 'Auto-route',
    targets: ['application-review', 'case-review'],
  },
}

async function installControlledAutoSse(page: Page) {
  await page.addInitScript(() => {
    const originalFetch = window.fetch.bind(window)
    window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/api/reviews') && init?.method === 'POST') {
        const parsedBody =
          typeof init.body === 'string'
            ? (JSON.parse(init.body) as Record<string, unknown>)
            : {}
        const encoder = new TextEncoder()
        let controllerRef: ReadableStreamDefaultController<Uint8Array> | null =
          null
        window.__autoSse = {
          body: parsedBody,
          push(chunk: string) {
            controllerRef?.enqueue(encoder.encode(chunk))
          },
          close() {
            controllerRef?.close()
          },
        }
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controllerRef = controller
          },
        })
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: {
              'Content-Type': 'text/event-stream; charset=utf-8',
              'X-Correlation-ID': 'auto-req-1',
            },
          }),
        )
      }
      return originalFetch(input, init)
    }
  })
}

async function openAgentPicker(page: Page) {
  await page.locator('.agent-picker').click()
  return page.getByRole('dialog', { name: 'Choose an agent' })
}

test('shows Auto-route in the agent picker with plain-language copy alongside explicit specialists', async ({
  page,
}) => {
  await openWorkspace(page, { config: autoConfig })

  const dialog = await openAgentPicker(page)
  const autoButton = dialog.getByRole('button', { name: /Auto-route/ })
  await expect(autoButton).toBeVisible()
  await expect(autoButton).toContainText(
    'Automatically sends your request straight to the right specialist without an extra coordinator hop.',
  )
  // Explicit coordinator and specialists stay available unchanged.
  await expect(
    dialog.getByRole('button', { name: /^Checklist and case helper\s+Check/ }),
  ).toBeVisible()
  await expect(
    dialog.getByRole('button', { name: /Checklist reviewer/ }),
  ).toBeVisible()
  await expect(
    dialog.getByRole('button', { name: /Case notes summarizer/ }),
  ).toBeVisible()

  await autoButton.click()
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Auto-route',
  )
  await expect(
    page.getByRole('heading', { name: 'Auto-route', exact: true }),
  ).toBeVisible()
})

test('hides Auto-route from the agent picker when disabled', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: {
      agents: registry,
      auto_route: {
        enabled: false,
        id: 'auto',
        label: 'Auto-route',
        targets: [],
      },
    },
  })

  const dialog = await openAgentPicker(page)
  await expect(dialog.getByRole('button', { name: /Auto-route/ })).toHaveCount(
    0,
  )
})

test('streams live routing status and displays a routing pill on completed Auto-route turns', async ({
  page,
}) => {
  await installControlledAutoSse(page)
  await openWorkspace(page, { config: autoConfig })

  const dialog = await openAgentPicker(page)
  await dialog.getByRole('button', { name: /Auto-route/ }).click()

  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Check APP-42 against the checklist.')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('auto')
  const sentBody = await page.evaluate(() => window.__autoSse?.body)
  expect(sentBody).not.toHaveProperty('model')

  await page.evaluate(() => {
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"auto-req-1"}\n\n' +
        'event: status\ndata: {"phase":"routing","detail":"Choosing the best specialist..."}\n\n',
    )
  })
  await expect(page.locator('.chat-waiting')).toContainText(
    'Choosing the right specialist…',
  )

  await page.evaluate(() => {
    window.__autoSse!.push(
      'event: status\ndata: {"phase":"routed","agent_id":"application-review","agent_label":"Checklist reviewer","fallback":false,"elapsed_ms":37}\n\n',
    )
  })
  await expect(page.locator('.chat-waiting')).toContainText(
    'Routed directly to Checklist reviewer',
  )

  await page.evaluate(() => {
    window.__autoSse!.push(
      'event: delta\ndata: {"text":"Section 2 is missing the signed budget."}\n\n',
    )
  })
  const live = page.locator('.assistant-message.is-streaming')
  await expect(live).toBeVisible()
  await expect(live.locator('.routing-pill')).toHaveText(
    'Routed directly to Checklist reviewer',
  )

  await page.evaluate(() => {
    const done = {
      request_id: 'auto-req-1',
      status: 'completed',
      agent: 'application-review-agent',
      text: 'Section 2 is missing the signed budget.',
      receipts: [],
      elapsed_ms: 410,
      routing: {
        mode: 'auto',
        target_agent_id: 'application-review',
        target_label: 'Checklist reviewer',
        fallback: false,
        triage_ms: 37,
      },
    }
    window.__autoSse!.push(`event: done\ndata: ${JSON.stringify(done)}\n\n`)
    window.__autoSse!.close()
  })

  await expect(live).toHaveCount(0)
  const finalized = page.locator('.assistant-message').last()
  await expect(finalized.locator('.routing-pill')).toHaveText(
    'Routed directly to Checklist reviewer',
  )
  await expect(finalized).toContainText(
    'Section 2 is missing the signed budget.',
  )
  await expect(finalized).not.toContainText('model-router')
})

test('shows fallback handoff pill and keeps explicit specialist turns free of routing metadata', async ({
  page,
}) => {
  await installControlledAutoSse(page)
  await openWorkspace(page, { config: autoConfig })

  // 1) Fallback Auto-route turn
  let dialog = await openAgentPicker(page)
  await dialog.getByRole('button', { name: /Auto-route/ }).click()
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Check the application and summarize the case notes together.')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('auto')
  await page.evaluate(() => {
    const done = {
      request_id: 'auto-req-2',
      status: 'completed',
      agent: 'customer-review-coordinator',
      text: 'Combined checklist and case notes review complete.',
      receipts: [],
      elapsed_ms: 580,
      routing: {
        mode: 'auto',
        target_agent_id: 'customer-review',
        target_label: 'Checklist and case helper',
        fallback: true,
        triage_ms: 64,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"auto-req-2"}\n\n' +
        'event: status\ndata: {"phase":"routed","agent_id":"customer-review","agent_label":"Checklist and case helper","fallback":true,"elapsed_ms":64}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  })
  const fallbackPill = page
    .locator('.assistant-message')
    .last()
    .locator('.routing-pill')
  await expect(fallbackPill).toHaveText(
    'Handed off to Checklist and case helper',
  )
  await expect(fallbackPill).toHaveClass(/is-fallback/)

  // 2) Switch to explicit specialist: sends explicit agent_id and renders no routing pill.
  dialog = await openAgentPicker(page)
  await dialog.getByRole('button', { name: /Checklist reviewer/ }).click()
  await page
    .getByRole('dialog', { name: 'Switch to Checklist reviewer?' })
    .getByRole('button', { name: 'Switch agent' })
    .click()

  await page.getByRole('textbox', { name: 'Message' }).fill('Check APP-99')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('application-review')
  await page.evaluate(() => {
    const done = {
      request_id: 'explicit-req-1',
      status: 'completed',
      agent: 'application-review-agent',
      text: 'Direct specialist reply.',
      receipts: [],
      elapsed_ms: 210,
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"explicit-req-1"}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  })

  const explicitTurn = page.locator('.assistant-message').last()
  await expect(explicitTurn).toContainText('Direct specialist reply.')
  await expect(explicitTurn.locator('.routing-pill')).toHaveCount(0)
})
