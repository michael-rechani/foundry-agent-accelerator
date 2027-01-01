import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { docsScreenshot, screenshot } from './fixtures'
import { contrastAgainstBackground } from './helpers/appearance'
import {
  authorize,
  entraCreatorUser,
  navigate,
  openCreation,
  openSaved,
  operatorKey,
  prepare,
  prepareForPublication,
  recordFor,
  sample,
  templates,
} from './helpers/creation-lab'
import { expectFitsViewport } from './helpers/layout'
import { buildNav, openSection, workspaceNav } from './helpers/navigation'
import { creationCapability, labConfig } from './helpers/lab-config'
import { mockApi } from './helpers/mock-api'

test('private presenter mode creates and deletes without a key but still asks for cost consent', async ({
  page,
}) => {
  const state = await openCreation(page, { presenter: true })
  await prepareForPublication(page)
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveCount(0)
  await expect(page.locator('.creation-notice')).toContainText(
    'Anyone with access',
  )
  const create = page.getByRole('button', {
    name: 'Create in Foundry',
    exact: true,
  })
  await expect(create).toBeDisabled()
  expect(state.posts).toHaveLength(0)
  await page.getByRole('checkbox').check()
  await create.click()
  await expect(page.locator('.creation-status')).toHaveText('Ready')
  expect(state.keys).toEqual([undefined])
  expect(state.posts[0].confirm_cost).toBe(true)
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveCount(0)
  page.once('dialog', (dialog) => dialog.dismiss())
  await page.getByRole('button', { name: 'Delete created agent' }).click()
  expect(state.deletes).toBe(0)
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: 'Delete created agent' }).click()
  await expect(page.locator('.creation-status')).toHaveText('Deleted')
  expect(state.deletes).toBe(1)
})

test('private presenter mode resumes without a key', async ({ page }) => {
  const state = await openCreation(page, {
    presenter: true,
    saved: recordFor('interrupted'),
  })
  await openSaved(page)
  await page.getByRole('button', { name: 'Resume setup' }).click()
  await expect(page.locator('.creation-status')).toHaveText('Ready')
  expect(state.resumes).toBe(1)
})

test('private presenter mode can delete while creation is disabled', async ({
  page,
}) => {
  const state = await openCreation(page, {
    presenter: true,
    disabled: true,
    saved: recordFor('ready'),
  })
  await openSaved(page)
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Delete created agent' }),
  ).toBeEnabled()
  page.once('dialog', (dialog) => dialog.accept())
  await page.getByRole('button', { name: 'Delete created agent' }).click()
  await expect(page.locator('.creation-status')).toHaveText('Deleted')
  expect(state.deletes).toBe(1)
})

test('local preview rejects a keyless presenter capability', async ({
  page,
}) => {
  await mockApi(page, async ({ respond }) =>
    respond(
      labConfig({
        mode: 'preview',
        agent_creation: creationCapability({ preview: true, presenter: true }),
      }),
    ),
  )
  await page.goto('/#chat')
  await expect(page.getByRole('alert')).toContainText(
    'configuration unavailable or invalid',
  )
})

