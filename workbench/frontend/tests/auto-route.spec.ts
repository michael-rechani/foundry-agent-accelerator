import { type Page, expect, test } from '@playwright/test'
import { docsScreenshot, registry } from './fixtures'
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
    targets: ['finance-contract-control', 'document-intake'],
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
  // Explicit flagship agents stay available unchanged.
  await expect(
    dialog.getByRole('button', { name: /^Support escalation triage\s+Triage/ }),
  ).toBeVisible()
  await expect(
    dialog.getByRole('button', { name: /Finance & contract control/ }),
  ).toBeVisible()
  await expect(
    dialog.getByRole('button', { name: /Document & form extraction/ }),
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
      'event: status\ndata: {"phase":"routed","agent_id":"finance-contract-control","agent_label":"Finance & contract control","fallback":false,"elapsed_ms":37}\n\n',
    )
  })
  await expect(page.locator('.chat-waiting')).toContainText(
    'Routed directly to Finance & contract control',
  )

  await page.evaluate(() => {
    window.__autoSse!.push(
      'event: delta\ndata: {"text":"Section 2 is missing the signed budget."}\n\n',
    )
  })
  const live = page.locator('.assistant-message.is-streaming')
  await expect(live).toBeVisible()
  await expect(live.locator('.routing-pill')).toHaveText(
    'Routed directly to Finance & contract control',
  )

  await page.evaluate(() => {
    const done = {
      request_id: 'auto-req-1',
      status: 'completed',
      agent: 'finance-contract-control-agent',
      text: 'Section 2 is missing the signed budget.',
      receipts: [],
      elapsed_ms: 410,
      routing: {
        mode: 'auto',
        target_agent_id: 'finance-contract-control',
        target_label: 'Finance & contract control',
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
    'Routed directly to Finance & contract control',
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
      agent: 'customer-support-escalation-agent',
      text: 'Combined escalation and triage review complete.',
      receipts: [],
      elapsed_ms: 580,
      routing: {
        mode: 'auto',
        target_agent_id: 'customer-support-escalation',
        target_label: 'Support escalation triage',
        fallback: true,
        triage_ms: 64,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"auto-req-2"}\n\n' +
        'event: status\ndata: {"phase":"routed","agent_id":"customer-support-escalation","agent_label":"Support escalation triage","fallback":true,"elapsed_ms":64}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  })
  const fallbackPill = page
    .locator('.assistant-message')
    .last()
    .locator('.routing-pill')
  await expect(fallbackPill).toHaveText(
    'Handed off to Support escalation triage',
  )
  await expect(fallbackPill).toHaveClass(/is-fallback/)

  // 2) Switch to explicit specialist: sends explicit agent_id and renders no routing pill.
  dialog = await openAgentPicker(page)
  await dialog
    .getByRole('button', { name: /Finance & contract control/ })
    .click()
  await page
    .getByRole('dialog', { name: 'Switch to Finance & contract control?' })
    .getByRole('button', { name: 'Switch agent' })
    .click()

  await page.getByRole('textbox', { name: 'Message' }).fill('Check INV-99')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('finance-contract-control')
  await page.evaluate(() => {
    const done = {
      request_id: 'explicit-req-1',
      status: 'completed',
      agent: 'finance-contract-control-agent',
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

test('captures Streamlined Auto-Route docs screenshots in light and dark themes', async ({
  page,
}, testInfo) => {
  await installControlledAutoSse(page)
  await openWorkspace(page, { config: autoConfig })

  const dialog = await openAgentPicker(page)
  await dialog.getByRole('button', { name: /Auto-route/ }).click()
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Auto-route',
  )

  // Turn 1: Fast direct specialist dispatch (skips coordinator hop).
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill(
      'Can you check Meridian invoice INV-DEMO-9042 ($16,450) against MSA-DEMO-310 before I pay?',
    )
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('auto')

  const directAnswer = [
    '- **Hold payment — $2,950 over:** $1,500 rate overrun ($225 vs $200/hr), $850 onboarding fee, $600 total gap.',
    '- **Term traps:** Net 15 and 12-month auto-renewal need Controller, Procurement, and Legal sign-off. Want a hold note?',
  ].join('\n')

  await page.evaluate((text) => {
    const done = {
      request_id: 'docs-auto-1',
      status: 'completed',
      agent: 'finance-contract-control-agent',
      text,
      receipts: [
        {
          call_id: 'call-msa-1',
          tool: 'lookup_vendor_contract',
          agent: 'finance-contract-control-agent',
          status: 'completed',
          verified: true,
        },
        {
          call_id: 'call-mat-1',
          tool: 'lookup_approval_matrix',
          agent: 'finance-contract-control-agent',
          status: 'completed',
          verified: true,
        },
        {
          call_id: 'call-math-1',
          tool: 'calculate_control_math',
          agent: 'finance-contract-control-agent',
          status: 'completed',
          verified: true,
        },
      ],
      elapsed_ms: 480,
      routing: {
        mode: 'auto',
        target_agent_id: 'finance-contract-control',
        target_label: 'Finance & contract control',
        fallback: false,
        triage_ms: 42,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"docs-auto-1"}\n\n' +
        'event: status\ndata: {"phase":"routed","agent_id":"finance-contract-control","agent_label":"Finance & contract control","fallback":false,"elapsed_ms":42}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  }, directAnswer)

  await expect(page.locator('.routing-pill').first()).toHaveText(
    'Routed directly to Finance & contract control',
  )

  // Turn 2: Multi-specialist request falls back seamlessly to default triage mode.
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill(
      'Priya Nair at Northwind says ERP export stalled at 02:00 UTC (SUP-DEMO-8841) — SLA and $750 credit?',
    )
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('auto')

  const coordinatorAnswer = [
    '- **Two clocks (09:30 UTC):** **7h 30m** (02:00) vs **6h 00m** (03:30 alert) — wait on engineering logs & SEV-1/2 for an ETA.',
    '- **Approvals:** **$750** exceeds the $500 Support Lead cap (**VP Customer Success**); renewal risk goes to CSM **Dana Brooks**. Want an unsent customer update and handoff note?',
  ].join('\n')

  await page.evaluate((text) => {
    const done = {
      request_id: 'docs-auto-2',
      status: 'completed',
      agent: 'customer-support-escalation-agent',
      text,
      receipts: [
        {
          call_id: 'call-acct-1',
          tool: 'lookup_support_account',
          agent: 'customer-support-escalation-agent',
          status: 'completed',
          verified: true,
        },
        {
          call_id: 'call-pol-1',
          tool: 'lookup_escalation_policy',
          agent: 'customer-support-escalation-agent',
          status: 'completed',
          verified: true,
        },
        {
          call_id: 'call-sla-1',
          tool: 'calculate_sla_elapsed',
          agent: 'customer-support-escalation-agent',
          status: 'completed',
          verified: true,
        },
      ],
      elapsed_ms: 610,
      routing: {
        mode: 'auto',
        target_agent_id: 'customer-support-escalation',
        target_label: 'Support escalation triage',
        fallback: true,
        triage_ms: 58,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"docs-auto-2"}\n\n' +
        'event: status\ndata: {"phase":"routed","agent_id":"customer-support-escalation","agent_label":"Support escalation triage","fallback":true,"elapsed_ms":58}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  }, coordinatorAnswer)

  const pills = page.locator('.routing-pill')
  await expect(pills).toHaveCount(2)
  await expect(pills.nth(1)).toHaveText(
    'Handed off to Support escalation triage',
  )
  await expect(page.locator('.user-message').first()).toBeInViewport({
    ratio: 1,
  })
  await expect(pills.nth(0)).toBeInViewport({ ratio: 1 })
  await expect(pills.nth(1)).toBeInViewport({ ratio: 1 })

  await docsScreenshot(page, testInfo, 'auto-route.png')
  await page.emulateMedia({ colorScheme: 'dark' })
  await docsScreenshot(page, testInfo, 'auto-route-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })
})
