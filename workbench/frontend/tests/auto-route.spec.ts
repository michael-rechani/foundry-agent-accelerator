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

async function openAutoRouteWorkspace(page: Page) {
  await openWorkspace(page, { config: autoConfig, startup: true })
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Auto-route',
  )
}

test('shows Auto-route in the agent picker with plain-language copy alongside explicit specialists', async ({
  page,
}) => {
  await openAutoRouteWorkspace(page)

  const dialog = await openAgentPicker(page)
  const autoButton = dialog.getByRole('button', { name: /Auto-route/ })
  await expect(autoButton).toBeVisible()
  await expect(autoButton).toContainText(
    'Picks the best specialist for your question automatically.',
  )
  // Explicit flagship agents stay available unchanged.
  await expect(
    dialog.getByRole('button', {
      name: /^Customer Support\s+Triages customer issues/,
    }),
  ).toBeVisible()
  await expect(
    dialog.getByRole('button', { name: /Finance & Billing/ }),
  ).toBeVisible()
  await expect(
    dialog.getByRole('button', { name: /Document Assistant/ }),
  ).toBeVisible()

  await autoButton.click()
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Auto-route',
  )
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    }),
  ).toBeVisible()
})

test('shows Auto-route starter chips for available targets and fills the composer without auto-sending', async ({
  page,
}) => {
  const fullState = await openWorkspace(page, {
    config: {
      agents: registry,
      auto_route: {
        enabled: true,
        id: 'auto',
        label: 'Auto-route',
        targets: registry.map((item) => item.id),
      },
    },
    startup: true,
  })
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Auto-route',
  )

  const starters = page.getByRole('group', {
    name: 'Quick prompts for automatic routing',
  })
  await expect(starters).toBeVisible()
  await expect(starters.getByRole('button')).toHaveCount(3)

  const crossTeam = starters.getByRole('button', {
    name: 'Cross-team: outage + billing',
  })
  await expect(crossTeam).toBeVisible()
  await expect(
    starters.getByRole('button', { name: 'Check a bulk order quote' }),
  ).toBeVisible()
  await expect(
    starters.getByRole('button', { name: 'Summarize a vendor memo' }),
  ).toBeVisible()

  await crossTeam.click()
  const composer = page.getByRole('textbox', { name: 'Message' })
  await expect(composer).toBeFocused()
  await expect(composer).toHaveValue(/Northwind Logistics/)
  await expect(composer).toHaveValue(/STMT-4418/)
  await expect(crossTeam).toHaveAttribute('aria-pressed', 'true')
  expect(fullState.requests).toHaveLength(0)

  // Typing steps the starter row aside; clearing the draft brings it back.
  await composer.fill('Checking one account first')
  await expect(starters).toHaveCount(0)
  await composer.fill('')
  await expect(starters).toBeVisible()
})

test('filters Auto-route starter chips to specialists present in the target catalog', async ({
  page,
}) => {
  await openAutoRouteWorkspace(page)
  const starters = page.getByRole('group', {
    name: 'Quick prompts for automatic routing',
  })
  await expect(starters).toBeVisible()
  await expect(starters.getByRole('button')).toHaveCount(1)
  await expect(
    starters.getByRole('button', { name: 'Summarize a vendor memo' }),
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
  await openAutoRouteWorkspace(page)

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
    'Finding the right specialist…',
  )

  await page.evaluate(() => {
    window.__autoSse!.push(
      'event: status\ndata: {"phase":"routed","agent_id":"finance-contract-control","agent_label":"Finance & Billing","fallback":false,"elapsed_ms":37}\n\n',
    )
  })
  await expect(page.locator('.chat-waiting')).toContainText(
    'Routing to Finance & Billing…',
  )

  await page.evaluate(() => {
    window.__autoSse!.push(
      'event: delta\ndata: {"text":"Section 2 is missing the signed budget."}\n\n',
    )
  })
  const live = page.locator('.assistant-message.is-streaming')
  await expect(live).toBeVisible()
  await expect(live.locator('.routing-pill')).toHaveText(
    'Routing to Finance & Billing…',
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
        target_label: 'Finance & Billing',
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
    'Routed to Finance & Billing',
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
  await openAutoRouteWorkspace(page)

  // 1) Fallback Auto-route turn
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
        target_label: 'Customer Support',
        fallback: true,
        triage_ms: 64,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"auto-req-2"}\n\n' +
        'event: status\ndata: {"phase":"routed","agent_id":"customer-support-escalation","agent_label":"Customer Support","fallback":true,"elapsed_ms":64}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  })
  const fallbackPill = page
    .locator('.assistant-message')
    .last()
    .locator('.routing-pill')
  await expect(fallbackPill).toHaveText('Fallback: Customer Support')
  await expect(fallbackPill).toHaveClass(/is-fallback/)
  await expect(fallbackPill).toHaveAttribute(
    'title',
    /fell back to Customer Support.*instead of a confident specialist match/,
  )

  // 2) Switch to explicit specialist: sends explicit agent_id and renders no routing pill.
  const dialog = await openAgentPicker(page)
  await dialog.getByRole('button', { name: /Finance & Billing/ }).click()
  await page
    .getByRole('dialog', { name: 'Switch to Finance & Billing?' })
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

test('landing hero headline is never clipped on 1432x776 or 1280x720 laptop viewports', async ({
  page,
}) => {
  await openAutoRouteWorkspace(page)

  for (const viewport of [
    { width: 1432, height: 776 },
    { width: 1280, height: 720 },
  ]) {
    await page.setViewportSize(viewport)

    const heading = page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    })
    const conversationView = page.locator('.conversation-view.is-empty')
    const topbar = page.locator('.chat-topbar')
    const composer = page.getByRole('textbox', { name: 'Message' })

    await expect(heading).toBeVisible()
    await expect(composer).toBeVisible()
    await expect(composer).toHaveAttribute('placeholder', /purchasing question/)
    await expect(page.locator('.showcase-tile')).toHaveCount(4)

    const [headingBox, viewBox, topbarBox, composerBox] = await Promise.all([
      heading.boundingBox(),
      conversationView.boundingBox(),
      topbar.boundingBox(),
      composer.boundingBox(),
    ])
    expect(headingBox).not.toBeNull()
    expect(viewBox).not.toBeNull()
    expect(topbarBox).not.toBeNull()
    expect(composerBox).not.toBeNull()

    // Full hero heading sits cleanly below the top bar and inside the conversation viewport
    expect(headingBox!.y).toBeGreaterThanOrEqual(
      topbarBox!.y + topbarBox!.height,
    )
    expect(headingBox!.y).toBeGreaterThanOrEqual(viewBox!.y)
    expect(composerBox!.y + composerBox!.height).toBeLessThanOrEqual(
      viewport.height,
    )
  }
})

