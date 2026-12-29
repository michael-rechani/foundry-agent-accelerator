import { expect, test, type Page, type WebSocketRoute } from '@playwright/test'
import { docsScreenshot, guidedReview } from './fixtures'
import { catalog } from './helpers/catalog'
import { labConfig } from './helpers/lab-config'
import { expectFitsViewport } from './helpers/layout'
import { mockApi } from './helpers/mock-api'
import {
  hoodSwitch,
  openAgentLibrary,
  revealAgentActions,
  tryNav,
  waitForLab,
} from './helpers/navigation'
import type { VoiceConfig } from '../src/voice/voice-types'

const defaultVoiceConfig: VoiceConfig = {
  enabled: true,
  live_available: false,
  reason: 'not_enabled',
  api_version: '2026-07-15',
  model: 'gpt-realtime-2.1',
  sample_rate_hz: 24000,
  agents: [
    {
      template_id: 'customer-support-escalation',
      label: 'Customer Support',
      voice: 'en-US-Ava:DragonHDLatestNeural',
      role: 'Customer issues, refunds & urgent escalations',
      sample_utterances: [
        'Case SUP-4821 has been waiting 18 hours — check the SLA tier and draft an escalation note.',
        'Confirm whether a workaround is already active on SUP-4821.',
      ],
      simulated_script_available: true,
    },
    {
      template_id: 'purchasing-order-assistant',
      label: 'Purchasing & Orders',
      voice: 'en-US-Andrew:DragonHDLatestNeural',
      role: 'Catalog prices, budgets, bulk quotes & purchase rules',
      sample_utterances: [
        'Quote 45 Ergonomic Office Chairs (CAT-DEMO-101) under our $8,500 Q2 budget and check if we can split the order.',
      ],
      simulated_script_available: true,
    },
  ],
}

async function openVoiceStudio(
  page: Page,
  options: {
    voiceConfig?: VoiceConfig | '404'
    hash?: string
    agents?: (typeof guidedReview)[]
  } = {},
) {
  const voiceConfig = options.voiceConfig ?? defaultVoiceConfig
  await mockApi(page, async ({ path, respond }) => {
    if (path === '/api/config')
      return respond(
        labConfig({
          reviews_enabled: false,
          agent_availability: {
            enabled_agent_ids: ['customer-support-escalation'],
            storage_available: true,
            can_manage: false,
            requires_operator_key: false,
          },
          ...(options.agents ? { agents: options.agents } : {}),
        }),
      )
    if (path === '/api/agent-templates') return respond(catalog)
    if (path === '/api/voice/config') {
      if (voiceConfig === '404') return respond({ error: 'not_found' }, 404)
      return respond(voiceConfig)
    }
    return respond({ error: 'not_found' }, 404)
  })
  await page.goto('/' + (options.hash ?? '#voice'))
  await waitForLab(page)
}

test('opens Voice Live from the Agent library, switches agents, and fits desktop viewport', async ({
  page,
}) => {
  await openVoiceStudio(page, { hash: '#chat' })
  await tryNav(page)
    .getByRole('button', { name: 'Voice Live', exact: true })
    .click()
  await expect(page).toHaveURL(/#voice$/)
  await expect(
    page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', {
      name: 'Chat',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page
      .getByRole('navigation', { name: 'Workspace' })
      .getByRole('button', { name: 'Agent library', exact: true }),
  ).not.toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText('ChatVoice Live')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Voice Call Practice' }),
  ).toBeVisible()
  await expect(page.getByTestId('voice-availability-badge')).toContainText(
    'Practice mode',
  )
  await expect(page.locator('.voice-header-copy')).toContainText(
    'separate from which agents are enabled for Chat',
  )
  await expect(
    page.getByRole('button', { name: 'Live mic unavailable' }),
  ).toBeDisabled()
  await expect(
    page.getByRole('button', { name: /Customer Support/ }),
  ).toHaveAttribute('aria-pressed', 'true')

  const purchasingCard = page.getByRole('button', {
    name: /Purchasing & Orders/,
  })
  await purchasingCard.click()
  await expect(purchasingCard).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByLabel('Session meter')).toBeVisible()
  await expect(page.getByLabel('Session meter')).toContainText(
    'en-US-Andrew:DragonHDLatestNeural',
  )
  await hoodSwitch(page).uncheck()
  await expect(page.getByLabel('Session meter')).toBeHidden()
  await expect(page.getByLabel('Call duration')).toBeVisible()
  await hoodSwitch(page).check()
  await expect(page.getByLabel('Session meter')).toBeVisible()
  await expectFitsViewport(page)
})

