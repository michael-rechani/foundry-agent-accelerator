import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import { openCreation } from './helpers/creation-lab'

type FakeSpeechState = {
  starts: number
  stops: number
  aborts: number
  continuous: boolean | null
  interimResults: boolean | null
}

type SpeechChunk = [transcript: string, isFinal: boolean, confidence?: number]

type FakeSpeechWindow = {
  __voiceAuthor?: {
    state: FakeSpeechState
    heard: (chunks: SpeechChunk[]) => void
    fail: (error: string) => void
    end: () => void
  }
}

// Start without stored choices, as a first-time visitor would.
test.use({ storageState: { cookies: [], origins: [] } })

const baseSpec = {
  name: 'Renewal Checklist Helper',
  summary: 'Turns a renewal notice into a short checklist.',
  instructions:
    'List what the person must send before the renewal date.\nFlag any missing signatures.',
  inputs: 'A renewal notice',
  outputs: 'A checklist',
  tools_needed: ['CRM'],
  human_decision: 'A caseworker decides eligibility.',
  closest_template: 'document-intake',
}

const designerAnswer = `Here is the idea.\n\n\`\`\`agent-spec\n${JSON.stringify(baseSpec)}\n\`\`\`\n`

async function fakeSpeech(page: Page, supported = true) {
  await page.addInitScript((available) => {
    const state: FakeSpeechState = {
      starts: 0,
      stops: 0,
      aborts: 0,
      continuous: null,
      interimResults: null,
    }
    if (!available) {
      delete (window as unknown as Record<string, unknown>).SpeechRecognition
      delete (window as unknown as Record<string, unknown>)
        .webkitSpeechRecognition
      return
    }
    type Instance = {
      lang: string
      continuous: boolean
      interimResults: boolean
      onresult: ((event: unknown) => void) | null
      onerror: ((event: unknown) => void) | null
      onend: (() => void) | null
      start: () => void
      stop: () => void
      abort: () => void
    }
    const recognizers: Instance[] = []
    class MockSpeechRecognition implements Instance {
      lang = ''
      continuous = false
      interimResults = false
      onresult: ((event: unknown) => void) | null = null
      onerror: ((event: unknown) => void) | null = null
      onend: (() => void) | null = null
      constructor() {
        recognizers.push(this)
      }
      start() {
        state.starts += 1
        state.continuous = this.continuous
        state.interimResults = this.interimResults
      }
      stop() {
        state.stops += 1
        const finish = this.onend
        finish?.()
      }
      abort() {
        state.aborts += 1
        const finish = this.onend
        finish?.()
      }
    }
    const active = () => recognizers[recognizers.length - 1]
    Object.assign(window, {
      SpeechRecognition: MockSpeechRecognition,
      webkitSpeechRecognition: undefined,
      __voiceAuthor: {
        state,
        heard(chunks: SpeechChunk[]) {
          const results = chunks.map(([transcript, isFinal, confidence]) =>
            Object.assign(
              [
                confidence === undefined
                  ? { transcript }
                  : { transcript, confidence },
              ],
              { isFinal },
            ),
          )
          active()?.onresult?.({ results })
        },
        fail(error: string) {
          const current = active()
          current?.onerror?.({ error })
          current?.onend?.()
        },
        end() {
          active()?.onend?.()
        },
      },
    })
  }, supported)
}

async function openSpecCard(page: Page, supported = true) {
  await fakeSpeech(page, supported)
  const state = await openCreation(page, {
    hash: '#build',
    designerAnswer,
  })
  await expect(page.locator('.chat-welcome h1')).toHaveText(
    'Design a new agent',
  )
  await page
    .getByRole('textbox', { name: 'Message', exact: true })
    .fill('Help people renew benefits')
  await page.getByRole('button', { name: 'Send message' }).click()
  const card = page.getByRole('region', { name: 'Agent spec' })
  await expect(card).toContainText('Renewal Checklist Helper')
  await card.getByText('More options', { exact: true }).click()
  return { card, state }
}

async function heard(page: Page, chunks: SpeechChunk[]) {
  await page.evaluate((items) => {
    ;(window as unknown as FakeSpeechWindow).__voiceAuthor?.heard(items)
  }, chunks)
}

async function fail(page: Page, error: string) {
  await page.evaluate((code) => {
    ;(window as unknown as FakeSpeechWindow).__voiceAuthor?.fail(code)
  }, error)
}

async function readDownloadedSpec(
  page: Page,
  card: ReturnType<Page['locator']>,
) {
  const downloadPromise = page.waitForEvent('download')
  await card.getByRole('button', { name: 'Download agent spec' }).click()
  const download = await downloadPromise
  const filePath = await download.path()
  expect(filePath).not.toBeNull()
  const content = JSON.parse(await readFile(filePath!, 'utf8'))
  return { filename: download.suggestedFilename(), content }
}

