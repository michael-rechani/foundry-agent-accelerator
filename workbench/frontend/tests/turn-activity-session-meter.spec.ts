import { type Page, expect, test } from '@playwright/test'
import { agent, openSteps, openWorkspace, send } from './helpers/chat-lab'
import { hoodSwitch, openChat } from './helpers/navigation'

declare global {
  interface Window {
    __activitySse?: {
      push: (chunk: string) => void
      close: () => void
    }
  }
}

async function installSseController(page: Page) {
  await page.addInitScript(() => {
    const originalFetch = window.fetch.bind(window)
    window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/api/reviews') && init?.method === 'POST') {
        const encoder = new TextEncoder()
        let controllerRef: ReadableStreamDefaultController<Uint8Array> | null =
          null
        window.__activitySse = {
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
              'X-Correlation-ID': 'activity-req-1',
            },
          }),
        )
      }
      return originalFetch(input, init)
    }
  })
}

test('turn activity keeps continuous elapsed time across waiting and streaming then folds above the answer', async ({
  page,
}) => {
  await page.clock.install()
  await installSseController(page)
  await openWorkspace(page)

  await page.getByRole('textbox', { name: 'Message' }).fill('Check invoice 42')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => Boolean(window.__activitySse)))
    .toBe(true)

  const waiting = page.locator('.chat-waiting')
  await expect(waiting).toContainText(
    `${agent.label} is working on your request…`,
  )
  await expect(waiting.locator('.turn-activity-elapsed')).toHaveText('0s')

  await page.evaluate(() => {
    window.__activitySse!.push(
      'event: start\ndata: {"request_id":"activity-req-1"}\n\n' +
        'event: status\ndata: {"stage":"tool","tool":"lookup_vendor_contract"}\n\n',
    )
  })
  await expect(waiting).toContainText('Checking vendor contract…')

  await page.clock.runFor(3_000)
  await expect(waiting.locator('.turn-activity-elapsed')).toHaveText('3s')

  // First streamed text delta switches from waiting to streaming without resetting elapsed time.
  await page.evaluate(() => {
    window.__activitySse!.push(
      'event: delta\ndata: {"text":"Invoice variance verified."}\n\n',
    )
  })
  const live = page.locator('.assistant-message.is-streaming')
  await expect(live).toBeVisible()
  await expect(page.locator('.chat-waiting')).toHaveCount(0)
  await expect(live.locator('.turn-activity.is-working')).toContainText(
    'Writing reply…',
  )
  await expect(live.locator('.turn-activity-elapsed')).toHaveText('3s')

  await page.clock.runFor(2_000)
  await expect(live.locator('.turn-activity-elapsed')).toHaveText('5s')

  // Completing folds into a closed disclosure directly above the markdown answer.
  await page.evaluate((agentName) => {
    const done = {
      request_id: 'activity-req-1',
      status: 'completed',
      agent: agentName,
      text: 'Invoice variance verified. All three checks matched.',
      receipts: [
        {
          tool: 'lookup_vendor_contract',
          agent: agentName,
          call_id: 'call-1',
          verified: true,
          output: null,
        },
        {
          tool: 'lookup_delivery_record',
          agent: agentName,
          call_id: 'call-2',
          verified: true,
          output: null,
        },
        {
          tool: 'calculate_finance_control_math',
          agent: agentName,
          call_id: 'call-3',
          verified: true,
          output: null,
        },
      ],
      elapsed_ms: 4200,
      usage: {
        input_tokens: 10_000,
        output_tokens: 2_400,
        total_tokens: 12_400,
        cached_tokens: 6_200,
        reasoning_tokens: 400,
      },
    }
    window.__activitySse!.push(`event: done\ndata: ${JSON.stringify(done)}\n\n`)
    window.__activitySse!.close()
  }, agent.agent)

  await expect(live).toHaveCount(0)
  const answer = page.locator('.assistant-message').last()
  const details = answer.locator('.answer-details')
  await expect(details).not.toHaveAttribute('open')
  const summary = details.locator(':scope > summary')
  await expect(summary).toContainText('Reply details')
  await expect(summary).toContainText(
    'Worked for 4.2s · Used 2 lookups and ran 1 calculation',
  )

  // Verify folded details sit directly above the markdown answer (same slot as live working bar).
  const geometry = await answer.evaluate((el) => {
    const summaryBox = el
      .querySelector('.answer-details > summary')
      ?.getBoundingClientRect()
    const markdownBox = el
      .querySelector('.message-markdown')
      ?.getBoundingClientRect()
    return {
      summaryTop: summaryBox?.top ?? 0,
      markdownTop: markdownBox?.top ?? 0,
    }
  })
  expect(geometry.summaryTop).toBeLessThan(geometry.markdownTop)

  // Expanding reveals verified AnswerSteps.
  const steps = await openSteps(page)
  await expect(steps.locator('.answer-step-text')).toHaveText([
    /^Checked vendor contract/,
    /^Checked delivery record/,
    /^Calculated finance control math/,
    /^Wrote the reply/,
  ])
  await expect(steps.locator('.answer-step-state')).toHaveText([
    'Confirmed',
    'Confirmed',
    'Confirmed',
  ])
})

