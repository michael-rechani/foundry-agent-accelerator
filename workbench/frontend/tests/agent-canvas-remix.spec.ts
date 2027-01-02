import { deflateRawSync } from 'node:zlib'
import { type Page, expect, test } from '@playwright/test'
import { docsScreenshot, guidedReview, registry } from './fixtures'
import { openWorkspace } from './helpers/chat-lab'
import { mockEvaluate } from './helpers/evaluate-api'
import { landingActions, openBuild, openChat } from './helpers/navigation'

const financeHelper = registry.find(
  (item) => item.id === 'finance-contract-control',
)!
const withDesigner = {
  agents: [guidedReview, financeHelper],
  library_preview: {
    enabled: true,
    reason: null,
    agent: 'lab-library-preview',
  },
}
const routingWithDesigner = {
  ...withDesigner,
  auto_route: {
    enabled: true,
    id: 'auto',
    label: 'Auto-Route',
    targets: withDesigner.agents.map((agent) => agent.id),
  },
}

test.use({ storageState: { cookies: [], origins: [] } })

const editor = (page: Page) =>
  page.getByRole('textbox', { name: 'Message', exact: true })

async function openDesigner(page: Page) {
  await openWorkspace(page, { config: withDesigner, startup: true })
  await expect(landingActions(page)).toBeVisible()
  await openBuild(page)
  await expect(page.locator('.chat-welcome h1')).toHaveText(
    'Design a new agent',
  )
}

function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff
  for (let i = 0; i < bytes.length; i += 1) {
    crc ^= bytes[i]
    for (let bit = 0; bit < 8; bit += 1) {
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0)
    }
  }
  return (crc ^ 0xffffffff) >>> 0
}

function makeDeflatedZip(entries: { name: string; body: string }[]): Buffer {
  const locals: Buffer[] = []
  const centrals: Buffer[] = []
  let offset = 0
  for (const entry of entries) {
    const nameBytes = Buffer.from(entry.name, 'utf8')
    const raw = Buffer.from(entry.body, 'utf8')
    const compressed = deflateRawSync(raw)
    const crc = crc32(raw)

    const local = Buffer.alloc(30 + nameBytes.length)
    local.writeUInt32LE(0x04034b50, 0)
    local.writeUInt16LE(20, 4)
    local.writeUInt16LE(8, 8)
    local.writeUInt32LE(crc, 14)
    local.writeUInt32LE(compressed.length, 18)
    local.writeUInt32LE(raw.length, 22)
    local.writeUInt16LE(nameBytes.length, 26)
    nameBytes.copy(local, 30)
    locals.push(local, compressed)

    const central = Buffer.alloc(46 + nameBytes.length)
    central.writeUInt32LE(0x02014b50, 0)
    central.writeUInt16LE(20, 4)
    central.writeUInt16LE(20, 6)
    central.writeUInt16LE(8, 10)
    central.writeUInt32LE(crc, 16)
    central.writeUInt32LE(compressed.length, 20)
    central.writeUInt32LE(raw.length, 24)
    central.writeUInt16LE(nameBytes.length, 28)
    central.writeUInt32LE(offset, 42)
    nameBytes.copy(central, 46)
    centrals.push(central)

    offset += local.length + compressed.length
  }
  const centralBuf = Buffer.concat(centrals)
  const eocd = Buffer.alloc(22)
  eocd.writeUInt32LE(0x06054b50, 0)
  eocd.writeUInt16LE(entries.length, 8)
  eocd.writeUInt16LE(entries.length, 10)
  eocd.writeUInt32LE(centralBuf.length, 12)
  eocd.writeUInt32LE(offset, 16)
  return Buffer.concat([...locals, centralBuf, eocd])
}

function specReply(
  lead: string,
  spec: {
    name: string
    summary: string
    instructions: string
    inputs: string
    outputs: string
    tools_needed: string[]
    human_decision: string
    closest_template: string | null
  },
) {
  return `${lead}\n\n\`\`\`agent-spec\n${JSON.stringify(spec, null, 2)}\n\`\`\``
}