for (const live of [false, true]) {
  test(`voice availability is honest with live voice ${live ? 'enabled' : 'disabled'} and starts no media`, async ({
    page,
  }) => {
    const sockets: string[] = []
    const microphoneAttempts: string[] = []
    page.on('websocket', (socket) => sockets.push(socket.url()))
    page.on('console', (message) => {
      if (message.text() === 'Unexpected microphone request')
        microphoneAttempts.push(message.text())
    })
    await page.addInitScript(() => {
      navigator.mediaDevices.getUserMedia = async () => {
        console.error('Unexpected microphone request')
        throw new Error('Microphone capture is forbidden in this test')
      }
    })
    await openVoiceStudio(page, {
      voiceConfig: {
        ...defaultVoiceConfig,
        live_available: live,
        reason: live ? null : 'not_enabled',
      },
    })
    await expect(page.locator('.voice-agent-strip')).toHaveAttribute(
      'aria-busy',
      'false',
    )
    await expect(page.getByTestId('voice-availability-badge')).toHaveText(
      live ? 'Live Foundry Voice' : 'Practice mode',
    )
    if (live) {
      await expect(
        page.getByRole('button', { name: 'Start live mic call' }),
      ).toBeEnabled()
      await expect(
        page.getByRole('heading', { name: 'Voice Live Studio' }),
      ).toBeVisible()
    } else {
      await expect(
        page.getByRole('button', { name: 'Live mic unavailable' }),
      ).toBeDisabled()
      await expect(
        page.getByRole('link', {
          name: 'voice_live_enabled = true in Terraform',
        }),
      ).toHaveAttribute('href', /#voice-practice-and-live-calls$/)
      await expect(
        page.getByRole('button', { name: 'Play sample call' }),
      ).toBeEnabled()
      await expect(
        page.getByRole('button', { name: 'End call' }),
      ).toBeDisabled()
    }
    expect(sockets).toEqual([])
    expect(microphoneAttempts).toEqual([])
  })
}

test('streams a simulated call over WebSocket with live tool receipts, meter, and copyable unsent draft', async ({
  page,
}) => {
  let seenUrl = ''
  const received: unknown[] = []
  let wsRoute: WebSocketRoute | null = null

  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    wsRoute = ws
    seenUrl = ws.url()
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string }
      received.push(msg)
      if (msg.type === 'simulate.scenario') {
        ws.send(
          JSON.stringify({
            type: 'session.ready',
            session_id: 'vs-e2e-1',
            mode: 'simulate',
            template_id: 'customer-support-escalation',
            voice: 'en-US-Ava:DragonHDLatestNeural',
            model: 'gpt-realtime-2.1',
            sample_rate_hz: 24000,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'transcript.user',
            item_id: 'u-1',
            text: 'Case SUP-4821 has been waiting 18 hours — check the SLA tier and draft an escalation note.',
            final: true,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'tool.start',
            call_id: 'tc-1',
            name: 'lookup_support_ticket',
            arguments: { ticket_id: 'SUP-4821' },
          }),
        )
      }
    })
  })

  await page.addInitScript(() => {
    const writes: string[] = []
    ;(window as unknown as { __copiedText?: string[] }).__copiedText = writes
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: async (text: string) => {
          writes.push(text)
        },
      },
    })
  })

  await openVoiceStudio(page)
  await page.getByRole('button', { name: 'Play sample call' }).click()

  await expect(page.getByLabel('Live transcript')).toContainText(
    'Case SUP-4821 has been waiting 18 hours',
  )
  await expect(page.getByLabel('Live checks')).toContainText(
    'lookup_support_ticket',
  )
  await expect(page.getByLabel('Live checks')).toContainText('Checking')
  expect(seenUrl).toContain(
    '/api/voice/session?template_id=customer-support-escalation&mode=simulate',
  )
  expect(received).toContainEqual({ type: 'simulate.scenario' })

  // Finish tool receipt, stream assistant response, deliver unsent draft and meter.
  wsRoute!.send(
    JSON.stringify({
      type: 'tool.receipt',
      call_id: 'tc-1',
      name: 'lookup_support_ticket',
      arguments: { ticket_id: 'SUP-4821' },
      output: { tier: 'Platinum', sla_hours: 12, breach_hours: 6 },
      status: 'ok',
      duration_ms: 88,
    }),
  )
  wsRoute!.send(
    JSON.stringify({
      type: 'status',
      state: 'speaking',
      detail: 'Responding with SLA findings',
    }),
  )
  wsRoute!.send(
    JSON.stringify({
      type: 'transcript.assistant.delta',
      item_id: 'a-1',
      delta: 'SUP-4821 is a Platinum account ',
    }),
  )
  await expect(page.locator('.voice-typing-cursor')).toBeVisible()

  wsRoute!.send(
    JSON.stringify({
      type: 'transcript.assistant.done',
      item_id: 'a-1',
      text: 'SUP-4821 is a Platinum account 6 hours past its 12-hour SLA. I prepared an unsent Tier-2 draft.',
    }),
  )
  wsRoute!.send(
    JSON.stringify({
      type: 'handoff.draft',
      title: 'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)',
      text: 'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)\n\nTicket: SUP-4821\nAction: Escalate to Tier-2 billing on-call.',
    }),
  )
  wsRoute!.send(
    JSON.stringify({
      type: 'meter.update',
      input_tokens: 612,
      output_tokens: 245,
      cached_tokens: 96,
      elapsed_ms: 1840,
    }),
  )

  await expect(page.getByLabel('Live checks')).toContainText(
    'Sample record found',
  )
  await expect(page.getByLabel('Live checks')).toContainText('Practice')
  await expect(page.getByLabel('Live checks')).not.toContainText('88 ms')
  await page.getByLabel('Live checks').getByText('Inputs & result').click()
  await expect(page.getByLabel('Live checks')).toContainText(
    '"breach_hours": 6',
  )

  await expect(page.locator('.voice-typing-cursor')).toBeHidden()
  await expect(page.getByLabel('Live transcript')).toContainText(
    '6 hours past its 12-hour SLA',
  )

  const draftPanel = page.getByLabel('Draft handoff note')
  await expect(draftPanel).toContainText('Unsent draft — review before sending')
  await expect(draftPanel.locator('.voice-draft-title')).toHaveText(
    'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)',
  )
  // Bug #4b regression: leading duplicate heading is stripped from the draft body.
  await expect(draftPanel.locator('.voice-draft-text')).not.toContainText(
    'UNSENT DRAFT — Purchase Request Summary (CAT-DEMO-101)',
  )
  await expect(draftPanel.locator('.voice-draft-text')).toContainText(
    'Ticket: SUP-4821',
  )
  await draftPanel.getByRole('button', { name: 'Copy draft' }).click()
  await expect(draftPanel).toContainText('Copied draft')
  await expect(draftPanel).toContainText('Copied to clipboard.')
  const copied = await page.evaluate(
    () => (window as unknown as { __copiedText?: string[] }).__copiedText ?? [],
  )
  expect(copied[0]).toContain('Ticket: SUP-4821')

  const meter = page.getByLabel('Session meter')
  await expect(meter).toContainText('1,840 ms')
  await expect(meter).toContainText('612 in')
  await expect(meter).toContainText('245 out')
  await expect(meter).toContainText('96 cached')
})

