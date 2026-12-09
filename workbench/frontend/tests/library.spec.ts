import { expect, test } from '@playwright/test'
import { addOnManifests, templates } from './helpers/catalog'
import { expectFitsViewport } from './helpers/layout'
import { openLibrary } from './helpers/library-lab'
import {
  buildNav,
  followLink,
  libraryNav,
  tryNav,
  workspaceNav,
} from './helpers/navigation'
import { demoScenarios } from '../src/demo-scenarios'

test('the workspace navigation has two primary destinations and groups diagnostics under developer tools', async ({
  page,
}) => {
  await openLibrary(page)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Try an agent',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    workspaceNav(page).getByRole('group').locator('.nav-section-label'),
  ).toHaveText(['Diagnostics'])
  const tabs = libraryNav(page)
  await expect(tabs.getByRole('button')).toHaveText([
    /^Library\s*\d+$/,
    /^Ready to chat\s*1$/,
    /^Made in this Lab\s*0$/,
    'Guided demos',
    'Create agent',
  ])
  await expect(workspaceNav(page).getByRole('button')).toHaveText([
    'Try an agent',
    'Build your own',
    'Overview',
    'Architecture',
    'Performance & pricing',
    /^Request log/,
  ])
  await expect(tabs.getByRole('button', { name: /^Library/ })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await tabs.getByRole('button', { name: /^Ready to chat/ }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Ready to chat' }),
  ).toBeVisible()
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Try an agent',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await tabs.getByRole('button', { name: /^Library/ }).click()
  for (const [name, heading] of [
    ['Try an agent', null],
    ['Build your own', 'Publish to Microsoft Foundry'],
    [/^Request log/, 'Request log'],
    ['Performance & pricing', 'Performance'],
    ['Overview', 'Operations'],
  ] as const) {
    await workspaceNav(page)
      .getByRole('button', { name, exact: typeof name === 'string' })
      .click()
    if (heading)
      await expect(
        page.getByRole('heading', { level: 1, name: heading }),
      ).toBeVisible()
    else {
      await expect(
        page.getByRole('textbox', { name: 'Message', exact: true }),
      ).toBeVisible()
      await expect(tryNav(page)).toBeVisible()
    }
    if (name === 'Build your own') await expect(buildNav(page)).toBeVisible()
    await expect(tabs).toHaveCount(0)
  }
  await followLink(page, '#library')
  await expect(tabs).toHaveCount(1)
  await tabs.getByRole('button', { name: 'Guided demos' }).click()
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'From paperwork to a clear next step.',
    }),
  ).toBeVisible()
  await expect(
    tabs.getByRole('button', { name: 'Guided demos' }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('heading', { name: 'Want a version of your own?' }),
  ).toBeVisible()
  await expect(page.getByText(/Terraform|Verified Modules/)).toHaveCount(0)
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Try an agent',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  for (const [hash, name] of [
    ['#library', 'Try an agent'],
    ['#agents', 'Try an agent'],
    ['#demos', 'Try an agent'],
    ['#chat', 'Try an agent'],
    ['#voice', 'Try an agent'],
    ['#create', 'Build your own'],
    ['#created', 'Build your own'],
    ['#operations', 'Overview'],
    ['#architecture', 'Architecture'],
    ['#performance', 'Performance & pricing'],
    ['#logs', /^Request log/],
  ] as const) {
    await page.goto('/' + hash)
    await page.reload()
    await expect(
      workspaceNav(page).getByRole('button', {
        name,
        exact: typeof name === 'string',
      }),
    ).toHaveAttribute('aria-current', 'page')
  }
})

test('the Ready to chat and Made in this Lab tabs explain their counts at 1 and 0', async ({
  page,
}) => {
  await openLibrary(page)
  const tabs = libraryNav(page)
  await tabs.getByRole('button', { name: /^Ready to chat/ }).click()
  const intro = page
    .getByRole('heading', { level: 1, name: 'Ready to chat' })
    .locator('xpath=..')
  await expect(intro).toContainText('1 agent is ready to chat.')
  await expect(intro).toContainText(
    'To try another template, open Library and create your own copy.',
  )
  await expect(intro).not.toContainText('as previews')
  await tabs.getByRole('button', { name: /^Made in this Lab\s*0$/ }).click()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Published agents' }),
  ).toBeVisible()
  await expect(
    buildNav(page).getByRole('button', { name: /^Published\s*0$/ }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('heading', { name: 'Nothing made in this Lab yet' }),
  ).toBeVisible()
  await page
    .getByRole('button', { name: 'Create an agent', exact: true })
    .click()
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Publish to Microsoft Foundry',
    }),
  ).toBeVisible()
})

