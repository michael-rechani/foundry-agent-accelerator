import { type Page, expect, test } from '@playwright/test'
import { docsScreenshot, registry } from './fixtures'
import { openWorkspace, send } from './helpers/chat-lab'
import { landingActions } from './helpers/navigation'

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
  return openWorkspace(page, { config: autoConfig })
}

test('the picker preserves a draft and attachment between Auto-Route and an explicit agent before sending', async ({
  page,
}) => {
  const state = await openAutoRouteWorkspace(page)
  const box = page.getByRole('textbox', { name: 'Message' })
  await box.fill('Check this invoice')
  await page.getByLabel('Attach document file').setInputFiles({
    name: 'invoice.json',
    mimeType: 'application/json',
    buffer: Buffer.from('{"invoice":"INV-1"}'),
  })
  const attachment = page.getByRole('button', { name: 'Remove invoice.json' })
  await expect(attachment).toBeVisible()
  for (const label of ['Finance & Billing', 'Auto-Route']) {
    const dialog = await openAgentPicker(page)
    await dialog.getByRole('button', { name: new RegExp(`^${label}`) }).click()
    await expect(page.locator('.agent-picker .agent-name')).toHaveText(label)
    await expect(box).toHaveValue('Check this invoice')
    await expect(attachment).toBeVisible()
  }
  expect(state.requests).toEqual([])
})

test('New chat returns to Auto-Route but reopening saved history honors the explicit agent', async ({
  page,
}) => {
  const state = await openAutoRouteWorkspace(page)
  const dialog = await openAgentPicker(page)
  await dialog.getByRole('button', { name: /Finance & Billing/ }).click()
  await send(page, 'Check invoice INV-1')
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  const recent = page
    .getByRole('list', { name: 'Recent chats' })
    .getByRole('button')
  await expect(recent).toHaveText('Check invoice INV-1')
  await page.getByRole('button', { name: 'New chat', exact: true }).click()
  const selected = page.locator('.agent-picker .agent-name')
  await expect(selected).toHaveText('Auto-Route')
  await expect(page.locator('.chat-welcome h1')).toHaveText('How can I help?')
  await recent.click()
  await expect(selected).toHaveText('Finance & Billing')
  await expect(page.locator('.user-message')).toContainText(
    'Check invoice INV-1',
  )
  expect(state.requests.map((body) => body.agent_id)).toEqual([
    'finance-contract-control',
  ])
})

test('shows Auto-route in the agent picker with plain-language copy alongside explicit specialists', async ({
  page,
}) => {
  await openAutoRouteWorkspace(page)

  const dialog = await openAgentPicker(page)
  const autoButton = dialog.getByRole('button', { name: /Auto-Route/ })
  await expect(autoButton).toBeVisible()
  await expect(autoButton).toContainText(
    'Let the Lab choose one or more agents',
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
    'Auto-Route',
  )
  await expect(page.locator('.chat-welcome h1')).toHaveText('How can I help?')
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveAttribute(
    'placeholder',
    'Ask a question or describe a task...',
  )
})