test('supports Interrupt, typed turns, and End call over WebSocket', async ({
  page,
}) => {
  const received: { type: string; text?: string }[] = []

  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string; text?: string }
      received.push(msg)
      if (msg.type === 'simulate.scenario') {
        ws.send(
          JSON.stringify({
            type: 'session.ready',
            session_id: 'vs-barge',
            mode: 'simulate',
            template_id: 'customer-support-escalation',
            voice: 'en-US-Ava:DragonHDLatestNeural',
            model: 'gpt-realtime-2.1',
            sample_rate_hz: 24000,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'status',
            state: 'speaking',
            detail: 'Speaking long response',
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'transcript.assistant.delta',
            item_id: 'a-long',
            delta: 'Beginning detailed SLA policy walkthrough…',
          }),
        )
      } else if (msg.type === 'response.cancel') {
        ws.send(JSON.stringify({ type: 'speech.started' }))
        ws.send(
          JSON.stringify({
            type: 'status',
            state: 'listening',
            detail: 'Interrupted by caller',
          }),
        )
      } else if (msg.type === 'text.send' && msg.text) {
        ws.send(
          JSON.stringify({
            type: 'transcript.user',
            item_id: 'u-typed',
            text: msg.text,
            final: true,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'transcript.assistant.done',
            item_id: 'a-typed',
            text: 'Confirmed: no workaround is active on SUP-4821 yet.',
          }),
        )
      }
    })
  })

  await openVoiceStudio(page)
  await page.getByRole('button', { name: 'Play sample call' }).click()
  await expect(page.locator('.voice-typing-cursor')).toBeVisible()
  await expect(page.locator('.voice-state-pill')).toContainText('Speaking')

  await page.getByRole('button', { name: /Interrupt/ }).click()
  await expect(page.locator('.voice-typing-cursor')).toBeHidden()
  await expect(page.locator('.voice-state-pill')).toContainText('Listening')
  expect(received).toContainEqual({ type: 'response.cancel' })

  await page
    .getByLabel("Type what you'd say")
    .fill('Skip to whether a workaround exists.')
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  await expect(page.getByLabel('Live transcript')).toContainText(
    'Skip to whether a workaround exists.',
  )
  await expect(page.getByLabel('Live transcript')).toContainText(
    'Confirmed: no workaround is active on SUP-4821 yet.',
  )
  expect(received).toContainEqual({
    type: 'text.send',
    text: 'Skip to whether a workaround exists.',
  })

  await page.getByRole('button', { name: 'End call' }).click()
  await expect(page.locator('.voice-state-pill')).toContainText('Ready')
  expect(received).toContainEqual({ type: 'session.close' })
})

