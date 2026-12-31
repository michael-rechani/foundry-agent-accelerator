import { type Page, expect } from '@playwright/test'
import { guidedReview } from '../fixtures'
import { catalog } from './catalog'
import { labConfig, modeFor } from './lab-config'
import { mockApi } from './mock-api'
import { openSection, workspaceNav } from './navigation'
import { type Receipt, type Turn } from '../../src/conversation-types'
import { type Config } from '../../src/workspace-config'

export const agent = {
  ...guidedReview,
  prompts: [
    {
      label: 'Check against a checklist',
      text: 'Synthetic configured starter',
    },
  ],
}
type Document = {
  id: string
  _etag: string
  title: string
  agent_id: string
  updated_at: string
  turns: Turn[]
}
export type HealthReply = { status?: number; body?: unknown; html?: boolean }
export const healthy: HealthReply = {
  body: { status: 'ready', foundry: 'ready', cosmos: 'ready' },
}

export async function openWorkspace(
  page: Page,
  options: {
    // One reply for every check, or one per check with the last repeated.
    health?: HealthReply | HealthReply[]
    conflict?: boolean
    stalledHistory?: boolean
    stalledReview?: boolean
    // Hold the reply until state.release() is called.
    holdReview?: boolean
    busyReview?: boolean
    // Busy only for the first send, so a Retry can succeed.
    busyOnce?: boolean
    // Busy only for this one send (1 = first), so later sends succeed.
    busyOn?: number
    // The owner's spending protections: a daily turn limit, or the Lab paused.
    limitReview?: 'daily_limit_caller' | 'daily_limit_lab' | 'lab_paused'
    gatewayError?: boolean
    // A Front Door block: no body, only the x-azure-ref header.
    blockedReview?: boolean
    preview?: boolean
    startup?: true | 'stalled' | 'invalid' | 'invalid-guidance' | 'failed'
    config?: Partial<Config>
    receipts?: Receipt[]
    usage?: unknown
    modelObservation?: unknown
    elapsedMs?: number
    routing?: unknown
    timings?: unknown
    answer?: string
    answers?: string[]
  } = {},
) {
  const config = labConfig({
    mode: modeFor(options.preview),
    agents: [agent],
    default_agent: agent.id,
    history_enabled: !options.preview,
    ...options.config,
  })
  const state = {
    release: () => {},
    configRequests: 0,
    healthRequests: 0,
    healthUrls: [] as string[],
    document: null as Document | null,
    requests: [] as {
      agent_id: string
      input: string
      history: { role: string; content: string }[]
      thread: string
    }[],
    saves: [] as { turns: Turn[] }[],
    updates: [] as string[],
    deletes: [] as string[],
  }
  await mockApi(page, async ({ route, request, path, respond }) => {
    if (path === '/api/config') {
      state.configRequests++
      if (state.configRequests === 1) {
        if (options.startup === 'stalled') return
        if (options.startup === 'invalid')
          return respond({ ...config, max_request_bytes: null })
        if (options.startup === 'invalid-guidance')
          return respond({
            ...config,
            agents: [{ ...agent, guidance: { input: 'Incomplete guide' } }],
          })
        if (options.startup === 'failed')
          return respond({ error: 'unavailable' }, 503)
      }
      return respond(config)
    }
    if (path === '/api/health/dependencies') {
      state.healthRequests++
      state.healthUrls.push(request.url())
      const replies = [options.health ?? healthy].flat()
      const reply = replies[Math.min(state.healthRequests, replies.length) - 1]
      if (reply.html)
        return route.fulfill({
          status: reply.status ?? 502,
          contentType: 'text/html',
          body: '<html><body>Bad Gateway</body></html>',
        })
      return respond(reply.body, reply.status ?? 200)
    }
    if (path === '/api/reviews') {
      state.requests.push(request.postDataJSON())
      if (options.stalledReview) return
      if (options.holdReview)
        await new Promise<void>((resolve) => {
          state.release = resolve
        })
      if (
        options.busyReview ||
        (options.busyOnce && state.requests.length === 1) ||
        state.requests.length === options.busyOn
      )
        return route.fulfill({
          status: 429,
          headers: { 'Retry-After': '12' },
          json: { error: 'busy', request_id: 'request-busy' },
        })
      if (options.blockedReview)
        return route.fulfill({
          status: 403,
          headers: { 'x-azure-ref': 'azure-ref-123' },
          body: '',
        })
      if (options.limitReview)
        return route.fulfill({
          status: options.limitReview === 'lab_paused' ? 503 : 429,
          headers: { 'Retry-After': '3600' },
          json: { error: options.limitReview, request_id: 'request-limit' },
        })
      if (options.gatewayError)
        return route.fulfill({
          status: 502,
          contentType: 'text/html',
          body: '<html><body>Bad Gateway</body></html>',
        })
      if (options.preview) return respond({ error: 'preview_only' }, 503)
      const selected = state.requests[state.requests.length - 1].agent_id
      return respond({
        request_id: `request-${state.requests.length}`,
        status: 'completed',
        agent:
          (selected.startsWith('library-')
            ? config.library_preview?.agent
            : config.agents.find((item) => item.id === selected)?.agent) ??
          agent.agent,
        text:
          options.answers?.[state.requests.length - 1] ??
          options.answer ??
          'Section 1 is missing a budget.',
        elapsed_ms: options.elapsedMs ?? 1000,
        ...(options.usage !== undefined ? { usage: options.usage } : {}),
        ...(options.modelObservation !== undefined
          ? { model_observation: options.modelObservation }
          : {}),
        ...(options.routing !== undefined ? { routing: options.routing } : {}),
        ...(options.timings !== undefined ? { timings: options.timings } : {}),
        receipts: options.receipts ?? [
          {
            tool: 'lookup_support_account',
            call_id: 'call-1',
            verified: true,
            agent: 'customer-support-escalation-agent',
            output: 'Account tier: Enterprise Premier.',
          },
        ],
      })
    }
    if (path === '/api/conversations' && request.method() === 'GET') {
      if (options.stalledHistory) return
      return respond({
        items: state.document ? [state.document] : [],
        cursor: null,
      })
    }
    if (path === '/api/agent-templates' && request.method() === 'GET')
      return respond(catalog)
    if (
      path.startsWith('/api/conversations') &&
      ['POST', 'PUT'].includes(request.method())
    ) {
      const body = request.postDataJSON()
      state.saves.push(body)
      if (request.method() === 'PUT') {
        state.updates.push(request.headers()['if-match'])
        if (options.conflict)
          return respond({ error: 'conversation_changed' }, 409)
      }
      state.document = {
        ...body,
        id: 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee',
        _etag: request.method() === 'PUT' ? 'v2' : 'v1',
        title: body.turns[0].question,
        updated_at: '2026-09-05T00:00:00Z',
      }
      return respond(state.document)
    }
    if (state.document && path.endsWith(state.document.id)) {
      if (request.method() === 'DELETE') {
        state.deletes.push(request.headers()['if-match'])
        state.document = null
        return respond({ deleted: true })
      }
      return respond(state.document)
    }
    return respond({ error: 'unexpected_test_request' }, 404)
  })
  await page.goto('/#chat')
  if (options.startup) await expect.poll(() => state.configRequests).toBe(1)
  else if (options.preview) {
    await expect(page.locator('.chat-welcome h1')).toBeVisible()
  } else if (config.auto_route?.enabled) {
    // Chat opens on one agent; Auto-Route is an explicit choice.
    await chooseAutoRoute(page)
  } else
    await expect(page.locator('.agent-picker')).toContainText(
      config.agents.find((item) => item.id === config.default_agent)!.label,
    )
  return state
}

