import { type Page, expect, test } from '@playwright/test'
import { agent, openWorkspace } from './helpers/chat-lab'
import { landingActions, openBuild } from './helpers/navigation'

declare global {
  interface Window {
    __sseStream?: {
      acceptHeader: string | null
      push: (chunk: string) => void
      close: () => void
      aborted: boolean
    }
  }
}

async function installControlledSse(page: Page) {
  await page.addInitScript(() => {
    const originalFetch = window.fetch.bind(window)
    window.fetch = (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input.toString()
      if (url.endsWith('/api/reviews') && init?.method === 'POST') {
        const headers = new Headers(init.headers)
        const acceptHeader = headers.get('accept')
        const encoder = new TextEncoder()
        let controllerRef: ReadableStreamDefaultController<Uint8Array> | null =
          null
        const state = {
          acceptHeader,
          aborted: false,
          push(chunk: string) {
            controllerRef?.enqueue(encoder.encode(chunk))
          },
          close() {
            controllerRef?.close()
          },
        }
        window.__sseStream = state
        init.signal?.addEventListener('abort', () => {
          state.aborted = true
        })
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controllerRef = controller
          },
          cancel() {
            state.aborted = true
          },
        })
        return Promise.resolve(
          new Response(stream, {
            status: 200,
            headers: {
              'Content-Type': 'text/event-stream; charset=utf-8',
              'X-Correlation-ID': 'stream-req-1',
            },
          }),
        )
      }
      return originalFetch(input, init)
    }
  })
}

test('streams tool activity, live markdown deltas, and finalizes cleanly', async ({
  page,
}) => {
  await installControlledSse(page)
  await openWorkspace(page)

  await page.getByRole('textbox', { name: 'Message' }).fill('Review APP-1')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => window.__sseStream?.acceptHeader ?? null))
    .toContain('text/event-stream')

  // Live tool activity updates the waiting row before text starts streaming.
  await page.evaluate(() => {
    window.__sseStream!.push(
      'event: start\ndata: {"request_id":"stream-req-1"}\n\n' +
        'event: status\ndata: {"stage":"tool","tool":"lookup_support_account"}\n\n',
    )
  })
  await expect(page.locator('.chat-waiting')).toContainText(
    'Checking support account…',
  )

  // First token transitions smoothly into the live streaming assistant message.
  await page.evaluate(() => {
    window.__sseStream!.push(
      'event: delta\ndata: {"text":"**Budget missing.** "}\n\n',
    )
  })
  const live = page.locator('.assistant-message.is-streaming')
  await expect(live).toBeVisible()
  await expect(live).toContainText('Writing reply…')
  await expect(live.locator('.message-markdown strong')).toHaveText(
    'Budget missing.',
  )
  await expect(page.locator('.chat-waiting')).toHaveCount(0)

  // Subsequent chunks append live.
  await page.evaluate(() => {
    window.__sseStream!.push(
      'event: delta\ndata: {"text":"Add the budget table in Section 2."}\n\n',
    )
  })
  await expect(live).toContainText('Add the budget table in Section 2.')

  // Terminal done event replaces the live stream with the finalized turn.
  await page.evaluate((agentName) => {
    const done = {
      request_id: 'stream-req-1',
      status: 'completed',
      agent: agentName,
      text: '**Budget missing.** Add the budget table in Section 2.',
      receipts: [
        {
          tool: 'lookup_support_account',
          agent: 'customer-support-escalation-agent',
          call_id: 'call-1',
          verified: true,
          output: null,
        },
      ],
      elapsed_ms: 420,
      usage: {
        input_tokens: 100,
        output_tokens: 24,
        total_tokens: 124,
        cached_tokens: 0,
        reasoning_tokens: 0,
      },
    }
    window.__sseStream!.push(`event: done\ndata: ${JSON.stringify(done)}\n\n`)
    window.__sseStream!.close()
  }, agent.agent)

  await expect(live).toHaveCount(0)
  const finalized = page.locator('.assistant-message').last()
  await expect(finalized).toContainText('Add the budget table in Section 2.')
  const details = finalized.locator('.answer-details > summary')
  await expect(details).toContainText('Reply details')
  await expect(details).toContainText('Worked for 0.4s · Used 1 lookup')
})