const v1Spec = {
  name: 'Permit Triage Helper',
  summary: 'Sorts incoming permit requests and flags missing documents.',
  instructions: [
    'You triage permit intake packets.',
    'List every missing required document clearly.',
    'Never approve or deny a permit yourself.',
  ].join('\n'),
  inputs: 'A permit application summary and attachment list.',
  outputs: 'A triage checklist with missing items and a routing note.',
  tools_needed: ['Permit checklist'],
  human_decision: 'A licensing specialist makes every approval decision.',
  closest_template: null,
}

const v2Spec = {
  ...v1Spec,
  summary:
    'Sorts incoming permit requests, asks targeted follow-ups, and escalates urgent safety filings.',
  instructions: [
    'You triage permit intake packets.',
    'List every missing required document clearly.',
    'Escalate urgent fire-safety filings directly to an on-call inspector.',
    'Never approve or deny a permit yourself.',
  ].join('\n'),
  tools_needed: ['Permit checklist', 'Inspector roster'],
}

test('docks the Live Agent Canvas across multi-turn spec revisions with field and instruction diffs', async ({
  page,
}) => {
  const replies = [
    'Hello! Tell me what workflow you want to automate.',
    specReply('Here is your first blueprint.', v1Spec),
    specReply(
      'Updated with fire-safety escalation and inspector lookup.',
      v2Spec,
    ),
  ]
  let callIndex = 0
  await openDesigner(page)
  await page.unroute('**/api/reviews')
  await page.route('**/api/reviews', async (route) => {
    const text = replies[Math.min(callIndex, replies.length - 1)]
    callIndex += 1
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        request_id: `req-${callIndex}`,
        agent: 'lab-library-preview',
        elapsed_ms: 120,
        text,
        receipts: [],
      }),
    })
  })

  // Empty chat and plain greetings keep the canvas hidden.
  await expect(page.locator('.agent-canvas-pane')).toHaveCount(0)
  await editor(page).fill('Hi there')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(page.locator('.assistant-message')).toContainText(
    'Tell me what workflow',
  )
  await expect(page.locator('.agent-canvas-pane')).toHaveCount(0)

  // Turn 2 produces v1 and opens the docked Live Agent Canvas.
  await editor(page).fill('Help me build a permit triage helper')
  await page.getByRole('button', { name: 'Send message' }).click()
  const canvas = page.getByRole('complementary', { name: 'Live agent canvas' })
  await expect(canvas).toBeVisible()
  await expect(
    canvas.getByRole('region', { name: 'Agent spec' }),
  ).toContainText('Permit Triage Helper')
  await expect(page.locator('.turn-blueprint-pill')).toHaveCount(1)
  await expect(page.locator('.turn-blueprint-pill')).toContainText('v1')

  // Turn 3 produces v2, shows revision pills, and computes metadata + line diffs.
  await editor(page).fill('Add fire-safety escalation and inspector lookup')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(
    canvas.getByRole('button', { name: 'v1', exact: true }),
  ).toBeVisible()
  await expect(
    canvas.getByRole('button', { name: 'v2', exact: true }),
  ).toHaveAttribute('aria-pressed', 'true')
  await canvas.getByRole('tab', { name: /Changes/ }).click()
  const diffView = canvas.getByRole('region', { name: 'Blueprint changes' })
  await expect(diffView).toContainText('Comparing v2 against v1')
  await expect(diffView).toContainText('Inspector roster')
  await expect(diffView).toContainText('Escalate urgent fire-safety filings')

  // Switching back to v1 automatically shows the Blueprint view (no prior revision to diff),
  // and collapsing/re-opening the canvas both work cleanly.
  await canvas.getByRole('button', { name: 'v1', exact: true }).click()
  await expect(
    canvas.getByRole('region', { name: 'Agent spec' }),
  ).not.toContainText('Inspector roster')

  await canvas.getByRole('button', { name: 'Hide blueprint canvas' }).click()
  await expect(canvas).toHaveCount(0)
  const reopen = page.getByRole('button', { name: /Open Live Canvas/ })
  await expect(reopen).toBeVisible()
  await reopen.click()
  await expect(canvas).toBeVisible()

  // Clicking the v2 turn pill jumps back to v2.
  await page.locator('.turn-blueprint-pill').nth(1).click()
  await expect(
    canvas.getByRole('button', { name: 'v2', exact: true }),
  ).toHaveAttribute('aria-pressed', 'true')
})