export async function chooseAutoRoute(page: Page) {
  const picker = page.locator('.agent-picker')
  await expect(picker).toBeEnabled()
  await picker.click()
  await page
    .getByRole('dialog', { name: 'Choose an agent' })
    .getByRole('button', { name: /Auto-route/ })
    .click()
  await expect(picker.locator('.agent-name')).toHaveText('Auto-route')
}

export async function send(page: Page, text = 'Review synthetic APP-1') {
  await page.getByRole('textbox', { name: 'Message' }).fill(text)
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(
    page.getByRole('button', { name: 'Save to shared history' }),
  ).toBeEnabled()
}

export async function openOverview(page: Page) {
  await openSection(page, 'Developer tools')
  await workspaceNav(page)
    .getByRole('button', { name: 'Operations', exact: true })
    .click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Operations' }),
  ).toBeVisible()
}

export const serviceStatus = (page: Page, service: string) =>
  page
    .locator('.operations-services tbody tr')
    .filter({
      has: page.getByRole('rowheader', { name: service, exact: true }),
    })
    .locator('.operations-status')

export const labStatus = (page: Page) =>
  page.locator('.metric-strip-4 > div').first().locator('strong')

// Opens the closed "Details" disclosure on the latest answer.
export const openDetails = async (page: Page) => {
  const panel = page.locator('.answer-details').last()
  if ((await panel.getAttribute('open')) === null) {
    await panel.locator(':scope > summary').click()
  }
  return panel
}

export const openSteps = async (page: Page) => {
  const panel = await openDetails(page)
  return panel.getByRole('list', { name: 'How I got this' })
}