test('a missing Markdown chunk keeps replies readable and reloads only on request', async ({
  page,
}) => {
  const chunk = '**/assets/MarkdownText-*.js'
  await page.route(chunk, (route) => route.fulfill({ status: 404 }))
  await installControlledSse(page)
  await openWorkspace(page)

  const editor = page.getByRole('textbox', { name: 'Message' })
  const send = page.getByRole('button', { name: 'Send message' })
  const reload = page.getByRole('button', { name: 'Reload Lab' })
  const text = `**Budget missing.**\n\n- ${'LongReference'.repeat(100)}`
  const missingChunk = page.waitForResponse(
    (response) =>
      response.url().includes('/assets/MarkdownText-') &&
      response.status() === 404,
  )
  await editor.fill('Review APP-1')
  await send.click()
  await missingChunk
  await expect(reload).toBeVisible()
  await expect(reload).toBeDisabled()
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__sseStream)))
    .toBe(true)
  await page.evaluate((reply) => {
    window.__sseStream!.push(
      `event: delta\ndata: ${JSON.stringify({ text: reply })}\n\n`,
    )
  }, text)

  const live = page.getByRole('article', { name: 'Live reply' })
  await expect(live.locator('.message-plain')).toHaveText(text)
  await page.evaluate(
    ({ reply, agentName }) => {
      const done = {
        request_id: 'stream-req-1',
        status: 'completed',
        agent: agentName,
        text: reply,
        receipts: [],
        elapsed_ms: 420,
      }
      window.__sseStream!.push(`event: done\ndata: ${JSON.stringify(done)}\n\n`)
      window.__sseStream!.close()
    },
    { reply: text, agentName: agent.agent },
  )
  await expect(live).toHaveCount(0)
  const plain = page.locator('.assistant-message .message-plain')
  await expect(plain).toHaveText(text)
  await expect(plain).toHaveCSS('white-space', 'pre-wrap')
  expect(
    await plain.evaluate(
      (element) => element.scrollWidth <= element.clientWidth,
    ),
  ).toBe(true)
  await expect(reload).toBeEnabled()

  await editor.fill('Keep my draft')
  const warning = page.waitForEvent('dialog')
  const click = reload.click()
  const dialog = await warning
  expect(dialog.type()).toBe('beforeunload')
  await dialog.dismiss()
  await click
  await expect(editor).toHaveValue('Keep my draft')

  await page.unroute(chunk)
  page.once('dialog', (next) => next.accept())
  await Promise.all([page.waitForEvent('framenavigated'), reload.click()])
  await expect(reload).toHaveCount(0)
  await editor.fill('Try the current build')
  await send.click()
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__sseStream)))
    .toBe(true)
  await page.evaluate(() => {
    window.__sseStream!.push(
      'event: delta\ndata: {"text":"**Budget missing.**"}\n\n',
    )
  })
  await expect(live.locator('.message-markdown strong')).toHaveText(
    'Budget missing.',
  )
})