test('Auto-Route starts with one composer, a mixed example and optional built-in examples', async ({
  page,
}, testInfo) => {
  const targets = ['customer-support-escalation', 'finance-contract-control']
  const state = await openWorkspace(page, {
    config: {
      agents: registry,
      auto_route: { ...autoConfig.auto_route, targets },
      agent_availability: {
        enabled_agent_ids: targets,
        storage_available: true,
        can_manage: false,
        requires_operator_key: false,
      },
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
      },
    },
  })
  const actions = landingActions(page)
  await expect(actions.getByRole('button')).toHaveCount(3)
  await expect(page.locator('.chat-welcome h1')).toHaveText('How can I help?')
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveCount(1)
  await expect(
    page.getByRole('group', { name: 'Example prompts' }),
  ).toHaveCount(0)
  await expect(page.locator('.routing-pill')).toHaveCount(0)
  await docsScreenshot(page, testInfo, 'chat-start.png')
  await page.emulateMedia({ colorScheme: 'dark' })
  await docsScreenshot(page, testInfo, 'chat-start-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })
  const composer = page.getByRole('textbox', { name: 'Message' })
  await expect(page.getByText(/Use example data;/)).toBeHidden()
  await expect(page.getByText(/Typical reply time:/)).toBeHidden()

  await expect(page.locator('.showcase-tile')).toHaveCount(0)
  await expect(
    page.getByRole('region', { name: 'Available agents' }),
  ).toHaveCount(0)
  await expect(page.locator('#chat-billing')).toBeVisible()
  await expect(
    actions.getByRole('button', { name: 'Import an agent' }),
  ).toBeVisible()
  const toggle = actions.getByRole('button', { name: 'Built-in examples' })
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await actions.getByRole('button', { name: 'Try Auto-Route' }).click()
  await expect(composer).toHaveValue(/#8841[\s\S]+STMT-4418/)
  await expect(composer).toBeFocused()
  await composer.fill('Keep my note')
  await toggle.press('Enter')
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  const examples = actions.getByRole('group', {
    name: 'Built-in agent examples',
  })
  await expect(examples.getByRole('button')).toHaveText([
    'Customer Support',
    'Finance & Billing',
  ])
  await docsScreenshot(page, testInfo, 'chat-built-in-examples.png')
  await examples.getByRole('button', { name: 'Finance & Billing' }).click()
  const prompt = registry.find((item) => item.id === targets[1])!.prompts[0]
    .text
  await expect(examples).toBeHidden()
  await expect(composer).toHaveValue(`Keep my note\n\n${prompt}`)
  await expect(composer).toBeFocused()
  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Auto-Route',
  )
  expect(state.requests).toHaveLength(0)
  await composer.press('Enter')
  await expect.poll(() => state.requests.length).toBe(1)
  expect(state.requests[0]).toMatchObject({
    agent_id: 'auto',
    input: `Keep my note\n\n${prompt}`,
  })
  expect(state.requests[0]).not.toHaveProperty('model')
})

test('without Auto-Route a disabled default falls back to the first enabled agent', async ({
  page,
}) => {
  await openWorkspace(page, {
    startup: true,
    config: {
      agents: registry,
      agent_availability: {
        enabled_agent_ids: ['finance-contract-control'],
        storage_available: true,
        can_manage: false,
        requires_operator_key: false,
      },
      auto_route: {
        enabled: false,
        id: 'auto',
        label: 'Auto-route',
        targets: [],
      },
    },
  })

  await expect(page.locator('.agent-picker .agent-name')).toHaveText(
    'Finance & Billing',
  )
  await expect(
    landingActions(page).getByRole('button', { name: 'Choose agent' }),
  ).toBeVisible()
  await expect(
    landingActions(page).getByRole('button', { name: 'Try Auto-Route' }),
  ).toHaveCount(0)
  const dialog = await openAgentPicker(page)
  await expect(dialog.getByRole('button', { name: /Auto-Route/ })).toHaveCount(
    0,
  )
})

test('local Auto-Route preview lets visitors copy examples but never send or test a draft', async ({
  page,
}) => {
  const state = await openWorkspace(page, { config: autoConfig, preview: true })
  await expect(page.locator('.chat-welcome h1')).toHaveText(
    'Explore Auto-Route',
  )
  await landingActions(page)
    .getByRole('button', { name: 'Try Auto-Route' })
    .click()
  await expect(page.getByRole('button', { name: 'Copy prompt' })).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Send message' })).toHaveCount(
    0,
  )
  await page.getByRole('textbox', { name: 'Message' }).press('Enter')
  await landingActions(page)
    .locator('input[type="file"]')
    .setInputFiles({
      name: 'demo.foundry-agent.json',
      mimeType: 'application/json',
      buffer: Buffer.from(
        JSON.stringify({
          name: 'Demo',
          instructions: 'Summarize meeting notes.',
        }),
      ),
    })
  await expect(page.locator('.chat-welcome')).toContainText(
    'Review the draft or copy a prompt',
  )
  await expect(
    page.getByRole('button', {
      name: /Try a message|Test draft|Review & publish/,
    }),
  ).toHaveCount(0)
  expect(state.requests).toEqual([])
})