test('the Ready to chat tab counts created agents and points to previews', async ({
  page,
}) => {
  await openLibrary(page, { ready: true, libraryPreview: true })
  const tabs = libraryNav(page)
  await expect(tabs.getByRole('button', { name: /^Ready to chat/ })).toHaveText(
    /^Ready to chat\s*2$/,
  )
  await expect(
    tabs.getByRole('button', { name: /^Made in this Lab/ }),
  ).toHaveText(/^Made in this Lab\s*1$/)
  await tabs.getByRole('button', { name: /^Ready to chat/ }).click()
  const intro = page
    .getByRole('heading', { level: 1, name: 'Ready to chat' })
    .locator('xpath=..')
  await expect(intro).toContainText('2 agents are ready to chat.')
  await expect(intro).toContainText(
    'Library templates can also be tried as previews from Library.',
  )
  await expect(intro).not.toContainText('create your own copy')
})

test('grey placeholder cards hold the place of the agents while the library loads', async ({
  page,
}) => {
  const state = await openLibrary(page, { slowCatalog: true })
  const placeholders = page.locator('.library-placeholder')
  const cards = page.locator('.library-card')
  const status = page.getByText('Loading the agent library...')
  await expect(status).toBeAttached()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Agent library' }),
  ).toBeVisible()
  await expect(placeholders).toHaveCount(6)
  await expect(cards).toHaveCount(0)
  await expect(page.getByRole('alert')).toHaveCount(0)
  const waiting = (await placeholders.first().boundingBox())!
  const head = (await page.locator('.library-results-head').boundingBox())!

  state.releaseCatalog()
  await expect(cards).toHaveCount(templates.length)
  await expect(placeholders).toHaveCount(0)
  await expect(status).toHaveCount(0)
  const arrived = (await cards.first().boundingBox())!
  const arrivedHead = (await page
    .locator('.library-results-head')
    .boundingBox())!
  // The first card lands where its placeholder was, so the page does not jump.
  for (const edge of ['x', 'y', 'width'] as const)
    expect(Math.abs(arrived[edge] - waiting[edge]), edge).toBeLessThanOrEqual(1)
  expect(
    Math.abs(arrivedHead.height - head.height),
    'head',
  ).toBeLessThanOrEqual(1)
})

test('every agent card carries an icon that is only decoration', async ({
  page,
}) => {
  await openLibrary(page)
  const cards = page.locator('.library-card')
  await expect(cards).toHaveCount(templates.length)
  const icons = cards.locator('.library-card-icon')
  await expect(icons).toHaveCount(templates.length)
  for (const icon of await icons.all()) {
    await expect(icon).toHaveAttribute('aria-hidden', 'true')
    await expect(icon.locator('svg')).toHaveCount(1)
    await expect(icon).toHaveText('')
  }
})

test('Guided demos offers the ready-made scenarios and opens an example without sending', async ({
  page,
}) => {
  const state = await openLibrary(page)
  await libraryNav(page).getByRole('button', { name: 'Guided demos' }).click()
  const choices = page
    .getByRole('navigation', { name: 'Demo scenarios' })
    .getByRole('button')
  await expect(choices).toHaveCount(demoScenarios.length)
  for (const [index, scenario] of demoScenarios.entries()) {
    await expect(choices.nth(index)).toContainText(scenario.title)
  }
  await page.getByRole('button', { name: 'Load example' }).click()
  await expect(
    page.getByRole('textbox', { name: 'Message', exact: true }),
  ).toBeVisible()
  // Opening a guided demo only loads the sample in Chat; nothing is sent or made.
  expect(state.chat).toHaveLength(0)
  expect(state.creations).toBe(0)
  expect(state.drafts).toBe(0)
})