test('Interrupt gives immediate feedback and ignores late events from the cancelled turn', async ({
  page,
}) => {
  let socket: { send: (data: string) => void } | null = null
  const received: { type: string }[] = []

  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    socket = ws
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string }
      received.push(msg)
      if (msg.type === 'simulate.scenario') {
        ws.send(
          JSON.stringify({
            type: 'session.ready',
            session_id: 'vs-interrupt',
            mode: 'simulate',
            template_id: 'customer-support-escalation',
            voice: 'en-US-Ava:DragonHDLatestNeural',
            model: 'gpt-realtime-2.1',
            sample_rate_hz: 24000,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'status',
            state: 'speaking',
            detail: 'Speaking long response',
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'transcript.assistant.delta',
            item_id: 'a-cut',
            delta: 'Beginning the walkthrough',
          }),
        )
      }
    })
  })

  await openVoiceStudio(page)
  const interrupt = page.getByRole('button', { name: 'Interrupt' })
  await expect(interrupt).toBeDisabled()
  await expect(interrupt).toHaveAttribute('title', 'Nothing to interrupt')

  await page.getByRole('button', { name: 'Play sample call' }).click()
  await expect(page.locator('.voice-typing-cursor')).toBeVisible()
  await expect(interrupt).toBeEnabled()

  await interrupt.click()
  await expect(page.locator('.voice-state-pill')).toContainText('Listening')
  await expect(
    page.getByText('Interrupted — ready for your next turn'),
  ).toBeVisible()
  await expect(page.locator('.voice-typing-cursor')).toBeHidden()
  await expect(interrupt).toBeDisabled()
  expect(received).toContainEqual({ type: 'response.cancel' })

  // A straggling event from the cancelled turn must not revive it.
  socket!.send(
    JSON.stringify({
      type: 'transcript.assistant.delta',
      item_id: 'a-cut',
      delta: ' and more late words',
    }),
  )
  socket!.send(
    JSON.stringify({ type: 'status', state: 'speaking', detail: 'Speaking' }),
  )
  await expect(page.getByLabel('Live transcript')).toContainText(
    'Beginning the walkthrough',
  )
  await expect(page.getByLabel('Live transcript')).not.toContainText(
    'late words',
  )
  await expect(interrupt).toBeDisabled()
})

async function installSpeechSpy(page: Page) {
  await page.addInitScript(() => {
    type Utterance = { text: string; onend?: () => void }
    const state = {
      spoken: [] as string[],
      cancels: 0,
      pending: [] as Utterance[],
    }
    ;(window as unknown as { __speech: typeof state }).__speech = state
    class FakeUtterance {
      rate = 1
      onend?: () => void
      onerror?: () => void
      constructor(public text: string) {}
    }
    Object.defineProperty(window, 'SpeechSynthesisUtterance', {
      configurable: true,
      value: FakeUtterance,
    })
    Object.defineProperty(window, 'speechSynthesis', {
      configurable: true,
      value: {
        speak: (utterance: Utterance) => {
          state.spoken.push(utterance.text)
          state.pending.push(utterance)
        },
        cancel: () => {
          state.cancels += 1
          state.pending = []
        },
      },
    })
  })
}

function speechState(page: Page) {
  return page.evaluate(() => {
    const speech = (
      window as unknown as {
        __speech: { spoken: string[]; cancels: number; pending: unknown[] }
      }
    ).__speech
    return {
      spoken: speech.spoken,
      cancels: speech.cancels,
      pending: speech.pending.length,
    }
  })
}