test('imports a .agent-bundle.zip in Chat, grounds remix history, diffs vs Imported, and re-exports', async ({
  page,
}) => {
  const requests: {
    history: { role: string; content: string }[]
    input: string
  }[] = []
  const bundleRequests: { name: string; instructions: string }[] = []
  let callIndex = 0
  const remixReplies = [
    specReply('Tightened guardrails for your imported blueprint.', v2Spec),
    specReply('Added a final sign-off checklist.', {
      ...v2Spec,
      instructions: `${v2Spec.instructions}\nEnd every answer with a human sign-off reminder.`,
    }),
  ]

  await openDesigner(page)
  await page.unroute('**/api/reviews')
  await page.route('**/api/reviews', async (route) => {
    const body = route.request().postDataJSON() as {
      history: { role: string; content: string }[]
      input: string
    }
    requests.push(body)
    const text = remixReplies[Math.min(callIndex, remixReplies.length - 1)]
    callIndex += 1
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        request_id: `remix-${callIndex}`,
        agent: 'lab-library-preview',
        elapsed_ms: 95,
        text,
        receipts: [],
      }),
    })
  })
  await page.route('**/api/agent-bundles', async (route) => {
    bundleRequests.push(
      route.request().postDataJSON() as { name: string; instructions: string },
    )
    await route.fulfill({
      status: 200,
      contentType: 'application/zip',
      headers: {
        'Content-Disposition':
          'attachment; filename="permit-triage-helper.agent-bundle.zip"',
      },
      body: Buffer.from('PK\x05\x06' + '\x00'.repeat(18), 'binary'),
    })
  })

  const zipBytes = makeDeflatedZip([
    {
      name: 'manifest.json',
      body: JSON.stringify({
        name: v1Spec.name,
        description: v1Spec.summary,
        instructions: v1Spec.instructions,
        runtime: 'hosted-agent',
        tools_needed: v1Spec.tools_needed,
        human_decision: v1Spec.human_decision,
      }),
    },
    { name: 'README.md', body: '# Permit Triage Helper\n' },
  ])

  await page
    .locator('input[aria-label="Import agent blueprint file"]')
    .setInputFiles({
      name: 'permit-triage-helper.agent-bundle.zip',
      mimeType: 'application/zip',
      buffer: zipBytes,
    })

  await expect(page.locator('.chat-welcome h1')).toHaveText(
    'Remix Permit Triage Helper',
  )
  const canvas = page.getByRole('complementary', { name: 'Live agent canvas' })
  await expect(canvas).toBeVisible()
  await expect(canvas).toContainText('permit-triage-helper.agent-bundle.zip')
  await expect(canvas).toContainText('Bundle ZIP')
  await expect(canvas).toContainText('hosted-agent')

  // Clicking a remix starter prefills without sending.
  await page.getByRole('button', { name: 'Tighten guardrails' }).click()
  await expect(editor(page)).toHaveValue(/Tighten the guardrails/)
  expect(requests).toHaveLength(0)

  // Submitting sends the imported blueprint as grounded remix history.
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect.poll(() => requests.length).toBe(1)
  expect(requests[0].history).toHaveLength(2)
  expect(requests[0].history[0].role).toBe('user')
  expect(requests[0].history[1].role).toBe('assistant')
  expect(requests[0].history[1].content).toContain('```agent-spec')
  expect(requests[0].history[1].content).toContain('Permit Triage Helper')

  // Revision pills now show Imported and v1; Changes compares v1 against Imported.
  await expect(
    canvas.getByRole('button', { name: 'Imported', exact: true }),
  ).toBeVisible()
  await expect(
    canvas.getByRole('button', { name: 'v1', exact: true }),
  ).toHaveAttribute('aria-pressed', 'true')
  await canvas.getByRole('tab', { name: /Changes/ }).click()
  await expect(
    canvas.getByRole('region', { name: 'Blueprint changes' }),
  ).toContainText('Comparing v1 against Imported')

  // Second remix turn enables comparing vs v1 OR vs Imported.
  await editor(page).fill('Add a final sign-off reminder')
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(
    canvas.getByRole('button', { name: 'v2', exact: true }),
  ).toHaveAttribute('aria-pressed', 'true')
  await canvas.getByRole('button', { name: 'vs Imported' }).click()
  await expect(
    canvas.getByRole('region', { name: 'Blueprint changes' }),
  ).toContainText('Comparing v2 against Imported')

  // Switch back to Blueprint and re-export the remixed v2 bundle.
  await canvas.getByRole('tab', { name: 'Blueprint' }).click()
  await canvas
    .getByRole('button', { name: 'Download ready-to-deploy agent' })
    .click()
  await expect.poll(() => bundleRequests.length).toBe(1)
  expect(bundleRequests[0].instructions).toContain(
    'End every answer with a human sign-off reminder.',
  )
})