test('clarify turns offer clickable specialist chips and multi turns format coordinated tool receipts cleanly', async ({
  page,
}) => {
  await installControlledAutoSse(page)
  await openWorkspace(page, {
    config: {
      agents: registry,
      auto_route: {
        enabled: true,
        id: 'auto',
        label: 'Auto-route',
        targets: registry.map((item) => item.id),
      },
    },
    startup: true,
  })
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Auto-route',
  )

  // 1) Clarify turn yields clickable specialist follow-up chips
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Can we just chat first?')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('auto')
  await page.evaluate(() => {
    const done = {
      request_id: 'auto-clarify-1',
      status: 'completed',
      agent: 'auto',
      text: 'Of course — happy to help you get oriented! Pick whichever specialist fits what you have in mind.',
      receipts: [],
      elapsed_ms: 140,
      usage: { input_tokens: 180, output_tokens: 45, total_tokens: 225 },
      model_observation: {
        model: 'model-router',
        status: 'reported',
        input_tokens: 180,
        output_tokens: 45,
        total_tokens: 225,
      },
      routing: {
        mode: 'auto',
        action: 'clarify',
        target_agent_id: 'auto',
        target_label: 'Clarification needed',
        fallback: false,
        triage_ms: 140,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"auto-clarify-1"}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  })

  const clarifyTurn = page.locator('.assistant-message').last()
  await expect(clarifyTurn).toContainText('happy to help you get oriented')
  const followUps = clarifyTurn.locator('.follow-up')
  await expect(followUps).toHaveCount(4)
  await expect(followUps.nth(0)).toHaveText('Customer Support')
  await expect(followUps.nth(1)).toHaveText('Finance & Billing')

  // Clicking a specialist chip sends its starter prompt in one tap
  await followUps.nth(1).click()
  const financeStarter = registry.find(
    (item) => item.id === 'finance-contract-control',
  )!.prompts[0].text
  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.input ?? null))
    .toBe(financeStarter)

  // Complete that one-tap turn as a coordinated multi-specialist reply to verify multi trace labels
  await page.evaluate(() => {
    const done = {
      request_id: 'auto-multi-1',
      status: 'completed',
      agent: 'multi',
      text: '### Customer Support\n\nEscalate within 2 hours.\n\n### Finance & Billing\n\nInvoice is $250 over.',
      receipts: [
        {
          tool: 'lookup_escalation_policy',
          agent: 'customer-support-escalation-agent',
          call_id: 'c1',
        },
        {
          tool: 'check_invoice_math',
          agent: 'finance-contract-control-agent',
          call_id: 'c2',
        },
      ],
      elapsed_ms: 820,
      routing: {
        mode: 'auto',
        action: 'multi',
        target_agent_id: 'customer-support-escalation',
        target_label: 'Customer Support + Finance & Billing',
        target_agent_ids: [
          'customer-support-escalation',
          'finance-contract-control',
        ],
        target_labels: ['Customer Support', 'Finance & Billing'],
        fallback: false,
        triage_ms: 95,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"auto-multi-1"}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  })

  const multiTurn = page.locator('.assistant-message').last()
  await expect(multiTurn.locator('.routing-pill')).toHaveText(
    'Coordinated: Customer Support + Finance & Billing',
  )
  await expect(multiTurn.locator('.asked-chip')).toHaveCount(0)

  const stepsToggle = multiTurn.locator('details.answer-details > summary')
  await expect(stepsToggle).toContainText(
    'Coordinated 2 specialists and used 2 lookups',
  )
  await stepsToggle.click()
  const steps = multiTurn.locator('ol[aria-label="How I got this"] li')
  await expect(steps).toHaveCount(3)
  await expect(steps.nth(0)).toContainText(
    'Customer Support · Checked escalation policy',
  )
  await expect(steps.nth(1)).toContainText(
    'Finance & Billing · Reviewed invoice math',
  )
  await expect(multiTurn.locator('.answer-steps')).not.toContainText(
    'Asked Customer Support',
  )
})