test('does not read a cancelled turn aloud when the server finalizes its partial text', async ({
  page,
}) => {
  await installSpeechSpy(page)
  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string }
      if (msg.type === 'simulate.scenario') {
        ws.send(
          JSON.stringify({
            type: 'session.ready',
            session_id: 'vs-cancel-tts',
            mode: 'simulate',
            template_id: 'customer-support-escalation',
            voice: 'en-US-Ava:DragonHDLatestNeural',
            model: 'gpt-realtime-2.1',
            sample_rate_hz: 24000,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'status',
            state: 'speaking',
            detail: 'Speaking',
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'transcript.assistant.delta',
            item_id: 'a-partial',
            delta: 'Half a sentence',
          }),
        )
      } else if (msg.type === 'response.cancel') {
        ws.send(
          JSON.stringify({
            type: 'transcript.assistant.done',
            item_id: 'a-partial',
            text: 'Half a sentence',
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'status',
            state: 'listening',
            detail: 'Interrupted — ready for your next turn',
          }),
        )
      }
    })
  })

  await openVoiceStudio(page)
  await page.getByLabel('Read replies aloud').check()
  await page.getByRole('button', { name: 'Play sample call' }).click()
  await expect(page.locator('.voice-typing-cursor')).toBeVisible()
  await page.getByRole('button', { name: 'Interrupt' }).click()

  await expect(page.getByLabel('Live transcript')).toContainText(
    'Half a sentence',
  )
  await expect(page.locator('.voice-state-pill')).toContainText('Listening')
  expect((await speechState(page)).spoken).toEqual([])
})

test('keeps Interrupt available while browser speech is still playing after the turn ends', async ({
  page,
}) => {
  await installSpeechSpy(page)
  const received: { type: string }[] = []
  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string }
      received.push(msg)
      if (msg.type === 'text.send') {
        ws.send(
          JSON.stringify({
            type: 'session.ready',
            session_id: 'vs-tts',
            mode: 'simulate',
            template_id: 'customer-support-escalation',
            voice: 'en-US-Ava:DragonHDLatestNeural',
            model: 'gpt-realtime-2.1',
            sample_rate_hz: 24000,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'transcript.assistant.done',
            item_id: 'a-full',
            text: 'A complete answer.',
          }),
        )
        ws.send(
          JSON.stringify({ type: 'status', state: 'idle', detail: 'Ready' }),
        )
      }
    })
  })

  await openVoiceStudio(page)
  await page.getByLabel('Read replies aloud').check()
  await page.getByLabel("Type what you'd say").fill('Anything new?')
  await page.getByRole('button', { name: 'Send', exact: true }).click()

  const interrupt = page.getByRole('button', { name: 'Interrupt' })
  await expect(page.getByLabel('Live transcript')).toContainText(
    'A complete answer.',
  )
  await expect.poll(async () => (await speechState(page)).pending).toBe(1)
  await expect(interrupt).toBeEnabled()

  await interrupt.click()
  await expect(interrupt).toBeDisabled()
  await expect(page.locator('.voice-state-pill')).toContainText('Listening')
  expect((await speechState(page)).pending).toBe(0)
  expect(received).not.toContainEqual({ type: 'response.cancel' })

  // Speech that ends on its own also returns the button to disabled.
  await page.getByLabel("Type what you'd say").fill('And another?')
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  await expect(interrupt).toBeEnabled()
  await page.evaluate(() => {
    const speech = (
      window as unknown as { __speech: { pending: { onend?: () => void }[] } }
    ).__speech
    speech.pending[0].onend?.()
  })
  await expect(interrupt).toBeDisabled()
})

test('falls back cleanly when /api/voice/config returns 404 and runs local simulation', async ({
  page,
}) => {
  await openVoiceStudio(page, { voiceConfig: '404' })
  await expect(page.getByTestId('voice-availability-badge')).toContainText(
    'Practice mode',
  )
  const firstSuggestion = await page
    .locator('.voice-sample-chip')
    .first()
    .innerText()
  await page.getByRole('button', { name: 'Play sample call' }).click()
  await expect(page.getByLabel('Live transcript')).toContainText(
    firstSuggestion,
    { timeout: 8000 },
  )
  await expect(page.getByLabel('Live transcript')).toContainText(
    'VP Customer Success',
    { timeout: 8000 },
  )
  await expect(page.getByLabel('Live checks')).toContainText(
    'lookup_support_account',
    { timeout: 8000 },
  )
  const checks = page.getByLabel('Live checks')
  await expect(checks.locator('.voice-receipt-duration')).toHaveText(
    Array(4).fill('Practice'),
  )
  await expect(checks).toContainText(
    'Calculated time open from 2027-05-14 02:00 UTC',
  )
  await expect(checks).toContainText(
    'Calculated time open from 2027-05-14 03:30 UTC',
  )
  await expect(page.getByLabel('Draft handoff note')).toContainText(
    'Unsent draft — review before sending',
    { timeout: 10000 },
  )
})