test('imports a .foundry-agent.json in the designer and handles corrupt files safely', async ({
  page,
}) => {
  await openDesigner(page)

  // Import a Foundry prompt-agent JSON file directly in the designer.
  await page
    .locator('input[aria-label="Import agent blueprint file"]')
    .setInputFiles({
      name: 'claims-intake.foundry-agent.json',
      mimeType: 'application/json',
      buffer: Buffer.from(
        JSON.stringify({
          name: 'Claims Intake Assistant',
          description: 'Prepares intake summaries for claims adjusters.',
          definition: {
            kind: 'prompt',
            instructions: 'Summarize the claim and list missing receipts.',
          },
          metadata: {
            inputs: 'Claim notes and receipt list.',
            outputs: 'Structured intake checklist.',
            human_decision: 'Adjuster approves or denies the claim.',
          },
        }),
        'utf8',
      ),
    })

  // Switches to the designer with the Foundry JSON blueprint docked in the canvas.
  const canvas = page.getByRole('complementary', { name: 'Live agent canvas' })
  await expect(canvas).toBeVisible()
  await expect(canvas).toContainText('Foundry JSON')
  await expect(
    canvas.getByRole('region', { name: 'Agent spec' }),
  ).toContainText('Claims Intake Assistant')

  // Clearing the pre-turn import restores clean empty Agent Designer.
  await canvas.getByRole('button', { name: 'Clear' }).click()
  await expect(canvas).toHaveCount(0)
  await expect(page.locator('.chat-welcome h1')).toHaveText(
    'Design a new agent',
  )

  // Uploading a corrupt file displays a dismissible alert without crashing.
  await page
    .locator('input[aria-label="Import agent blueprint file"]')
    .setInputFiles({
      name: 'broken.agent-bundle.zip',
      mimeType: 'application/zip',
      buffer: Buffer.from('not-a-valid-zip', 'utf8'),
    })
  const alert = page.locator('.import-error-banner')
  await expect(alert).toBeVisible()
  await expect(alert).toContainText('valid ZIP')
  await alert.getByRole('button', { name: 'Dismiss import error' }).click()
  await expect(alert).toHaveCount(0)
})