test('compact 681x761 empty chat keeps .conversation-layout unclipped when clicking a lower starter pill', async ({
  page,
}) => {
  await page.setViewportSize({ width: 681, height: 761 })
  await openWorkspace(page, {
    config: {
      agents: registry,
      auto_route: {
        enabled: true,
        id: 'auto',
        label: 'Auto-route',
        targets: registry.map((item) => item.id),
      },
    },
    startup: true,
  })

  const starters = page.getByRole('group', {
    name: 'Quick prompts for automatic routing',
  })
  const lowerStarter = starters.getByRole('button', {
    name: 'Summarize a vendor memo',
  })
  await expect(lowerStarter).toBeVisible()

  const measureLayout = () =>
    page.evaluate(() => {
      const layout = document.querySelector<HTMLElement>('.conversation-layout')
      const view = document.querySelector<HTMLElement>(
        '.conversation-view.is-empty',
      )
      return {
        layoutScrollTop: layout?.scrollTop ?? -1,
        layoutScrollHeight: layout?.scrollHeight ?? -1,
        layoutClientHeight: layout?.clientHeight ?? -1,
        viewTop: view?.getBoundingClientRect().top ?? -1,
        viewBottom: view?.getBoundingClientRect().bottom ?? -1,
      }
    })

  const before = await measureLayout()
  expect(before.layoutScrollTop).toBe(0)
  expect(before.layoutScrollHeight).toBeLessThanOrEqual(
    before.layoutClientHeight + 1,
  )

  await lowerStarter.click()
  const composer = page.getByRole('textbox', { name: 'Message' })
  await expect(composer).toBeFocused()
  await expect(composer).toHaveValue(/Harborline Data Services/)

  const after = await measureLayout()
  expect(after.layoutScrollTop).toBe(0)
  expect(after.layoutScrollHeight).toBeLessThanOrEqual(
    after.layoutClientHeight + 1,
  )
  expect(Math.abs(after.viewTop - before.viewTop)).toBeLessThanOrEqual(1)
  expect(Math.abs(after.viewBottom - before.viewBottom)).toBeLessThanOrEqual(1)
})

test('captures Streamlined Auto-Route docs screenshots in light and dark themes', async ({
  page,
}, testInfo) => {
  await installControlledAutoSse(page)
  await openAutoRouteWorkspace(page)

  // Turn 1: Fast direct specialist dispatch (skips coordinator hop).
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill(
      'Can you check Riverside Community Center statement #STMT-4418 ($6,400) against ACCT-BILL-501 first?',
    )
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('auto')

  const directAnswer = [
    '- **Hold adjustment — $1,400 over:** $1,500 vs $1,200/mo (+$900), $250 fee, $250 math gap.',
    '- **Term traps:** Net 15 & auto-renewal need Controller, Billing/Procurement & Legal.',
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
        target_label: 'Finance & Billing',
        fallback: false,
        triage_ms: 42,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"docs-auto-1"}\n\n' +
        'event: status\ndata: {"phase":"routed","agent_id":"finance-contract-control","agent_label":"Finance & Billing","fallback":false,"elapsed_ms":42}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  }, directAnswer)

  await expect(page.locator('.routing-pill').first()).toHaveText(
    'Routed to Finance & Billing',
  )

  // Turn 2: Multi-specialist request falls back seamlessly to default triage mode.
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill(
      'Priya at Northwind: ERP stalled at 02:00 UTC (SUP-DEMO-8841) — SLA & $750 credit?',
    )
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.agent_id ?? null))
    .toBe('auto')

  const coordinatorAnswer = [
    '- **Two clocks:** **7h 30m** vs **6h 00m** — hold any ETA until engineering checks logs.',
    '- **Routing:** **$750** needs **VP Customer Success** (over $500); loop in CSM **Dana Brooks**.',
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
        target_label: 'Customer Support',
        fallback: true,
        triage_ms: 58,
      },
    }
    window.__autoSse!.push(
      'event: start\ndata: {"request_id":"docs-auto-2"}\n\n' +
        'event: status\ndata: {"phase":"routed","agent_id":"customer-support-escalation","agent_label":"Customer Support","fallback":true,"elapsed_ms":58}\n\n' +
        `event: done\ndata: ${JSON.stringify(done)}\n\n`,
    )
    window.__autoSse!.close()
  }, coordinatorAnswer)

  const pills = page.locator('.routing-pill')
  await expect(pills).toHaveCount(2)
  await expect(pills.nth(1)).toHaveText('Fallback: Customer Support')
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