test('enables the live microphone control and shows measured live check timings', async ({
  page,
}) => {
  await page.routeWebSocket(/\/api\/voice\/session.*mode=live/, (ws) => {
    ws.onMessage((raw) => {
      if (JSON.parse(String(raw)).type !== 'text.send') return
      ws.send(
        JSON.stringify({
          type: 'session.ready',
          session_id: 'vs-live',
          mode: 'live',
          template_id: 'customer-support-escalation',
          voice: 'en-US-Ava:DragonHDLatestNeural',
          model: 'gpt-realtime-2.1',
          sample_rate_hz: 24000,
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'tool.receipt',
          call_id: 'live-elapsed',
          name: 'calculate_sla_elapsed',
          arguments: { opened_at: '03:30 UTC', checked_at: '09:30 UTC' },
          status: 'ok',
          duration_ms: 42,
        }),
      )
    })
  })
  await openVoiceStudio(page, {
    voiceConfig: {
      ...defaultVoiceConfig,
      live_available: true,
      reason: null,
    },
  })
  await expect(page.getByTestId('voice-availability-badge')).toContainText(
    'Live Foundry Voice',
  )
  await expect(
    page.getByRole('button', { name: 'Start live mic call' }),
  ).toBeEnabled()
  await page
    .getByLabel("Type what you'd say")
    .fill('How long has it been open?')
  await page.getByRole('button', { name: 'Send', exact: true }).click()
  const checks = page.getByLabel('Live checks')
  await expect(checks).toContainText('Calculated time open from 03:30 UTC')
  await expect(checks.locator('.voice-receipt-duration')).toHaveText('42 ms')
})

test('disables live waveform and typing cursor animations under prefers-reduced-motion', async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string }
      if (msg.type === 'simulate.scenario') {
        ws.send(
          JSON.stringify({
            type: 'session.ready',
            session_id: 'vs-motion',
            mode: 'simulate',
            template_id: 'customer-support-escalation',
            voice: 'en-US-Ava:DragonHDLatestNeural',
            model: 'gpt-realtime-2.1',
            sample_rate_hz: 24000,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'status',
            state: 'speaking',
            detail: 'Speaking',
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'transcript.assistant.delta',
            item_id: 'a-motion',
            delta: 'Checking reduced motion.',
          }),
        )
      }
    })
  })

  await openVoiceStudio(page)
  await page.getByRole('button', { name: 'Play sample call' }).click()
  await expect(page.locator('.voice-typing-cursor')).toBeVisible()

  const animations = await page.evaluate(() => {
    const bar = document.querySelector('.voice-level-bar')
    const cursor = document.querySelector('.voice-typing-cursor')
    return {
      bar: bar ? getComputedStyle(bar).animationName : null,
      cursor: cursor ? getComputedStyle(cursor).animationName : null,
    }
  })
  expect(animations.bar).toBe('none')
  expect(animations.cursor).toBe('none')
})