test('captures Split-Pane Live Agent Canvas docs screenshots in light and dark themes', async ({
  page,
}, testInfo) => {
  const v3Spec = {
    ...v2Spec,
    instructions: [
      'You triage permit intake packets.',
      'List every missing required document with its section reference.',
      'Escalate urgent fire-safety filings directly to an on-call inspector.',
      'Never approve or deny a permit yourself; leave sign-off to a licensing specialist.',
    ].join('\n'),
  }
  const remixReplies = [
    specReply(
      'Done — I updated **Permit Triage Helper** to flag urgent fire-safety filings right away and check the on-call inspector roster, while keeping every permit approval with a licensing specialist.',
      v2Spec,
    ),
    specReply(
      'Updated v2 so every missing document cites its exact section and permit sign-off stays strictly with a human. Take a look at **Changes** on the right to compare against v1, or grab the bundle when it looks right.',
      v3Spec,
    ),
  ]
  let callIndex = 0

  await openDesigner(page)
  await page.unroute('**/api/reviews')
  await page.route('**/api/reviews', async (route) => {
    const text = remixReplies[Math.min(callIndex, remixReplies.length - 1)]
    callIndex += 1
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        request_id: `docs-canvas-${callIndex}`,
        agent: 'lab-library-preview',
        elapsed_ms: 140,
        text,
        receipts: [],
      }),
    })
  })

  const zipBytes = makeDeflatedZip([
    {
      name: 'manifest.json',
      body: JSON.stringify({
        name: v1Spec.name,
        description: v1Spec.summary,
        instructions: v1Spec.instructions,
        runtime: 'hosted-agent',
        tools_needed: v1Spec.tools_needed,
        human_decision: v1Spec.human_decision,
      }),
    },
    { name: 'README.md', body: '# Permit Triage Helper\n' },
  ])

  await page
    .locator('input[aria-label="Import agent blueprint file"]')
    .setInputFiles({
      name: 'permit-triage-helper.agent-bundle.zip',
      mimeType: 'application/zip',
      buffer: zipBytes,
    })

  const canvas = page.getByRole('complementary', { name: 'Live agent canvas' })
  await expect(canvas).toBeVisible()

  await editor(page).fill(
    "Can you make sure it escalates urgent fire-safety filings right away and checks who's on call?",
  )
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(
    canvas.getByRole('button', { name: 'v1', exact: true }),
  ).toHaveAttribute('aria-pressed', 'true')

  await editor(page).fill(
    'Also have it point to the exact section for any missing document, and make sure it never approves a permit on its own.',
  )
  await page.getByRole('button', { name: 'Send message' }).click()
  await expect(
    canvas.getByRole('button', { name: 'v2', exact: true }),
  ).toHaveAttribute('aria-pressed', 'true')
  await expect(canvas.getByRole('tab', { name: /Changes/ })).toBeVisible()
  await expect(
    canvas.getByRole('button', { name: 'Download ready-to-deploy agent' }),
  ).toBeVisible()
  await expect(page.locator('.user-message').first()).toBeInViewport({
    ratio: 1,
  })

  await docsScreenshot(page, testInfo, 'live-canvas.png')
  await page.emulateMedia({ colorScheme: 'dark' })
  await docsScreenshot(page, testInfo, 'live-canvas-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })
})