test('the Add-ons page previews what an agent could connect to without calling anything', async ({
  page,
}) => {
  const state = await openLibrary(page)
  await followLink(page, '#addons')
  await expect(
    page.getByRole('heading', { level: 1, name: 'Add-ons an agent could use' }),
  ).toBeVisible()
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Developer tools\s*Add-ons/)
  await expect(page.getByRole('note')).toContainText('A preview only.')
  await expect(page.getByRole('note')).toContainText(
    'Knowledge search, already runs as a small pilot',
  )

  const cards = page.locator('.addon-card')
  await expect(cards.getByRole('heading', { level: 2 })).toHaveText([
    'Knowledge search',
    'Web search',
    'Document extraction',
    'Document storage',
    'Conversation memory',
    'Response cache',
    'Notifications',
    'Code interpreter',
    'Job queue',
  ])
  await expect(page.locator('.addon-job > h2')).toHaveText([
    'Find answers',
    'Work with documents',
    'Remember and reuse',
    'Do the work and tell people',
  ])
  await expect(cards.getByText('Not available yet')).toHaveCount(8)
  await expect(cards.getByText('Supports the agent')).toHaveCount(4)
  await expect(cards.getByText('Lets an agent do more')).toHaveCount(5)
  await expect(cards.getByText('Pilot', { exact: true })).toHaveCount(1)
  await expect(cards.first().getByText('Pilot', { exact: true })).toBeVisible()
  await expect(cards.getByText('In the Lab today')).toHaveCount(1)
  await expect(cards.first()).toContainText('ten approved sample passages')
  for (const heading of [
    'What it would cost',
    'What it would need',
    'Keeping it safe',
  ])
    await expect(cards.getByRole('heading', { name: heading })).toHaveCount(9)
  await expect(page.locator('.library-badge.caution')).toHaveText(
    'Needs data-handling approval first',
  )
  await expect(
    page.getByRole('heading', { name: /Rules every add-on would follow/ }),
  ).toBeVisible()

  await expect(cards.first().getByText('Azure AI Search')).toBeVisible()
  await expect(cards.first()).toContainText('Add-ons roadmap (#54)')

  expect(state.chat).toHaveLength(0)
  expect(state.creations).toBe(0)
  expect(state.drafts).toBe(0)
  await expectFitsViewport(page)

  await page.goto('/#library')
  await page.reload()
  await page.goto('/#addons')
  await page.reload()
  await expect(
    page.getByRole('heading', { level: 1, name: 'Add-ons an agent could use' }),
  ).toBeVisible()
})

test('an add-on card copies a request for a coding agent and calls nothing', async ({
  page,
  context,
}) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const state = await openLibrary(page)
  await followLink(page, '#addons')
  const card = page.locator('.addon-card').nth(1)
  await card
    .getByRole('button', { name: /Copy request for your coding agent/ })
    .click()
  await expect(
    page.getByText('Request for your coding agent copied.'),
  ).toBeVisible()
  const request = await page.evaluate(() => navigator.clipboard.readText())
  const manifest = addOnManifests[1]
  expect(request).toContain(`Draft the "${manifest.name}" add-on package`)
  expect(request).toContain(`addons/${manifest.id}/addon.json`)
  expect(request).toContain('docs/addon-package-format.md')
  expect(request).toContain('Run terraform apply, deploy anything')
  expect(request).toContain('A person reviews and approves the saved plan')
  expect(state.chat).toHaveLength(0)
  expect(state.creations).toBe(0)
  expect(state.drafts).toBe(0)
})

test('the Add-ons page shows every add-on manifest in the repository, in order', async ({
  page,
}) => {
  expect(addOnManifests.length).toBeGreaterThan(0)
  await openLibrary(page)
  await followLink(page, '#addons')
  const cards = page.locator('.addon-card')
  await expect(cards.getByRole('heading', { level: 2 })).toHaveText(
    addOnManifests.map((manifest) => manifest.name),
  )
  for (const [index, manifest] of addOnManifests.entries()) {
    const card = cards.nth(index)
    await expect(card).toContainText(manifest.card.summary)
    await expect(card.getByText('Pilot', { exact: true })).toHaveCount(
      manifest.card.pilot ? 1 : 0,
    )
  }
})
