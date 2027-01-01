import { type Locator, type Page, expect, test } from '@playwright/test'
import { fileURLToPath } from 'node:url'
import { createServer } from 'vite'
import { agent, openWorkspace, send } from './helpers/chat-lab'
import { openPerformance } from './helpers/navigation'

test('while waiting, Chat says what the agent returns and gives a calm time estimate after about 7 seconds', async ({
  page,
}) => {
  await page.clock.install()
  const state = await openWorkspace(page, { stalledReview: true })
  await expect(page.locator('.assistant-waiting')).toHaveCount(0)
  await page.getByRole('textbox', { name: 'Message' }).fill('Synthetic request')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.requests.length).toBe(1)
  const waiting = page
    .getByRole('status')
    .filter({ hasText: 'working on your request' })
  await waiting.getByText('What to expect').click()
  await expect(waiting).toContainText("You'll get:")
  await expect(waiting).toContainText(agent.guidance!.output)
  await expect(waiting).toHaveAttribute('aria-live', 'polite')
  const slow = waiting.locator('.turn-waiting-slow')
  await expect(slow).toHaveText('')
  const heightBefore = (await waiting.boundingBox())!.height
  await page.clock.runFor(5000)
  await expect(slow).toHaveText('')
  await page.clock.runFor(3000)
  await expect(slow).toHaveText(
    'The first answer from a cold agent usually takes 10 to 20 seconds; follow-ups are faster.',
  )
  // The line was already reserved, so the hint appearing moves nothing.
  expect((await waiting.boundingBox())!.height).toBe(heightBefore)
  await page.clock.runFor(25000)
  await expect(waiting).toContainText('Still working')
  await expect(waiting).toContainText(agent.guidance!.output)
  await expect(
    waiting.locator('[aria-hidden="true"]').filter({ hasText: /^\d+s$/ }),
  ).toHaveCount(1)
})

test('the answer formatter loads on the first Send and formats the answer', async ({
  page,
}) => {
  const scripts: string[] = []
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname
    if (/\/assets\/MarkdownText-[\w-]+\.js$/.test(path)) scripts.push(path)
  })
  await openWorkspace(page, {
    answer:
      '**Budget missing.**\n\n| Item | Status |\n| --- | --- |\n| Budget | Missing |',
  })
  expect(scripts).toHaveLength(0)
  await send(page)
  const answer = page.locator('.message-markdown').first()
  await expect(answer.locator('strong')).toHaveText('Budget missing.')
  await expect(answer.locator('table tbody tr')).toHaveCount(1)
  expect(scripts).toHaveLength(1)
})

test('the answer stays readable if the formatter cannot load', async ({
  page,
}) => {
  await page.route('**/assets/MarkdownText-*.js', (route) => route.abort())
  await openWorkspace(page, { answer: 'Budget missing in Section 1.' })
  await send(page)
  await expect(page.locator('.message-markdown .message-plain')).toHaveText(
    'Budget missing in Section 1.',
  )
})