test('hides agent-spec JSON while streaming in Agent Designer and shows the blueprint card on done', async ({
  page,
}) => {
  await installControlledSse(page)
  await openWorkspace(page, {
    config: {
      library_preview: {
        enabled: true,
        reason: null,
        agent: 'lab-library-preview',
      },
    },
    startup: true,
  })
  await expect(landingActions(page)).toBeVisible()
  await openBuild(page)
  await expect(page.locator('.chat-welcome h1')).toHaveText(
    'Design a new agent',
  )

  // The designer opens in Agent Designer mode (no specialist selected).
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('Design a renewal checklist helper')
  await page.getByRole('button', { name: 'Send message' }).click()

  await expect
    .poll(() => page.evaluate(() => Boolean(window.__sseStream)))
    .toBe(true)

  const spec = {
    name: 'Renewal Helper',
    summary: 'Builds a renewal checklist from a notice.',
    instructions: 'List every required item and due date.',
    inputs: 'Renewal notice',
    outputs: 'Checklist',
    tools_needed: [],
    human_decision: 'A caseworker approves eligibility.',
    closest_template: null,
  }

  // Stream prose + partial fence + open JSON block.
  await page.evaluate((payload) => {
    window.__sseStream!.push(
      'event: start\ndata: {"request_id":"designer-1"}\n\n' +
        'event: delta\ndata: {"text":"Here is a clean draft for your helper.\\n\\n```ag"}\n\n',
    )
    window.__sseStream!.push(
      `event: delta\ndata: ${JSON.stringify({ text: `ent-spec\n${JSON.stringify(payload).slice(0, 40)}` })}\n\n`,
    )
  }, spec)

  const live = page.locator('.assistant-message.is-streaming')
  await expect(live).toContainText('Here is a clean draft for your helper.')
  await expect(live).toContainText('Updating agent blueprint…')
  await expect(live).not.toContainText('agent-spec')
  await expect(live).not.toContainText('"name"')

  // Finalize with the full reply containing the complete spec block.
  await page.evaluate((payload) => {
    const fullText = `Here is a clean draft for your helper.\n\n\`\`\`agent-spec\n${JSON.stringify(payload)}\n\`\`\`\n`
    const done = {
      request_id: 'designer-1',
      status: 'completed',
      agent: 'lab-library-preview',
      text: fullText,
      receipts: [],
      elapsed_ms: 510,
      usage: null,
    }
    window.__sseStream!.push(`event: done\ndata: ${JSON.stringify(done)}\n\n`)
    window.__sseStream!.close()
  }, spec)

  await expect(live).toHaveCount(0)
  await expect(
    page.getByRole('heading', { name: 'Renewal Helper' }),
  ).toBeVisible()
})

test('surfaces mid-stream errors cleanly and aborts when Stop is clicked', async ({
  page,
}) => {
  await installControlledSse(page)
  await openWorkspace(page)

  // Mid-stream content safety error.
  await page.getByRole('textbox', { name: 'Message' }).fill('Check notice')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect
    .poll(() => page.evaluate(() => Boolean(window.__sseStream)))
    .toBe(true)

  await page.evaluate(() => {
    window.__sseStream!.push(
      'event: start\ndata: {"request_id":"err-req-1"}\n\n' +
        'event: delta\ndata: {"text":"Partial"}\n\n' +
        'event: error\ndata: {"error":"content_filtered","request_id":"err-req-1","status":400}\n\n',
    )
    window.__sseStream!.close()
  })

  await expect(page.locator('.chat-error')).toContainText('content safety')
  await expect(page.locator('.chat-error')).toContainText('err-req-1')
  await expect(page.locator('.assistant-message.is-streaming')).toHaveCount(0)

  // Retry, stream a chunk, then click Stop to abort the open stream.
  await page.getByRole('button', { name: 'Retry' }).click()
  await expect
    .poll(() => page.evaluate(() => window.__sseStream?.aborted === false))
    .toBe(true)

  await page.evaluate(() => {
    window.__sseStream!.push(
      'event: start\ndata: {"request_id":"stop-req-1"}\n\n' +
        'event: delta\ndata: {"text":"Working on it..."}\n\n',
    )
  })
  await expect(page.locator('.assistant-message.is-streaming')).toContainText(
    'Working on it...',
  )

  await page.getByRole('button', { name: 'Stop waiting' }).click()
  await expect
    .poll(() => page.evaluate(() => window.__sseStream?.aborted))
    .toBe(true)
  await expect(page.locator('.chat-error')).toContainText('Stopped waiting')
  await expect(page.locator('.assistant-message.is-streaming')).toHaveCount(0)
})