test('captures Voice Live Studio docs screenshots in light and dark themes', async ({
  page,
}, testInfo) => {
  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string }
      if (msg.type !== 'simulate.scenario') return
      ws.send(
        JSON.stringify({
          type: 'session.ready',
          session_id: 'vs-docs-1',
          mode: 'simulate',
          template_id: 'customer-support-escalation',
          voice: 'en-US-Ava:DragonHDLatestNeural',
          model: 'gpt-realtime-2.1',
          sample_rate_hz: 24000,
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'transcript.user',
          item_id: 'u-docs-1',
          text: 'Hi, this is Priya Nair at Northwind Logistics. Our nightly ERP export has been stalled since 02:00 UTC, our renewal is next quarter, and we need a $750 credit and a fix time today.',
          final: true,
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'tool.receipt',
          call_id: 'tc-docs-1',
          name: 'lookup_support_account',
          arguments: { account_id: 'ACCT-DEMO-4091' },
          output: {
            tier: 'Enterprise Premier',
            sla_target_hours: 4,
            credit_cap_usd: 500,
          },
          status: 'ok',
          duration_ms: 42,
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'tool.receipt',
          call_id: 'tc-docs-2',
          name: 'calculate_sla_elapsed',
          arguments: { opened_at: '02:00 UTC', checked_at: '09:30 UTC' },
          output: { hours_and_minutes: '7h 30m' },
          status: 'ok',
          duration_ms: 19,
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'tool.receipt',
          call_id: 'tc-docs-3',
          name: 'calculate_sla_elapsed',
          arguments: { opened_at: '03:30 UTC', checked_at: '09:30 UTC' },
          output: { hours_and_minutes: '6h 00m' },
          status: 'ok',
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'transcript.assistant.done',
          item_id: 'a-docs-1',
          text: "I hear you, Priya — with Northwind's renewal coming up, a stalled export is rough. I kept both clocks: 7h 30m from 02:00 UTC and 6h 00m from our 03:30 UTC alert, and engineering still needs to confirm the logs and SEV-1/SEV-2 before we can promise an ETA. A $750 credit is above the $500 Support Lead cap, so VP Customer Success has to sign off. I put an UNSENT DRAFT handoff and customer update on screen.",
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'handoff.draft',
          title: 'Escalation Handoff & Customer Update — SUP-DEMO-8841',
          text: 'UNSENT DRAFT — Human confirmation required\nClocks: 02:00 UTC (7h 30m) vs 03:30 UTC alert (6h 00m) — pending engineering logs & SEV-1/2.\nRouting: Renewal risk -> CSM Dana Brooks; $750 credit (> $500 cap) -> VP Customer Success.',
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'meter.update',
          input_tokens: 612,
          output_tokens: 245,
          cached_tokens: 96,
          elapsed_ms: 1840,
        }),
      )
      ws.send(
        JSON.stringify({
          type: 'status',
          state: 'listening',
          detail: 'Listening for caller follow-up or barge-in',
        }),
      )
    })
  })

  await openVoiceStudio(page, {
    voiceConfig: {
      ...defaultVoiceConfig,
      api_version: '2026-07-15',
      agents: [
        {
          ...defaultVoiceConfig.agents[0],
          sample_utterances: [
            'Hi, this is Priya Nair at Northwind Logistics. Our nightly ERP export has been stalled since 02:00 UTC, our renewal is next quarter, and we need a $750 credit and a fix time today.',
            'Does Northwind’s renewal risk require escalating to Dana Brooks and VP CS?',
          ],
        },
        defaultVoiceConfig.agents[1],
      ],
    },
  })
  await page.getByRole('button', { name: 'Play sample call' }).click()

  await expect(page.locator('.voice-state-pill')).toContainText('Listening')
  await expect(page.getByRole('button', { name: /Interrupt/ })).toBeDisabled()
  await expect(page.getByLabel('Live checks')).toContainText(
    'lookup_support_account',
  )
  await expect(page.getByLabel('Live checks')).toContainText(
    'calculate_sla_elapsed',
  )
  await expect(page.getByLabel('Draft handoff note')).toContainText(
    'Unsent draft — review before sending',
  )
  await expect(page.getByLabel('Session meter')).toContainText('1,840 ms')

  const draftBox = await page.getByLabel('Draft handoff note').boundingBox()
  const meterBox = await page.getByLabel('Session meter').boundingBox()
  expect(draftBox).not.toBeNull()
  expect(meterBox).not.toBeNull()
  expect(draftBox!.y + draftBox!.height).toBeLessThanOrEqual(meterBox!.y)

  await page.emulateMedia({ colorScheme: 'light' })
  await docsScreenshot(page, testInfo, 'voice-live.png')
  await page.emulateMedia({ colorScheme: 'dark' })
  await docsScreenshot(page, testInfo, 'voice-live-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })
})