test('voice authoring shows an unavailable state when browser speech is unsupported', async ({
  page,
}) => {
  const { card } = await openSpecCard(page, false)
  const dictate = card.getByRole('button', { name: 'Dictate edit' })
  await expect(dictate).toBeDisabled()
  await expect(card).toContainText(
    'Voice editing is unavailable because this browser does not expose speech recognition.',
  )
})

test('spoken request shows a structured diff with simulated vs connected badges, applies nothing before confirm, and updates spec + exports on confirm', async ({
  page,
}) => {
  const { card, state } = await openSpecCard(page, true)
  const initialChatCalls = state.chat.length

  const dictate = card.getByRole('button', { name: 'Dictate edit' })
  await dictate.click()
  await expect(
    card.getByRole('button', { name: 'Stop dictating' }),
  ).toHaveAttribute('aria-pressed', 'true')

  // Interim speech shows live feedback without mutating the spec or proposing early.
  await heard(page, [['Rename the agent to Grant Renewal', false, 0]])
  await expect(card).toContainText('Rename the agent to Grant Renewal')
  await expect(
    card.getByRole('group', { name: 'Proposed spec changes' }),
  ).toHaveCount(0)

  // Final high-confidence multi-clause request mixes simulated + connected items.
  await heard(page, [
    [
      'Rename the agent to Grant Renewal Helper, remove CRM lookup, add simulated lookup for renewal rules, and connect to Salesforce',
      true,
      0.94,
    ],
  ])

  const diff = card.getByRole('group', { name: 'Proposed spec changes' })
  await expect(diff).toBeVisible()
  await expect(diff.locator('.voice-diff-line.remove')).toContainText([
    'Renewal Checklist Helper',
    'CRM',
  ])
  await expect(diff.locator('.voice-diff-line.add')).toContainText([
    'Grant Renewal Helper',
    'renewal rules',
    'Salesforce',
  ])
  await expect(diff).toContainText('Built-in sample (read-only)')
  await expect(diff).toContainText('Connected (not enabled in Lab)')
  await expect(diff).toContainText(
    'External systems aren’t connected in this Lab — recorded as lookup notes.',
  )

  // Before clicking Apply changes, the spec card and downloaded spec MUST be unchanged.
  await expect(card.getByRole('heading', { level: 4 })).toHaveText(
    'Renewal Checklist Helper',
  )
  await expect(card.locator('dl')).toContainText('CRM')
  await expect(card.locator('dl')).not.toContainText('Salesforce')
  await expect(card.locator('dl')).not.toContainText('renewal rules')

  const beforeDownload = await readDownloadedSpec(page, card)
  expect(beforeDownload.filename).toBe(
    'renewal-checklist-helper.foundry-agent.json',
  )
  expect(beforeDownload.content.metadata.tools_to_connect).toBe('CRM')
  expect(beforeDownload.content.definition.tools).toEqual([])
  expect(state.chat.length).toBe(initialChatCalls)

  // Explicit confirmation applies the diff cleanly everywhere.
  await diff.getByRole('button', { name: 'Apply changes' }).click()
  await expect(diff).toHaveCount(0)
  await expect(card).toContainText(
    'Applied 4 changes to the agent spec. Nothing is published until you create or download it.',
  )
  await expect(card.getByRole('heading', { level: 4 })).toHaveText(
    'Grant Renewal Helper',
  )
  await expect(card.locator('dl')).toContainText('renewal rules, Salesforce')
  await expect(card.locator('dl')).not.toContainText('CRM')

  // Downstream spec export reflects the confirmed edits and remains draft-only.
  const afterDownload = await readDownloadedSpec(page, card)
  expect(afterDownload.filename).toBe('grant-renewal-helper.foundry-agent.json')
  expect(afterDownload.content.metadata.tools_to_connect).toBe(
    'renewal rules, Salesforce',
  )
  expect(afterDownload.content.definition.tools).toEqual([])

  // Strictly offline: zero extra backend chat/speech/create requests were made.
  expect(state.chat.length).toBe(initialChatCalls)
  expect(state.posts.length).toBe(0)
  expect(state.drafts.length).toBe(0)
})