test('a long answer opens at its start while a short one stays fully in view', async ({
  page,
}) => {
  const long = [
    '# Long sample answer',
    ...Array.from(
      { length: 60 },
      (_, index) => `Line ${index + 1} of the sample answer.`,
    ),
  ].join('\n\n')
  await openWorkspace(page, {
    answers: ['Section 1 is missing a budget.', long],
  })
  const answers = page.locator('.assistant-message')
  await send(page)
  await expect(answers).toHaveCount(1)
  await expect(answers.last()).toBeInViewport({ ratio: 1 })

  await send(page, 'Review a second synthetic request')
  await expect(answers).toHaveCount(2)
  const gap = (selector: string) =>
    page.evaluate((target) => {
      const top = (selector: string) => {
        const found = document.querySelectorAll(selector)
        return found[found.length - 1].getBoundingClientRect().top
      }
      return Math.round(top(target) - top('.conversation-scroll'))
    }, selector)
  // The view opens on the question, so the start of the answer sits just
  // below it.
  await expect.poll(() => gap('.user-message')).toBeGreaterThanOrEqual(0)
  await expect.poll(() => gap('.user-message')).toBeLessThanOrEqual(24)
  await expect.poll(() => gap('.assistant-message')).toBeLessThanOrEqual(200)
  await expect(
    page.getByRole('heading', { name: 'Long sample answer' }),
  ).toBeInViewport()
  await expect(
    page.getByText('Line 60 of the sample answer.', { exact: true }),
  ).not.toBeInViewport()
})
test('a long question collapses to a few lines and opens on request', async ({
  page,
}) => {
  const question = Array.from(
    { length: 15 },
    (_, index) => `Synthetic requirement line ${index + 1}.`,
  ).join('\n')
  await openWorkspace(page)
  await send(page, question)
  const bubble = page.locator('.user-message').last()
  const text = bubble.locator('p')
  const toggle = bubble.getByRole('button', { name: 'Show more' })
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  const collapsed = (await text.boundingBox())!.height
  expect(collapsed).toBeLessThan(140)
  await expect(bubble).toContainText('Synthetic requirement line 15.')
  await toggle.click()
  const expanded = (await text.boundingBox())!.height
  expect(expanded).toBeGreaterThan(collapsed * 2)
  await bubble.getByRole('button', { name: 'Show less' }).click()
  await expect(text).toHaveClass(/collapsed/)

  await page.getByRole('textbox', { name: 'Message' }).fill('Short')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(2)
  await expect(
    page.locator('.user-message').last().getByRole('button'),
  ).toHaveCount(0)
  // The last line of the newest answer clears the message box.
  const clearance = await page.evaluate(() => {
    const scroll = document.querySelector('.conversation-scroll')!
    scroll.scrollTop = scroll.scrollHeight
    const answers = document.querySelectorAll('.assistant-message')
    return (
      scroll.getBoundingClientRect().bottom -
      answers[answers.length - 1].getBoundingClientRect().bottom
    )
  })
  expect(clearance).toBeGreaterThanOrEqual(24)
})

test('stop waiting does not automatically retry', async ({ page }) => {
  const state = await openWorkspace(page, { stalledReview: true })
  await page.getByRole('textbox', { name: 'Message' }).fill('Synthetic request')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.requests.length).toBe(1)
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue('')
  await page.getByRole('button', { name: 'Stop waiting' }).click()
  await expect(page.getByRole('alert')).toContainText('Stopped waiting')
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
    'Synthetic request',
  )
  expect(state.requests).toHaveLength(1)
})