test('without Design, Auto-Route never attaches an agent definition as chat text', async ({
  page,
}) => {
  const state = await openAutoRouteWorkspace(page)
  await expect(
    page.getByRole('button', { name: 'Import an agent' }),
  ).toHaveCount(0)
  await page.getByLabel('Attach document file').setInputFiles({
    name: 'notes.foundry-agent.json',
    mimeType: 'application/json',
    buffer: Buffer.from('{"instructions":"Summarize meeting notes."}'),
  })
  await expect(page.getByRole('alert')).toContainText(
    'Agent import is unavailable',
  )
  await expect(
    page.getByRole('button', { name: 'Send message' }),
  ).toBeDisabled()
  expect(state.requests).toEqual([])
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
    'Reading your message…',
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

test('the simple landing composer and secondary actions fit on desktop', async ({
  page,
}) => {
  await openAutoRouteWorkspace(page)

  for (const viewport of [
    { width: 1432, height: 776 },
    { width: 1280, height: 720 },
  ]) {
    await page.setViewportSize(viewport)

    const conversationView = page.locator('.conversation-view.is-empty')
    const topbar = page.locator('.chat-topbar')
    const composer = page.getByRole('textbox', { name: 'Message' })

    await expect(page.locator('.chat-welcome h1')).toBeInViewport({ ratio: 1 })
    await expect(composer).toBeVisible()
    await expect(composer).toHaveAttribute(
      'placeholder',
      'Ask a question or describe a task...',
    )
    await expect(page.locator('.showcase-tile')).toHaveCount(0)
    await expect(landingActions(page)).toBeInViewport({ ratio: 1 })
    const expand = landingActions(page).getByRole('button', {
      name: 'Built-in examples',
    })
    await expand.click()
    await expect(landingActions(page)).toBeInViewport({ ratio: 1 })
    await expand.click()
    expect(
      await conversationView.evaluate(
        (node) => node.scrollWidth <= node.clientWidth,
      ),
    ).toBe(true)

    const [viewBox, topbarBox, composerBox] = await Promise.all([
      conversationView.boundingBox(),
      topbar.boundingBox(),
      composer.boundingBox(),
    ])
    expect(viewBox).not.toBeNull()
    expect(topbarBox).not.toBeNull()
    expect(composerBox).not.toBeNull()

    expect(composerBox!.y).toBeGreaterThanOrEqual(viewBox!.y)
    expect(composerBox!.y).toBeGreaterThanOrEqual(
      topbarBox!.y + topbarBox!.height,
    )
    expect(composerBox!.y + composerBox!.height).toBeLessThanOrEqual(
      viewport.height,
    )
  }
})

test('a greeting keeps the choices in chat until a real answer shows who helped', async ({
  page,
}, testInfo) => {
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
  })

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
      text: "Of course! What would you like to try?\n\nHere's who can help in this Lab: Customer Support, Finance & Billing, Document Assistant, Purchasing & Orders.",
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
  await expect(clarifyTurn).toContainText('What would you like to try?')
  await expect(clarifyTurn.locator('.routing-pill')).toHaveText(
    'No specialist called',
  )
  await expect(
    clarifyTurn.getByRole('button', { name: 'Import an agent' }),
  ).toHaveCount(0)
  const followUps = clarifyTurn.locator('.follow-up')
  await expect(followUps).toHaveCount(0)
  await docsScreenshot(page, testInfo, 'chat-greeting.png')
  await clarifyTurn.getByRole('button', { name: 'Built-in examples' }).click()
  await expect(followUps).toHaveCount(4)
  await expect(followUps.nth(0)).toHaveText('Customer Support')
  await expect(followUps.nth(1)).toHaveText('Finance & Billing')

  // Choosing a specialist only prepares its prompt.
  await followUps.nth(1).click()
  const financeStarter = registry.find(
    (item) => item.id === 'finance-contract-control',
  )!.prompts[0].text
  const box = page.getByRole('textbox', { name: 'Message', exact: true })
  await expect(box).toHaveValue(financeStarter)
  await clarifyTurn.getByRole('button', { name: 'Try Auto-Route' }).click()
  await expect(box).toHaveValue(/#8841[\s\S]+STMT-4418/)
  const routingExample = await box.inputValue()
  await box.press('Enter')
  await expect
    .poll(() => page.evaluate(() => window.__autoSse?.body.input ?? null))
    .toBe(routingExample)
  expect(await page.evaluate(() => window.__autoSse?.body.agent_id)).toBe(
    'auto',
  )

  // Complete the turn as a coordinated multi-specialist reply.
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
      model_observation: {
        deployment: 'model-router',
        calls: [
          { reported_model: 'gpt-4.1', model_status: 'reported', usage: null },
          {
            reported_model: 'gpt-5-mini',
            model_status: 'reported',
            usage: null,
          },
        ],
      },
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
  await expect(landingActions(page)).toHaveCount(0)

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
  const modelRouting = page.getByRole('button', {
    name: /Model routing: model-router.*Several models/,
  })
  await modelRouting.click()
  const routingPanel = page.getByRole('region', { name: 'Model routing' })
  await expect(routingPanel.getByRole('listitem').last()).toHaveText(
    'Reply 2: Models reported: gpt-4.1, gpt-5-mini',
  )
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