test('Quick start puts the job before optional templates and has usable navigation', async ({
  page,
}, testInfo) => {
  const state = await openCreation(page)
  await expect(
    page.getByRole('heading', {
      name: 'Quick start',
      exact: true,
    }),
  ).toBeVisible()
  await expect(page.locator('.creation-template strong')).toHaveText(
    templates.map((item) => item.label),
  )
  await expect(page.locator('.creation-template-group h2')).toHaveText([
    'Choose a template (optional)',
  ])
  const job = page.getByLabel('What should your agent help with?')
  await expect(job).toBeInViewport()
  expect((await job.boundingBox())!.y).toBeLessThan(
    (await page.locator('.creation-template').first().boundingBox())!.y,
  )
  await expect(
    page
      .getByRole('region', { name: 'Starting templates' })
      .locator('.creation-template small'),
  ).toHaveText([
    'Lookups + calculator',
    'Lookups + calculator',
    'Lookups + calculator',
    'Text & documents',
  ])
  await expect(page.getByRole('combobox')).toHaveCount(0)
  await expect(page.getByRole('searchbox')).toHaveCount(0)
  await expect(page.locator('.creation-heading')).toContainText(
    'Describe the job to prepare a draft',
  )
  await expect(page.locator('.creation-heading')).not.toContainText(
    'healthcare-administration',
  )
  await expect(page.locator('.creation-steps li')).toHaveText([
    'Describe the job',
    'Review draft',
    'Review and publish',
  ])
  await expect(
    page.getByRole('button', { name: 'Prepare draft', exact: true }),
  ).toBeDisabled()
  await expect(
    buildNav(page).getByRole('button', {
      name: 'Quick start',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    buildNav(page).getByRole('button', { name: /^Published\s*0$/ }),
  ).toBeVisible()
  await expect(
    buildNav(page).getByRole('button', { name: 'Browse', exact: true }),
  ).toBeVisible()
  await openSection(page, 'Chat')
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Shared history',
      exact: true,
    }),
  ).toBeVisible()
  await openSection(page, 'Developer tools')
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Operations', exact: true }),
  ).toBeVisible()
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Document reviews' }),
  ).toHaveCount(0)
  await expectFitsViewport(page)
  expect(state.posts).toHaveLength(0)
  expect(state.chat).toHaveLength(0)
  await screenshot(page, testInfo, 'creation-start.png')
})