test('a busy model asks the visitor to wait instead of blaming the connection', async ({
  page,
}) => {
  const state = await openWorkspace(page, { busyReview: true })
  await page.getByRole('textbox', { name: 'Message' }).fill('Synthetic request')
  await page.getByRole('button', { name: 'Send message' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('The Lab is busy right now.')
  const techDetails = alert.locator('.chat-error-details')
  await expect(techDetails).not.toHaveAttribute('open', '')
  await techDetails.locator('summary').click()
  await expect(techDetails).toContainText('Reference: request-busy')
  await expect(alert).not.toContainText(/connectivity|managed-identity/i)
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
    'Synthetic request',
  )
  expect(state.requests).toHaveLength(1)
})

test('a busy reply counts down its Retry-After, then unlocks Retry', async ({
  page,
}) => {
  await page.clock.install()
  const state = await openWorkspace(page, { busyOnce: true })
  await page.getByRole('textbox', { name: 'Message' }).fill('Synthetic request')
  await page.getByRole('button', { name: 'Send message' }).click()
  const retry = page.getByRole('alert').getByRole('button', { name: 'Retry' })
  await expect(retry).toBeDisabled()
  await expect(retry).toContainText('in 12s')
  await page.clock.runFor(5000)
  await expect(retry).toContainText('in 7s')
  await expect(retry).toBeDisabled()
  await page.clock.runFor(7000)
  await expect(retry).toBeEnabled()
  await expect(retry).not.toContainText(/\d+s/)
  expect(state.requests).toHaveLength(1)
})

test('a blocked request explains the 403 plainly, tucks x-azure-ref in Technical details, and Copy details copies both', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const state = await openWorkspace(page, { blockedReview: true })
  await page.getByRole('textbox', { name: 'Message' }).fill('Synthetic request')
  await page.getByRole('button', { name: 'Send message' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('security filter or your sign-in session')
  await expect(alert).not.toContainText('Request failed (HTTP 403)')
  const techDetails = alert.locator('.chat-error-details')
  await expect(techDetails).not.toHaveAttribute('open', '')
  await techDetails.locator('summary').click()
  await expect(techDetails).toContainText('Reference: azure-ref-123')
  await alert.getByRole('button', { name: 'Copy details' }).click()
  const copied = await page.evaluate(() => navigator.clipboard.readText())
  expect(copied).toContain('HTTP 403')
  expect(copied).toContain('Reference: azure-ref-123')
  expect(state.requests).toHaveLength(1)
})

test('Send clears the box, a failure restores it, and Retry resends it', async ({
  page,
}) => {
  await page.clock.install()
  const state = await openWorkspace(page, { busyOnce: true })
  const box = page.getByRole('textbox', { name: 'Message' })
  await box.fill('Synthetic request')
  await page.getByRole('button', { name: 'Send message' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('The Lab is busy right now')
  await expect(box).toHaveValue('Synthetic request')
  await expect(page.locator('.user-message')).toHaveCount(0)
  await expect(page.locator('.assistant-message')).toHaveCount(0)
  await page.clock.runFor(12001)
  await alert.getByRole('button', { name: 'Retry' }).click()
  await expect(page.locator('.assistant-message')).toHaveCount(1)
  await expect(page.locator('.user-message')).toHaveCount(1)
  await expect(box).toHaveValue('')
  await expect(alert).toHaveCount(0)
  expect(state.requests).toHaveLength(2)
  expect(state.requests[1].history).toEqual([])
})

for (const [reason, text] of [
  ['daily_limit_caller', 'You’ve used your turns for today'],
  ['daily_limit_lab', 'The Lab has used all of its turns for today'],
  ['lab_paused', 'The Lab is paused by its owner'],
] as const) {
  test(`a ${reason} reply says so plainly, with no busy countdown`, async ({
    page,
  }) => {
    const state = await openWorkspace(page, { limitReview: reason })
    const box = page.getByRole('textbox', { name: 'Message' })
    await box.fill('Synthetic request')
    await page.getByRole('button', { name: 'Send message' }).click()
    const alert = page.getByRole('alert')
    await expect(alert).toContainText(text)
    await expect(alert).not.toContainText('The Lab is busy right now')
    await expect(alert.getByRole('button', { name: 'Retry' })).toBeEnabled()
    await expect(
      alert.getByRole('button', { name: 'Retry' }),
    ).not.toContainText(/\d+s/)
    await expect(box).toHaveValue('Synthetic request')
    expect(state.requests).toHaveLength(1)
  })
}

test('non-JSON gateway errors say what happened without exposing parsing details', async ({
  page,
}) => {
  const state = await openWorkspace(page, { gatewayError: true })
  await page.getByRole('textbox', { name: 'Message' }).fill('Synthetic request')
  await page.getByRole('button', { name: 'Send message' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText(
    'took too long to respond or is temporarily unavailable',
  )
  await expect(alert).toContainText('try again')
  await expect(alert).not.toContainText(/JSON|token/i)
  await expect(page.getByRole('textbox', { name: 'Message' })).toHaveValue(
    'Synthetic request',
  )
  expect(state.requests).toHaveLength(1)
})

test('UTF-8 byte limit prevents an oversized request', async ({ page }) => {
  const state = await openWorkspace(page)
  await page
    .getByRole('textbox', { name: 'Message' })
    .fill('\u20ac'.repeat(22000))
  await expect(
    page.getByRole('button', { name: 'Send message' }),
  ).toBeDisabled()
  await expect(page.getByRole('alert')).toContainText(
    'Request byte limit exceeded',
  )
  expect(state.requests).toHaveLength(0)
})

test('review deadline is distinct from Stop and does not retry', async ({
  page,
}) => {
  await page.clock.install()
  const state = await openWorkspace(page, {
    stalledReview: true,
    config: { review_timeout_ms: 5000 },
  })
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Synthetic review')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.requests.length).toBe(1)
  await page.clock.runFor(5001)
  await expect(page.getByRole('alert')).toContainText('Request timed out')
  await expect(page.getByRole('button', { name: 'Send message' })).toBeEnabled()
  await openPerformance(page)
  await expect(
    page.getByRole('cell', { name: 'timed-out', exact: true }),
  ).toBeVisible()
  expect(state.requests).toHaveLength(1)
})

test('continuation previews context and leaves saved source unchanged', async ({
  page,
}, testInfo) => {
  const state = await openWorkspace(page, { config: { max_history_turns: 0 } })
  await send(page)
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect(
    page.getByText('Saved / shared', { exact: true }).filter({ visible: true }),
  ).toBeVisible()
  const source = JSON.stringify(state.document)
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Next synthetic question')
  await expect(page.getByRole('alert')).toContainText(
    'Conversation turn limit reached',
  )
  await page.getByRole('button', { name: 'Continue in a new chat' }).click()
  const dialog = page.getByRole('dialog', {
    name: 'Continue in a new chat',
  })
  await expect(dialog).toBeVisible()
  await expect(
    dialog.getByRole('textbox', { name: 'Carry-over draft' }),
  ).toContainText('Previous reply (unverified context)')
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue('Next synthetic question')
  await page.getByRole('button', { name: 'Continue in a new chat' }).click()
  await dialog
    .getByRole('textbox', { name: 'Carry-over draft' })
    .fill('Reviewed carry-over context')
  await page.screenshot({ path: testInfo.outputPath('continuation.png') })
  await dialog
    .getByRole('button', { name: 'Start new chat', exact: true })
    .click()
  await expect(dialog).not.toBeVisible()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue('Reviewed carry-over context')
  await expect(page.getByRole('button', { name: 'Send message' })).toBeEnabled()
  expect(state.requests).toHaveLength(1)
  expect(JSON.stringify(state.document)).toBe(source)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => state.requests.length).toBe(2)
  expect(state.requests[1].history).toEqual([])
  expect(state.requests[1].thread).not.toBe(state.requests[0].thread)
})

async function openContinuation(page: Page) {
  await openWorkspace(page)
  await send(page)
  const opener = page.getByRole('button', {
    name: 'Continue in a new chat',
  })
  await opener.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', {
    name: 'Continue in a new chat',
  })
  await expect(dialog).toBeVisible()
  return { opener, dialog }
}

const closers: [string, (page: Page, dialog: Locator) => Promise<void>][] = [
  ['Escape', (page) => page.keyboard.press('Escape')],
  [
    'Cancel',
    (_, dialog) =>
      dialog.getByRole('button', { name: 'Cancel', exact: true }).click(),
  ],
  [
    'the close button',
    (_, dialog) =>
      dialog.getByRole('button', { name: 'Close continuation' }).click(),
  ],
]
for (const [name, close] of closers) {
  test(`closing the continuation with ${name} puts focus back on its button`, async ({
    page,
  }) => {
    const { opener, dialog } = await openContinuation(page)
    await close(page, dialog)
    await expect(dialog).toHaveCount(0)
    await expect(opener).toBeFocused()
  })
}

test('starting the new chat from the continuation puts focus in the message box', async ({
  page,
}) => {
  const { dialog } = await openContinuation(page)
  await dialog
    .getByRole('button', { name: 'Start new chat', exact: true })
    .click()
  await expect(dialog).toHaveCount(0)
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeFocused()
})

test('optional onInspectTrace hooks render and invoke callbacks across ConversationTurn, ChatConversation, ChatError, and RequestLog', async ({
  page,
}) => {
  const frontendRoot = fileURLToPath(new URL('..', import.meta.url))
  const harnessModule = `
import React from 'react'
import { createRoot } from 'react-dom/client'
import '/src/chat.css'
import { ChatConversation } from '/src/ChatConversation.tsx'
import { ChatError, TraceInspectProvider } from '/src/ChatError.tsx'
import { ConversationTurn } from '/src/ConversationTurn.tsx'
import { RequestLog } from '/src/RequestLog.tsx'

const noop = () => {}
const recorded = []
window.__traceEvents = recorded
const record = (source) => (ref) => recorded.push({ source, ref })

const liveTurn = {
  question: 'Check escalation SLA',
  result: {
    text: 'Escalation required.',
    agent: 'support-escalation',
    request_id: 'req-live-42',
    elapsed_ms: 820,
    receipts: [],
    usage: { input_tokens: 100, output_tokens: 40, total_tokens: 140 },
  },
}

const storedTurn = {
  ...liveTurn,
  stored: true,
  result: { ...liveTurn.result, request_id: 'req-stored-99' },
}

const failure = {
  message: 'Upstream request timed out.',
  reference: 'azure-ref-999',
  details: 'HTTP 504\\nReference: azure-ref-999',
}

const measurement = {
  id: 'meas-7',
  at: Date.UTC(2026, 3, 15, 12, 0, 0),
  agent: 'Customer Support',
  outcome: 'failed',
  duration: 1450,
  reference: 'azure-ref-999',
  message: 'Upstream timeout',
}

const sampleAgent = {
  id: 'customer-support-escalation',
  label: 'Customer Support',
  role: 'Support triage',
  description: 'Triages support requests.',
  starter: 'Help me triage.',
  agent_kind: 'hosted',
  tools: { lookup_case: 'cases', check_sla: 'sla' },
}

const conversationStub = {
  selected: sampleAgent.id,
  draft: 'Retry this prompt',
  seed: '',
  turns: [liveTurn],
  pending: '',
  streaming: null,
  turnStartedAt: null,
  busy: false,
  error: failure,
  saved: null,
  dirty: false,
  activeDemo: null,
  importedBlueprint: null,
  setDraft: noop,
  setTurns: noop,
  setDirty: noop,
  setPending: noop,
  setError: noop,
  setActiveDemo: noop,
  prefill: noop,
}

const limitsStub = {
  characters: 17,
  requestBytes: 17,
  contextUsage: null,
  limitReasons: [],
}

function Harness() {
  const editorRef = React.useRef(null)
  const bottomRef = React.useRef(null)
  const latestRef = React.useRef(null)

  return React.createElement(
    'div',
    null,
    React.createElement(
      'section',
      { 'data-testid': 'turn-without-hook' },
      React.createElement(ConversationTurn, {
        turn: liveTurn,
        label: 'Customer Support',
        agentName: 'support-escalation',
        onCopy: noop,
        onRate: noop,
      }),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'turn-with-hook' },
      React.createElement(ConversationTurn, {
        turn: liveTurn,
        label: 'Customer Support',
        agentName: 'support-escalation',
        onCopy: noop,
        onRate: noop,
        onInspectTrace: record('turn'),
      }),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'turn-stored-with-hook' },
      React.createElement(ConversationTurn, {
        turn: storedTurn,
        label: 'Customer Support',
        agentName: 'support-escalation',
        onCopy: noop,
        onRate: noop,
        onInspectTrace: record('stored-turn'),
      }),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'turn-unmeasured-with-hook' },
      React.createElement(
        TraceInspectProvider,
        { value: record('unmeasured-turn'), available: () => false },
        React.createElement(ConversationTurn, {
          turn: liveTurn,
          label: 'Customer Support',
          agentName: 'support-escalation',
          onCopy: noop,
          onRate: noop,
        }),
      ),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'error-without-hook' },
      React.createElement(ChatError, {
        failure,
        onRetry: noop,
        onDismiss: noop,
        onCopy: noop,
      }),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'error-with-hook' },
      React.createElement(ChatError, {
        failure,
        onRetry: noop,
        onDismiss: noop,
        onCopy: noop,
        onInspectTrace: record('error'),
      }),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'conversation-with-hook' },
      React.createElement(ChatConversation, {
        active: true,
        config: null,
        agent: sampleAgent,
        conversation: conversationStub,
        design: { turns: [], busy: false },
        historyBusy: false,
        isPreview: false,
        presenting: false,
        clean: false,
        agentLabels: {},
        agentNotice: '',
        previewNotice: '',
        welcomeInProgress: false,
        limits: limitsStub,
        editor: editorRef,
        bottom: bottomRef,
        latestAnswer: latestRef,
        onFreshDemo: noop,
        onCopy: noop,
        onPrompt: noop,
        onSubmit: noop,
        onTryAgain: noop,
        onFollowUp: noop,
        onStop: noop,
        onContinue: noop,
        onInspectTrace: record('conversation'),
      }),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'log-without-hook' },
      React.createElement(RequestLog, {
        measurements: [measurement],
        preview: false,
        onCopy: noop,
      }),
    ),
    React.createElement(
      'section',
      { 'data-testid': 'log-with-hook' },
      React.createElement(RequestLog, {
        measurements: [measurement],
        preview: false,
        onCopy: noop,
        onInspectTrace: record('log'),
      }),
    ),
  )
}

createRoot(document.getElementById('root')).render(React.createElement(Harness))
`

  const server = await createServer({
    root: frontendRoot,
    logLevel: 'silent',
    server: { host: '127.0.0.1', port: 0, strictPort: false },
    plugins: [
      {
        name: 'trace-hooks-harness',
        resolveId(id) {
          if (id === '/__trace-hooks-harness__.js')
            return '\0trace-hooks-harness.js'
        },
        load(id) {
          if (id === '\0trace-hooks-harness.js') return harnessModule
        },
        configureServer(devServer) {
          devServer.middlewares.use((req, res, next) => {
            if (req.url === '/__trace-hooks-harness__') {
              void devServer
                .transformIndexHtml(
                  req.url,
                  '<!doctype html><html><head><title>Trace Hooks Harness</title></head><body><div id="root"></div><script type="module" src="/__trace-hooks-harness__.js"></script></body></html>',
                )
                .then((html) => {
                  res.setHeader('Content-Type', 'text/html; charset=utf-8')
                  res.end(html)
                })
                .catch(next)
              return
            }
            next()
          })
        },
      },
    ],
  })

  const pageErrors: string[] = []
  page.on('pageerror', (err) => pageErrors.push(err.message))

  try {
    await server.listen()
    const address = server.httpServer?.address()
    if (!address || typeof address === 'string') {
      throw new Error('Failed to start trace-hooks Vite harness server')
    }
    await page.goto(`http://127.0.0.1:${address.port}/__trace-hooks-harness__`)

    // ConversationTurn: absent without hook, visible on live turns, hidden on stored turns.
    const turnWithout = page.getByTestId('turn-without-hook')
    await turnWithout.locator('.answer-details > summary').click()
    await expect(
      turnWithout.getByRole('button', { name: 'Watch this request' }),
    ).toHaveCount(0)

    const turnWith = page.getByTestId('turn-with-hook')
    await turnWith.locator('.answer-details > summary').click()
    await turnWith.getByRole('button', { name: 'Watch this request' }).click()

    const turnStored = page.getByTestId('turn-stored-with-hook')
    await turnStored.locator('.answer-details > summary').click()
    await expect(
      turnStored.getByRole('button', { name: 'Watch this request' }),
    ).toHaveCount(0)

    // ChatError: Diagnose on live map absent without hook, rendered and wired with hook.
    const errorWithout = page.getByTestId('error-without-hook')
    // A reply with no request measured in this tab never opens a different request on the map.
    const turnUnmeasured = page.getByTestId('turn-unmeasured-with-hook')
    await turnUnmeasured.locator('.answer-details > summary').click()
    await expect(
      turnUnmeasured.getByRole('button', { name: 'Watch this request' }),
    ).toHaveCount(0)

    await expect(
      errorWithout.getByRole('button', { name: 'Diagnose on live map' }),
    ).toHaveCount(0)
    await expect(
      errorWithout.getByRole('button', { name: 'Retry', exact: true }),
    ).toBeVisible()

    const errorWith = page.getByTestId('error-with-hook')
    await errorWith
      .getByRole('button', { name: 'Diagnose on live map' })
      .click()

    // ChatConversation threads onInspectTrace into both ConversationTurn and active ChatError.
    const conversationWith = page.getByTestId('conversation-with-hook')
    await conversationWith.locator('.answer-details > summary').click()
    await conversationWith
      .getByRole('button', { name: 'Watch this request' })
      .click()
    await conversationWith
      .getByRole('button', { name: 'Diagnose on live map' })
      .click()

    // RequestLog: 7 columns without hook, 8 columns (Trace last) with hook.
    const logWithout = page.getByTestId('log-without-hook')
    await expect(logWithout.locator('thead th')).toHaveCount(7)
    await expect(
      logWithout.getByRole('button', { name: 'Trace', exact: true }),
    ).toHaveCount(0)

    const logWith = page.getByTestId('log-with-hook')
    await expect(logWith.locator('thead th')).toHaveCount(8)
    await expect(logWith.locator('thead th').nth(3)).toHaveText('Elapsed')
    await expect(logWith.locator('thead th').nth(4)).toHaveText('Tokens')
    await expect(logWith.locator('thead th').nth(7)).toHaveText('Trace')
    await logWith.getByRole('button', { name: 'Trace', exact: true }).click()

    const events = await page.evaluate(
      () =>
        (
          window as unknown as {
            __traceEvents: Array<{ source: string; ref?: string }>
          }
        ).__traceEvents,
    )
    expect(events).toEqual([
      { source: 'turn', ref: 'req-live-42' },
      { source: 'error', ref: 'azure-ref-999' },
      { source: 'conversation', ref: 'req-live-42' },
      { source: 'conversation', ref: 'azure-ref-999' },
      { source: 'log', ref: 'meas-7' },
    ])
    expect(pageErrors).toEqual([])
  } finally {
    await server.close()
  }
})