test('one Import action offers both sources and preserves Chat and Design on rejected files', async ({
  page,
}, testInfo) => {
  const state = await openWorkspace(page, {
    config: { ...routingWithDesigner, lab_evaluations: { enabled: true } },
  })
  const evaluations = await mockEvaluate(page)
  const actions = landingActions(page)
  await expect(actions.getByRole('button')).toHaveCount(3)
  await expect(editor(page)).toHaveCount(1)
  const sources = actions.getByRole('group', { name: 'Import source' })
  const toggle = actions.getByRole('button', { name: 'Import an agent' })
  const examples = actions.getByRole('button', { name: 'Built-in examples' })
  await examples.click()
  await toggle.press('Enter')
  await expect(examples).toHaveAttribute('aria-expanded', 'false')
  await expect(sources.getByRole('button')).toHaveText([
    'From a file',
    'Already in Foundry',
  ])
  await docsScreenshot(page, testInfo, 'agent-import-sources.png')
  await editor(page).fill('My unsent Chat draft')
  const chooseFile = async (instructions: string) => {
    const chooser = page.waitForEvent('filechooser')
    await sources.getByRole('button', { name: 'From a file' }).press('Enter')
    await (
      await chooser
    ).setFiles({
      name: 'claims.foundry-agent.json',
      mimeType: 'application/json',
      buffer: Buffer.from(
        JSON.stringify({
          name: 'Claims assistant',
          definition: { instructions, tools: [{ name: 'Check receipts' }] },
        }),
      ),
    })
    await expect(page).toHaveURL(/#build$/)
  }
  await chooseFile('Describe missing receipts without approving the claim.')
  const canvas = page.getByRole('complementary', { name: 'Live agent canvas' })
  await expect(canvas).toContainText('Instructions only.')
  await expect(canvas).toContainText(
    'code, tools and connections aren’t loaded',
  )
  await expect(canvas).toContainText('Describe missing receipts')
  await docsScreenshot(page, testInfo, 'file-instructions-only.png')
  await editor(page).fill('My unsent Design draft')
  await openChat(page)
  await expect(editor(page)).toHaveValue('My unsent Chat draft')
  await toggle.click()
  await sources.getByRole('button', { name: 'Already in Foundry' }).click()
  await expect(
    page.getByRole('heading', { name: 'Connect an agent' }),
  ).toBeVisible()
  await openChat(page)
  await toggle.click()
  await chooseFile('x'.repeat(4001))
  await expect(page.locator('.import-error-banner')).toContainText(
    '4,000 characters or fewer and import the file again. Nothing was imported.',
  )
  await expect(canvas).toContainText('Describe missing receipts')
  await expect(editor(page)).toHaveValue('My unsent Design draft')
  await openChat(page)
  await expect(editor(page)).toHaveValue('My unsent Chat draft')
  expect(state.requests).toEqual([])
  expect(evaluations.starts).toEqual([])
})

test('Auto-Route imports from the keyboard and only tests the draft after consent', async ({
  page,
}) => {
  const state = await openWorkspace(page, { config: routingWithDesigner })
  const attempts: unknown[] = []
  await page.route('**/api/prompt-agent-tries', async (route) => {
    attempts.push(route.request().postDataJSON())
    await route.fulfill({ json: { text: 'One receipt is missing.' } })
  })
  const tile = landingActions(page).getByRole('button', {
    name: /Import an agent/,
  })
  await expect(tile).toContainText('Nothing is published')

  // The tile opens the blueprint chooser, not the document attachment one.
  await tile.focus()
  const chooserPromise = page.waitForEvent('filechooser')
  await page.keyboard.press('Enter')
  const chooser = await chooserPromise
  expect(chooser.isMultiple()).toBe(false)
  await expect(
    landingActions(page).locator('input[type="file"]'),
  ).toHaveAttribute('accept', '.zip,.json')
  await expect(editor(page)).toHaveValue('')

  await chooser.setFiles({
    name: 'claims-intake.foundry-agent.json',
    mimeType: 'application/json',
    buffer: Buffer.from(
      JSON.stringify({
        name: 'Claims Intake Assistant',
        description: 'Prepares intake summaries for claims adjusters.',
        definition: {
          kind: 'prompt',
          instructions: 'Summarize the claim and list missing receipts.',
        },
      }),
      'utf8',
    ),
  })

  await expect(page).toHaveURL(/#build$/)
  await expect(page.locator('.chat-welcome h1')).toHaveText(
    'Remix Claims Intake Assistant',
  )
  const canvas = page.getByRole('complementary', { name: 'Live agent canvas' })
  await expect(canvas).toContainText('Foundry JSON')
  await expect(page.locator('.chat-welcome')).toContainText('Try a message')
  await canvas.getByRole('button', { name: 'Try a message' }).click()
  const attempt = canvas.getByRole('group', { name: 'Try a message' })
  const prompt = 'Test claim with two items and one receipt.'
  await attempt.getByLabel('Test message').fill(prompt)
  const run = attempt.getByRole('button', { name: 'Run one try' })
  await expect(run).toBeDisabled()
  expect(attempts).toEqual([])
  await attempt
    .getByLabel('I confirm this try can incur model charges.')
    .check()
  await run.click()
  await expect(attempt.getByText('One receipt is missing.')).toBeVisible()
  expect(attempts).toEqual([
    {
      instructions: 'Summarize the claim and list missing receipts.',
      prompt,
      confirm_cost: true,
    },
  ])
  // The designer keeps its own import button for the next file.
  await expect(
    page.getByRole('button', { name: 'Import blueprint' }),
  ).toBeVisible()
  expect(state.requests).toEqual([])
})

test('after a greeting, dropping an agent on the composer opens Design without consuming the chat attachment', async ({
  page,
}) => {
  const state = await openWorkspace(page, {
    config: routingWithDesigner,
    receipts: [],
    answer: 'What would you like to try?',
    routing: {
      mode: 'auto',
      action: 'clarify',
      target_agent_id: 'auto',
      target_label: 'Clarification needed',
      fallback: false,
      triage_ms: 42,
    },
  })
  await editor(page).fill('Can I test my own agent?')
  await editor(page).press('Enter')
  await expect(
    page
      .locator('.assistant-message')
      .getByRole('button', { name: 'Import an agent' }),
  ).toBeVisible()
  await editor(page).fill('My unsent message')
  async function dropJson(name: string, content: string) {
    const dataTransfer = await page.evaluateHandle(
      ({ name, content }) => {
        const data = new DataTransfer()
        data.items.add(new File([content], name, { type: 'application/json' }))
        return data
      },
      { name, content },
    )
    await page
      .locator('.conversation-layout')
      .dispatchEvent('dragenter', { dataTransfer })
    await editor(page).dispatchEvent('dragenter', { dataTransfer })
    await editor(page).dispatchEvent('drop', { dataTransfer })
    await dataTransfer.dispose()
    await expect(page.locator('.chat-drop-overlay')).toHaveCount(0)
  }
  await dropJson('notes.json', '{"notes":"sample"}')
  await expect(
    page.getByRole('button', { name: 'Remove notes.json' }),
  ).toBeVisible()
  await dropJson(
    'review.foundry-agent.json',
    JSON.stringify({
      name: 'Review assistant',
      instructions: 'Summarize the submitted case.',
      closest_template: 'customer-support-escalation',
    }),
  )
  await expect(page).toHaveURL(/#build$/)
  await expect(page.locator('.chat-welcome')).toContainText('Test draft')
  await expect(page.getByRole('button', { name: 'Test draft' })).toBeEnabled()
  await openChat(page)
  await expect(editor(page)).toHaveValue('My unsent message')
  await expect(
    page.getByRole('button', { name: 'Remove notes.json' }),
  ).toBeVisible()
  await expect(
    landingActions(page).getByRole('button', { name: 'Resume design' }),
  ).toBeVisible()
  await dropJson(
    'next.foundry-agent.json',
    JSON.stringify({
      name: 'Second agent',
      instructions: 'Describe the missing information.',
    }),
  )
  const dialog = page.getByRole('dialog', {
    name: 'Replace your design with "Second agent"?',
  })
  await dialog.getByRole('button', { name: 'Cancel' }).click()
  await landingActions(page)
    .getByRole('button', { name: 'Resume design' })
    .click()
  await expect(page.locator('.chat-welcome')).toContainText('Review assistant')
  expect(state.requests.map((request) => request.input)).toEqual([
    'Can I test my own agent?',
  ])
})

test('a corrupt file chosen from the chat landing reports the problem where the import runs', async ({
  page,
}) => {
  await openWorkspace(page, { config: withDesigner, startup: true })
  await landingActions(page)
    .locator('input[type="file"]')
    .setInputFiles({
      name: 'broken.agent-bundle.zip',
      mimeType: 'application/zip',
      buffer: Buffer.from('not-a-valid-zip', 'utf8'),
    })
  await expect(page).toHaveURL(/#build$/)
  const alert = page.locator('.import-error-banner')
  await expect(alert).toBeVisible()
  await expect(alert).toContainText('valid ZIP')
  await alert.getByRole('button', { name: 'Dismiss import error' }).click()
  await expect(alert).toHaveCount(0)
})