test('automatic external action request is flagged honestly as Connected + human review required', async ({
  page,
}) => {
  const { card, state } = await openSpecCard(page, true)
  const initialChatCalls = state.chat.length
  await card.getByRole('button', { name: 'Dictate edit' }).click()
  await heard(page, [
    ['Send email automatically when documents are missing', true, 0.91],
  ])

  const diff = card.getByRole('group', { name: 'Proposed spec changes' })
  await expect(diff).toBeVisible()
  await expect(diff).toContainText('Connected (not enabled in Lab)')
  await expect(diff).toContainText(
    'Live external actions aren’t connected in this Lab — added as human-reviewed rules instead.',
  )
  await expect(diff).toContainText(
    'Draft the email for a person to review (when documents are missing); do not send automatically.',
  )

  await diff.getByRole('button', { name: 'Apply changes' }).click()
  await expect(card.locator('.agent-spec-instructions')).toContainText(
    'Draft the email for a person to review (when documents are missing); do not send automatically.',
  )

  // Downstream Create agent action carries the confirmed instruction edit.
  await card
    .getByRole('button', {
      name: /Start from Document Assistant in the Agent library/,
    })
    .click()
  await expect(
    page.getByRole('heading', {
      name: 'Create from a template',
      level: 1,
    }),
  ).toBeVisible()
  await expect(
    page.getByRole('textbox', { name: 'What should your agent help with?' }),
  ).toHaveValue(
    /Draft the email for a person to review \(when documents are missing\); do not send automatically\./,
  )
  expect(state.chat.length).toBe(initialChatCalls)
  expect(state.posts.length).toBe(0)
})

test('refusing confirmation with Discard leaves the spec unchanged', async ({
  page,
}) => {
  const { card, state } = await openSpecCard(page, true)
  const initialChatCalls = state.chat.length

  await card.getByRole('button', { name: 'Dictate edit' }).click()
  await heard(page, [
    ['Rename the agent to Wrong Name and connect to Slack', true, 0.96],
  ])

  const diff = card.getByRole('group', { name: 'Proposed spec changes' })
  await expect(diff).toBeVisible()
  await diff.getByRole('button', { name: 'Discard' }).click()

  await expect(diff).toHaveCount(0)
  await expect(card).toContainText(
    'Proposed voice changes were discarded. The agent spec was not changed.',
  )
  await expect(card.getByRole('heading', { level: 4 })).toHaveText(
    'Renewal Checklist Helper',
  )
  await expect(card.locator('dl')).toContainText('CRM')
  await expect(card.locator('dl')).not.toContainText('Slack')
  expect(state.chat.length).toBe(initialChatCalls)
})

test('silence leaves the spec unchanged for both no-speech errors and silent stop', async ({
  page,
}) => {
  const { card } = await openSpecCard(page, true)

  await card.getByRole('button', { name: 'Dictate edit' }).click()
  await fail(page, 'no-speech')
  await expect(card).toContainText(
    'No speech was heard. The agent spec was not changed.',
  )
  await expect(
    card.getByRole('group', { name: 'Proposed spec changes' }),
  ).toHaveCount(0)
  await expect(card.getByRole('heading', { level: 4 })).toHaveText(
    'Renewal Checklist Helper',
  )

  await card.getByRole('button', { name: 'Dictate edit' }).click()
  await card.getByRole('button', { name: 'Stop dictating' }).click()
  await expect(card).toContainText(
    'No speech was heard. The agent spec was not changed.',
  )
  await expect(
    card.getByRole('group', { name: 'Proposed spec changes' }),
  ).toHaveCount(0)
  await expect(card.getByRole('heading', { level: 4 })).toHaveText(
    'Renewal Checklist Helper',
  )
})

test('unclear spoken request leaves the spec unchanged', async ({ page }) => {
  const { card } = await openSpecCard(page, true)

  await card.getByRole('button', { name: 'Dictate edit' }).click()
  await heard(page, [['make it better', true, 0.96]])

  await expect(card).toContainText(
    'Could not map "make it better" to a specific spec change, so nothing was changed.',
  )
  await expect(
    card.getByRole('group', { name: 'Proposed spec changes' }),
  ).toHaveCount(0)
  await expect(card.getByRole('heading', { level: 4 })).toHaveText(
    'Renewal Checklist Helper',
  )
  await expect(card.locator('dl')).toContainText('CRM')
})

test('misheard or low-confidence transcript leaves the spec unchanged', async ({
  page,
}) => {
  const { card } = await openSpecCard(page, true)

  // Low Web Speech confidence score
  await card.getByRole('button', { name: 'Dictate edit' }).click()
  await heard(page, [['Rename the agent to Something Else', true, 0.31]])

  await expect(card).toContainText('Low-confidence transcript (31%)')
  await expect(card).toContainText('Rename the agent to Something Else')
  await expect(card).toContainText('Nothing was changed.')
  await expect(
    card.getByRole('group', { name: 'Proposed spec changes' }),
  ).toHaveCount(0)
  await expect(card.getByRole('heading', { level: 4 })).toHaveText(
    'Renewal Checklist Helper',
  )

  // Garbled / inaudible transcript despite high score
  await card.getByRole('button', { name: 'Dictate edit' }).click()
  await heard(page, [['Add lookup for [inaudible] system', true, 0.88]])

  await expect(card).toContainText('looked misheard or incomplete')
  await expect(card).toContainText('Nothing was changed.')
  await expect(
    card.getByRole('group', { name: 'Proposed spec changes' }),
  ).toHaveCount(0)
  await expect(card.locator('dl')).toContainText('CRM')
  await expect(card.locator('dl')).not.toContainText('inaudible')
})