test('keeps newly selected voice agent after opening from the Agent library and formats mic errors plainly', async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: {
        getUserMedia: async () => {
          const err = new Error('Requested device not found')
          err.name = 'NotFoundError'
          throw err
        },
      },
    })
  })

  await openVoiceStudio(page, {
    hash: '#chat',
    agents: [
      guidedReview,
      {
        ...guidedReview,
        id: 'purchasing-order-assistant',
        agent: 'purchasing-order-assistant-agent',
        label: 'Purchasing & Orders',
      },
    ],
    voiceConfig: {
      ...defaultVoiceConfig,
      live_available: true,
      reason: null,
    },
  })
  const privacy = page.locator('.composer-privacy details')
  await expect(privacy).not.toHaveAttribute('open', '')
  await expect(privacy).toContainText(
    "Use example data; sample agents don't connect to your systems.",
  )
  await openAgentLibrary(page)
  await revealAgentActions(page, 'Purchasing & Orders')
  await page
    .getByRole('button', { name: 'Voice with Purchasing & Orders' })
    .click()
  await expect(page).toHaveURL(/#voice$/)
  await expect(page.locator('.voice-header')).toContainText(
    'Use example data. No connection to your systems.',
  )
  await expect(
    page.getByRole('button', { name: /Purchasing & Orders/ }),
  ).toHaveAttribute('aria-pressed', 'true')

  // Switching to Customer Support must not snap back to Purchasing & Orders.
  const supportBtn = page.getByRole('button', { name: /Customer Support/ })
  await supportBtn.click()
  await expect(supportBtn).toHaveAttribute('aria-pressed', 'true')
  await expect(
    page.getByRole('button', { name: /Purchasing & Orders/ }),
  ).toHaveAttribute('aria-pressed', 'false')

  // Mic failure renders plain-English guidance first, with technical code tucked inside details.
  await page.getByRole('button', { name: 'Start live mic call' }).click()
  const alert = page.locator('.voice-error-banner')
  await expect(alert).toBeVisible()
  await expect(alert).toContainText('Microphone isn’t available')
  await expect(alert).toContainText('Play sample call')
  await expect(alert.locator('details')).not.toHaveAttribute('open', '')
  await alert.getByText('Technical details').click()
  await expect(alert.locator('code')).toContainText('microphone_error')
  await expect(alert.locator('details')).toContainText(
    'Requested device not found',
  )
})

test('preserves agent selection when /api/voice/config resolves late or an earlier WebSocket closes', async ({
  page,
}) => {
  let releaseVoiceConfig!: () => void
  const voiceConfigReady = new Promise<void>((resolve) => {
    releaseVoiceConfig = resolve
  })
  let firstWs!: WebSocketRoute

  await page.routeWebSocket(/\/api\/voice\/session/, (ws) => {
    if (!firstWs) firstWs = ws
    ws.onMessage((raw) => {
      const msg = JSON.parse(String(raw)) as { type: string }
      if (msg.type === 'simulate.scenario') {
        ws.send(
          JSON.stringify({
            type: 'session.ready',
            session_id: 'vs-race-1',
            mode: 'simulate',
            template_id: 'purchasing-order-assistant',
            voice: 'en-US-Andrew:DragonHDLatestNeural',
            model: 'gpt-realtime-2.1',
            sample_rate_hz: 24000,
          }),
        )
        ws.send(
          JSON.stringify({
            type: 'status',
            state: 'speaking',
            detail: 'Speaking',
          }),
        )
      }
    })
  })

  await mockApi(page, async ({ path, respond }) => {
    if (path === '/api/config')
      return respond(labConfig({ reviews_enabled: false }))
    if (path === '/api/agent-templates') return respond(catalog)
    if (path === '/api/voice/config') {
      await voiceConfigReady
      return respond(defaultVoiceConfig)
    }
    return respond({ error: 'not_found' }, 404)
  })

  await page.goto('/#voice')
  await waitForLab(page)

  // Switch agent BEFORE /api/voice/config resolves.
  const purchasingBtn = page.getByRole('button', {
    name: /Purchasing & Orders/,
  })
  const supportBtn = page.getByRole('button', { name: /Customer Support/ })
  await purchasingBtn.click()
  await expect(purchasingBtn).toHaveAttribute('aria-pressed', 'true')

  // Late /api/voice/config response must keep Purchasing & Orders selected.
  releaseVoiceConfig()
  await expect(page.locator('.voice-agent-strip')).toHaveAttribute(
    'aria-busy',
    'false',
  )
  await expect(purchasingBtn).toHaveAttribute('aria-pressed', 'true')
  await expect(supportBtn).toHaveAttribute('aria-pressed', 'false')

  // Start a call on Purchasing, switch to Customer Support mid-call, and fire stale events/close on the old socket.
  await page.getByRole('button', { name: 'Play sample call' }).click()
  await expect(page.locator('.voice-state-pill')).toContainText('Speaking')
  await supportBtn.click()
  await expect(supportBtn).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.voice-state-pill')).toContainText('Ready')

  // Stale events from the replaced WebSocket must be ignored and must not corrupt the new agent's session.
  firstWs.send(
    JSON.stringify({
      type: 'transcript.assistant.done',
      item_id: 'stale-a1',
      text: 'STALE_PURCHASING_TEXT_MUST_NOT_LEAK',
    }),
  )
  await firstWs.close()
  await expect(supportBtn).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByLabel('Live transcript')).not.toContainText(
    'STALE_PURCHASING_TEXT_MUST_NOT_LEAK',
  )
})