test('the Agents group lists the same pages on the catalog and its sub-pages', async ({
  page,
}) => {
  await openCreation(page, { saved: recordFor('ready') })
  const nav = buildNav(page)
  const labels = await nav.getByRole('button').allTextContents()
  await nav.getByRole('button', { name: 'Browse', exact: true }).click()
  await expect(page).toHaveURL(/#library$/)
  await expect(nav.getByRole('button')).toHaveText(labels)
  await expect(
    nav.getByRole('button', { name: 'Browse', exact: true }),
  ).toHaveAttribute('aria-current', 'page')

  const published = nav.getByRole('button', {
    name: /^Published\s*1$/,
  })
  await published.click()
  await expect(page).toHaveURL(/#created$/)
  await expect(nav.getByRole('button')).toHaveText(labels)
  await expect(published).toHaveAttribute('aria-current', 'page')
})

test('template selection preserves custom input and brings the next step into view', async ({
  page,
}) => {
  await openCreation(page)
  const goal = page.getByLabel('What should your agent help with?')
  await goal.fill(
    'Explain the differences between my fictional policy notices.',
  )
  await page.locator('.creation-template').first().click()
  await expect(goal).toHaveValue(
    'Explain the differences between my fictional policy notices.',
  )
  await expect(goal).toBeFocused()
  await expect(goal).toBeInViewport()
  await page.getByRole('button', { name: 'Prepare draft', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Review your agent setup' }),
  ).toBeInViewport()
})

test('the step indicator, template selection and cost notice guide the create flow', async ({
  page,
}, testInfo) => {
  await openCreation(page)
  const steps = page.locator('.creation-steps li')
  await expect(steps.nth(0)).toHaveAttribute('aria-current', 'step')
  await expect(steps.nth(1)).not.toHaveAttribute('aria-current', 'step')

  const cards = page.locator('.creation-template')
  const first = (await cards.first().locator('strong').textContent()) ?? ''
  await expect(cards.first()).toHaveAttribute('aria-pressed', 'false')
  await expect(page.locator('.creation-help')).toContainText(
    'Select a template to try its example',
  )

  await cards.first().click()
  await expect(cards.first()).toHaveAttribute('aria-pressed', 'true')
  await expect(page.locator('.creation-template-check')).toHaveCount(1)
  await expect(page.locator('.creation-picked')).toContainText(
    `Starting from ${first}.`,
  )

  await page
    .getByRole('button', { name: 'Clear selection', exact: true })
    .click()
  await expect(cards.first()).toHaveAttribute('aria-pressed', 'false')
  await expect(page.locator('.creation-picked')).toHaveCount(0)

  await cards.first().click()
  await expect(page.locator('.creation-picked')).toContainText(
    `Starting from ${first}.`,
  )
  await page
    .getByLabel('What should your agent help with?')
    .fill(
      'Triage delayed-order tickets, check stored support plans and refund rules, calculate SLA time open, and draft calm replies.',
    )
  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(page.locator('.creation-template-meta').last()).toBeVisible()
  expect(
    await contrastAgainstBackground(page, '.creation-template-meta'),
  ).toBeGreaterThanOrEqual(4.5)
  await docsScreenshot(page, testInfo, 'create-agent-dark.png')
  await page.emulateMedia({ colorScheme: 'light' })
  await page.getByRole('button', { name: 'Prepare draft', exact: true }).click()
  await expect(steps.nth(1)).toHaveAttribute('aria-current', 'step')
  await expect(steps.nth(0)).toHaveAttribute('data-done', 'true')
  await expect(page.getByRole('button', { name: 'Test draft' })).toHaveCount(0)
  await expect(
    page.getByText(/Draft tests require library previews/),
  ).toBeVisible()
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Review & publish' }).click()
  await expect(steps.nth(2)).toHaveAttribute('aria-current', 'step')
  const costs = page.locator('.creation-costs')
  await expect(costs).toContainText('Before you publish')
  await expect(costs).toContainText(/Publishing takes up to \d+ minutes?/)
  await expect(costs).toContainText(
    'accrue Azure charges — until someone deletes them',
  )
})

test('ambiguous descriptions require a template and preparation creates no agent', async ({
  page,
}) => {
  const state = await openCreation(page)
  await page
    .getByLabel('What should your agent help with?')
    .fill('Help our fictional team with its work')
  await page.getByRole('button', { name: 'Prepare draft', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText(
    'Choose the closest prepared template',
  )
  await page
    .locator('.creation-template')
    .filter({
      has: page.getByText('Purchasing & Orders', { exact: true }),
    })
    .click()
  await page.getByRole('button', { name: 'Prepare draft', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Review your agent setup' }),
  ).toBeVisible()
  await expect(page.getByLabel('Agent name', { exact: true })).toHaveValue(
    'Purchasing & Orders',
  )
  await expect(page.getByLabel('Task instructions')).toHaveValue(
    /Help our fictional team/,
  )
  await expect(
    page.getByRole('region', { name: 'Review agent setup' }),
  ).toContainText('No agent has been created yet')
  expect(state.drafts).toHaveLength(2)
  expect(state.posts).toHaveLength(0)
  expect(state.chat).toHaveLength(0)
})

test('publishes reviewed setup, uses its real ID in chat, saves and restores history without leaking keys', async ({
  page,
}, testInfo) => {
  const state = await openCreation(page)
  await prepareForPublication(page)
  await expect(page.locator('.creation-explanation')).toContainText(
    'demo-model, chosen for Tool calling.',
  )
  await page
    .getByLabel('Agent name', { exact: true })
    .fill('Policy notice helper')
  await page.getByText(/^Task instructions: [\d,]+ characters/).click()
  await page
    .getByLabel('Task instructions')
    .fill(
      'Explain fictional policy notices. Cite labels and ask for the missing implementation date.',
    )
  await expect(
    page.getByRole('button', { name: 'Create in Foundry', exact: true }),
  ).toBeDisabled()
  await authorize(page)
  await page
    .getByRole('region', { name: 'Review agent setup' })
    .scrollIntoViewIfNeeded()
  await screenshot(page, testInfo, 'creation-setup.png')
  await page
    .getByRole('button', { name: 'Create in Foundry', exact: true })
    .click()
  await expect(page.locator('.creation-status')).toHaveText('Ready')
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveValue('')
  expect(state.posts).toHaveLength(1)
  expect(state.posts[0].name).toBe('Policy notice helper')
  expect(state.posts[0].instructions).toContain('missing implementation date')
  await expect(page.locator('.creation-runtime')).toContainText(
    'demo-model, chosen for Tool calling',
  )
  await page
    .getByRole('heading', { name: 'Policy notice helper', exact: true })
    .scrollIntoViewIfNeeded()
  await screenshot(page, testInfo, 'creation-ready.png')
  await page.getByRole('button', { name: 'Try in Chat', exact: true }).click()
  await expect(page.locator('.agent-picker')).toContainText(
    'Policy notice helper',
  )
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue('')
  expect(state.chat).toHaveLength(0)
  await page
    .getByRole('button', { name: 'Try the sample', exact: true })
    .click()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toHaveValue(sample)
  expect(state.chat).toHaveLength(0)
  await page.getByRole('button', { name: 'Send message', exact: true }).click()
  await expect(
    page.getByRole('button', { name: 'Save to shared history' }),
  ).toBeEnabled()
  expect(state.chat).toEqual([
    {
      agent_id: state.record!.id,
      input: sample,
      history: [],
      thread: expect.stringMatching(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      ),
    },
  ])
  await screenshot(page, testInfo, 'creation-chat.png')
  const downloadEvent = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export conversation' }).click()
  const download = await downloadEvent
  const exported = await readFile((await download.path())!, 'utf8')
  expect(exported).not.toContain(operatorKey)
  expect(exported).not.toContain(state.posts[0].instructions)
  expect(
    await page.evaluate(() =>
      JSON.stringify({ ...localStorage, ...sessionStorage }),
    ),
  ).not.toContain(operatorKey)
  await page.getByRole('button', { name: 'Save to shared history' }).click()
  await expect.poll(() => state.savedChat?.agent_id).toBe(state.record!.id)
  state.missingFromList = true
  await page.reload()
  await navigate(page, 'Shared history')
  await page
    .getByRole('main')
    .getByRole('button', { name: new RegExp('^' + sample.slice(0, 12)) })
    .click()
  await expect(page.locator('.agent-picker')).toContainText(
    'Policy notice helper',
  )
  await expect(page.getByText(/ILLUSTRATIVE ANSWER:/)).toBeVisible()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeEnabled()
  expect(state.posts).toHaveLength(1)
})

test('local preview prepares all four flagship templates but cannot publish or load saved agents', async ({
  page,
}, testInfo) => {
  const state = await openCreation(page, { preview: true })
  for (const template of templates) {
    await prepare(page, template.label)
    await expect(page.locator('.creation-explanation')).toBeHidden()
    await expect(page.locator('.creation-setup')).toContainText(
      `What it won't do: ${template.limits}`,
    )
    await page
      .getByText('How it works, tools and model', { exact: true })
      .click()
    await expect(
      page.getByRole('button', {
        name: /Create in Foundry|Review & publish|Test draft/,
      }),
    ).toHaveCount(0)
    await expect(
      page.locator(
        '.creation-setup input[type="checkbox"], .creation-setup input[type="password"]',
      ),
    ).toHaveCount(0)
    await expect(
      page.getByText(/Testing, saving and publishing are unavailable/),
    ).toBeVisible()
    await expect(page.getByText('Local preview', { exact: true })).toBeVisible()
    await expect(page.locator('.creation-explanation')).toContainText(
      `Set by the Lab operator, chosen for ${template.model_profile.label}.`,
    )
    if (template.tools.length) {
      await expect(page.locator('.creation-tool-list li')).toHaveCount(
        template.tools.length,
      )
      await expect(page.locator('.creation-tool-list')).not.toContainText(
        '(sample data)',
      )
      await expect(page.locator('.creation-tool-list')).toContainText(
        template.tools[0].name,
      )
      if (template.id === 'finance-contract-control') {
        await expect(page.locator('.creation-tool-list')).toContainText(
          'calculate_control_math',
        )
        await expect(page.locator('.creation-tool-list')).toContainText(
          '(calculation)',
        )
        await screenshot(page, testInfo, 'creation-preview-tools.png')
      }
    } else
      await expect(
        page.getByText('No tools or external integrations.', { exact: true }),
      ).toBeVisible()
    await page.getByRole('button', { name: 'Change task or template' }).click()
  }
  await navigate(page, 'Created agents')
  await expect(page.locator('.creation-workspace')).toContainText(
    'Created-agent storage is not connected',
  )
  expect(state.lists).toBe(0)
  expect(state.posts).toHaveLength(0)
  expect(state.chat).toHaveLength(0)
})

test('incorrect operator key preserves editable setup and does not claim success', async ({
  page,
}) => {
  const state = await openCreation(page)
  await prepareForPublication(page)
  await authorize(page, 'incorrect-fictional-key-12345678901234567890')
  await page
    .getByRole('button', { name: 'Create in Foundry', exact: true })
    .click()
  await expect(page.getByRole('alert')).toContainText(
    'That operator key was not accepted, so nothing was created or changed.',
  )
  await expect(page.getByRole('alert')).toContainText(
    'ask the Lab operator for the key',
  )
  await expect(page.getByLabel('Agent name', { exact: true })).toBeEnabled()
  await expect(page.getByLabel('Task instructions')).toBeEnabled()
  expect(state.record).toBeNull()
  await page.getByLabel('Operator key', { exact: true }).fill(operatorKey)
  await page
    .getByRole('button', { name: 'Create in Foundry', exact: true })
    .click()
  await expect(page.locator('.creation-status')).toHaveText('Ready')
  expect(state.posts).toHaveLength(2)
})

test('the operator key box says in plain words what the key is and who to ask', async ({
  page,
}) => {
  await openCreation(page)
  await prepareForPublication(page)
  const box = page.locator('.creation-key')
  await expect(box).toContainText(
    'A shared password for whoever runs this Lab.',
  )
  await expect(box).toContainText('create or delete a real agent in Foundry')
  await expect(box).toContainText('costs money')
  await expect(box).toContainText('Ask the Lab operator for it.')
  await expect(box).not.toContainText(/vault|secret/i)
  await expect(
    page.getByLabel('Operator key', { exact: true }),
  ).toHaveAttribute('type', 'password')
  await authorize(page, 'too-short')
  await page
    .getByRole('button', { name: 'Create in Foundry', exact: true })
    .click()
  await expect(page.getByRole('alert')).toContainText(
    'Ask the Lab operator if you do not have it.',
  )
})

test('a refused create request explains itself even when the setup is taller than the window', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 720 })
  const state = await openCreation(page)
  await prepareForPublication(page)
  const workspace = page.locator('main.creation-workspace')
  expect(
    await workspace.evaluate((main) => main.scrollHeight > main.clientHeight),
  ).toBe(true)
  await authorize(page, 'too-short')
  const create = page.getByRole('button', {
    name: 'Create in Foundry',
    exact: true,
  })
  await create.scrollIntoViewIfNeeded()
  await create.click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('at least 32 characters')
  await expect(alert).toBeInViewport()
  await expect(page.getByLabel('Operator key', { exact: true })).toBeFocused()
  expect(state.posts).toHaveLength(0)
})

for (const rejection of [400, 413]) {
  test(`rejected setup (${rejection}) stays editable rather than locking an unaccepted operation`, async ({
    page,
  }) => {
    const state = await openCreation(page)
    state.rejectSetup = rejection
    await prepareForPublication(page)
    await authorize(page)
    await page
      .getByRole('button', { name: 'Create in Foundry', exact: true })
      .click()
    await expect(page.getByRole('alert')).toBeVisible()
    await expect(page.getByLabel('Agent name', { exact: true })).toHaveValue(
      'Customer Support',
    )
    await expect(page.getByLabel('Task instructions')).toBeEnabled()
    await expect(
      page.getByRole('button', { name: 'Retry same creation request' }),
    ).toHaveCount(0)
    expect(state.record).toBeNull()
  })
}

test('signed-in Entra creator creates and deletes without an operator key and shows created_by attribution', async ({
  page,
}) => {
  const state = await openCreation(page, { entra: 'creator' })
  await expect(page.locator('.signed-in-badge')).toContainText('Ada Lovelace')
  await expect(page.locator('.signed-in-role')).toHaveCount(0)

  await prepareForPublication(page)
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveCount(0)
  await expect(page.locator('.creation-notice')).toContainText(
    'Signed in with Microsoft Entra as Ada Lovelace (ada@contoso.com). No operator key is needed',
  )
  await page
    .getByLabel('Agent name', { exact: true })
    .fill('Entra Policy Helper')
  await page.getByRole('checkbox').check()
  await page
    .getByRole('button', { name: 'Create in Foundry', exact: true })
    .click()

  await expect(page.locator('.creation-status')).toHaveText('Ready')
  expect(state.keys).toEqual([undefined])
  await expect(page.locator('.creation-runtime')).toContainText('Created by')
  await expect(page.locator('.creation-runtime')).toContainText(
    'Ada Lovelace (ada@contoso.com)',
  )

  await page.getByRole('button', { name: 'Back to Published agents' }).click()
  await expect(page.locator('.created-agent-row').first()).toContainText(
    'Created by Ada Lovelace',
  )

  await openSaved(page, 'Entra Policy Helper')
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveCount(0)
  page.once('dialog', (dialog) => dialog.accept())
  await page
    .getByRole('button', { name: 'Delete created agent', exact: true })
    .click()
  await expect(page.locator('.creation-status')).toHaveText('Deleted')
  expect(state.deletes).toBe(1)
})

test('signed-in Entra read-only user sees read-only state without broken create or delete actions and can still chat', async ({
  page,
}) => {
  const owned = recordFor(
    'ready',
    {
      idempotency_key: '11111111-1111-4111-8111-111111111111',
      template_id: templates[0].id,
      name: 'Owned Policy Helper',
      instructions: templates[0].instructions,
      confirm_cost: true,
    },
    {
      display_name: entraCreatorUser.display_name,
      principal_name: entraCreatorUser.principal_name,
      principal_id: entraCreatorUser.principal_id,
    },
  )
  const legacy = recordFor('ready', {
    idempotency_key: '22222222-2222-4222-8222-222222222222',
    template_id: templates[1].id,
    name: 'Legacy Shared Agent',
    instructions: templates[1].instructions,
    confirm_cost: true,
  })
  const state = await openCreation(page, {
    entra: 'readonly',
    savedRecords: [owned, legacy],
    hash: '#created',
  })

  await expect(page.locator('.signed-in-badge')).toContainText('Viewer Example')
  await expect(page.locator('.signed-in-role')).toHaveText('Read & chat')
  await expect(
    page.getByRole('button', { name: 'Create agent', exact: true }),
  ).toHaveCount(0)

  const ownedRow = page
    .locator('.created-agent-row')
    .filter({ hasText: 'Owned Policy Helper' })
  await expect(ownedRow).toContainText('Created by Ada Lovelace')
  const legacyRow = page
    .locator('.created-agent-row')
    .filter({ hasText: 'Legacy Shared Agent' })
  await expect(legacyRow).not.toContainText('Created by')

  await ownedRow.click()
  await expect(page.locator('.creation-runtime')).toContainText(
    'Ada Lovelace (ada@contoso.com)',
  )
  await expect(page.locator('.creation-notice')).toContainText(
    'Your account can read and chat with agents, but is not in an allowed agent-creator group or list.',
  )
  await expect(
    page.getByRole('button', { name: 'Delete created agent', exact: true }),
  ).toHaveCount(0)
  await expect(page.getByLabel('Operator key', { exact: true })).toHaveCount(0)

  await page.getByRole('button', { name: 'Try in Chat', exact: true }).click()
  await expect(page.locator('.agent-picker')).toContainText(
    'Owned Policy Helper',
  )
  await page
    .getByRole('button', { name: 'Try the sample', exact: true })
    .click()
  await page.getByRole('button', { name: 'Send message', exact: true }).click()
  await expect(page.getByText(/ILLUSTRATIVE ANSWER:/)).toBeVisible()
  expect(state.chat).toHaveLength(1)
  expect(state.posts).toHaveLength(0)
  expect(state.deletes).toBe(0)

  await navigate(page, 'Create agent')
  await expect(page.locator('.creation-notice')).toContainText(
    'read & chat only',
  )
  await prepare(page)
  await expect(
    page.getByRole('button', { name: /Create in Foundry|Review & publish/ }),
  ).toHaveCount(0)
})