test('session meter stays visible without Under the hood, formats tokens and cache hit rate, and syncs configured rates live', async ({
  page,
}) => {
  await openWorkspace(page, {
    usage: {
      input_tokens: 10_000,
      output_tokens: 2_400,
      total_tokens: 12_400,
      cached_tokens: 6_200,
      reasoning_tokens: 300,
    },
  })
  await hoodSwitch(page).uncheck()
  await expect(page.locator('#context-budget')).toHaveCount(0)
  await expect(page.locator('.session-meter')).toHaveCount(0)

  await send(page, 'Summarize the quarterly controls')

  const meter = page.locator('.session-meter')
  await expect(meter).toBeVisible()
  const budget = page.locator('#context-budget')
  await expect(budget).toBeVisible()
  await expect(budget.locator(':scope > summary')).toHaveText(/^\d+% context$/)
  await expect(budget).not.toHaveClass(/warn-limit|near-limit/)

  const tokens = meter.locator('.session-meter-tokens')
  await expect(tokens).toHaveText('12.4k tokens (62% cached)')
  await expect(tokens).toHaveAttribute(
    'title',
    '10,000 in · 6,200 cached · 2,400 out · 300 reasoning (12,400 total across 1 reply)',
  )
  await expect(meter.locator('.session-meter-last')).toHaveText('1.0s last')
  await expect(meter.locator('.save-state')).toHaveText('Not saved')
  await expect(meter.locator('.session-meter-cost')).toHaveCount(0)

  // Expand context disclosure to verify character, byte, and reply breakdown.
  await budget.locator(':scope > summary').click()
  await expect(budget).toContainText('Characters')
  await expect(budget).toContainText('Request bytes')
  await expect(budget).toContainText('1 of 11 replies used')
  await budget.locator(':scope > summary').click()

  // Navigate to Performance via Set rates, configure input + output + cached input rates, and return to Chat.
  await meter.getByRole('button', { name: 'Set rates' }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Performance & pricing' }),
  ).toBeVisible()
  await page.getByLabel('Input rate per 1M tokens', { exact: true }).fill('2')
  await page.getByLabel('Output rate per 1M tokens').fill('10')
  await page.getByLabel('Cached input rate per 1M tokens').fill('0.5')
  await page.getByRole('button', { name: 'Use rates' }).click()

  // Return to Chat without reloading; cost reflects cached rate:
  // (3800 * 2 + 6200 * 0.5 + 2400 * 10) / 1_000_000 = 0.0347
  await openChat(page)
  await expect(meter.locator('.session-meter-cost')).toHaveText('~$0.0347')
  await expect(meter.getByRole('button', { name: 'Set rates' })).toHaveCount(0)
})

test('session meter highlights 75% amber and 90% red context thresholds without horizontal overflow across looks', async ({
  page,
}) => {
  await openWorkspace(page, {
    config: { max_characters: 200, max_request_bytes: 20_000 },
    answer: 'OK',
    usage: {
      input_tokens: 1_500,
      output_tokens: 500,
      total_tokens: 2_000,
      cached_tokens: 0,
      reasoning_tokens: 0,
    },
  })
  await send(page, 'Short check')

  const budget = page.locator('#context-budget')
  const tokens = page.locator('.session-meter-tokens')
  await expect(tokens).toHaveText('2k tokens')
  await expect(budget).not.toHaveClass(/warn-limit|near-limit/)

  // Turn 1 uses 13 chars ('Short check' + 'OK'); adding 147 chars hits 160 / 200 (80%).
  const box = page.getByRole('textbox', { name: 'Message' })
  await box.fill('x'.repeat(147))
  await expect(budget).toHaveClass(/warn-limit/)
  await expect(budget).not.toHaveClass(/near-limit/)
  await expect(budget.locator(':scope > summary')).toHaveText('80% context')

  // Adding 171 chars hits 184 / 200 (92%).
  await box.fill('x'.repeat(171))
  await expect(budget).toHaveClass(/near-limit/)
  await expect(budget).not.toHaveClass(/warn-limit/)
  await expect(budget.locator(':scope > summary')).toHaveText('92% context')

  for (const [look, scheme] of [
    ['classic', 'light'],
    ['classic', 'dark'],
    ['aurora', 'dark'],
    ['console', 'dark'],
  ] as const) {
    await page.emulateMedia({ colorScheme: scheme })
    await page.evaluate((nextLook) => {
      if (nextLook === 'classic')
        document.documentElement.removeAttribute('data-look')
      else document.documentElement.setAttribute('data-look', nextLook)
    }, look)
    const noOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    )
    expect(noOverflow).toBe(true)
  }
})

test('session meter hides token and cost segments in local preview mode', async ({
  page,
}) => {
  await openWorkspace(page, {
    preview: true,
    config: { max_characters: 40, max_request_bytes: 20_000 },
  })
  await expect(page.locator('#context-budget')).toHaveCount(0)
  await page.getByRole('textbox', { name: 'Message' }).fill('x'.repeat(24))

  const meter = page.locator('.session-meter')
  await expect(meter).toBeVisible()
  await expect(page.locator('#context-budget > summary')).toHaveText(
    '60% context',
  )
  await expect(meter.locator('.session-meter-tokens')).toHaveCount(0)
  await expect(meter.locator('.session-meter-cost')).toHaveCount(0)
  await expect(meter.getByRole('button', { name: 'Set rates' })).toHaveCount(0)
  await expect(meter.locator('.session-meter-last')).toHaveCount(0)
})
