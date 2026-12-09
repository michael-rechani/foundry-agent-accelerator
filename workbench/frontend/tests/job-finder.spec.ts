import { expect, test } from '@playwright/test'
import { openLibrary } from './helpers/library-lab'
import { openJobFinder, workspaceNav } from './helpers/navigation'

const finder = (page: import('@playwright/test').Page) =>
  page.getByRole('region', { name: 'Describe the job' })

test('the Lab opens on Try an agent with the two primary destinations', async ({
  page,
}) => {
  const state = await openLibrary(page, { hash: '' })
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Try an agent',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    workspaceNav(page).getByRole('button', { name: /^Build your own/ }),
  ).toHaveCount(1)
  await expect(
    workspaceNav(page).getByRole('button', { name: 'Find an agent' }),
  ).toHaveCount(0)
  await expect(
    workspaceNav(page).getByRole('button', { name: /^Agents/ }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    }),
  ).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible()
  await expect(finder(page)).toHaveCount(0)
  expect(state.chat).toHaveLength(0)
})

test('the library keeps the job finder collapsed behind Match by job description until opened', async ({
  page,
}) => {
  const state = await openLibrary(page, { hash: '#library' })
  await expect(
    page.getByRole('heading', { level: 1, name: 'Agent library' }),
  ).toBeVisible()
  await expect(finder(page)).toHaveCount(0)
  const ask = await openJobFinder(page)
  await expect(
    ask.getByRole('textbox', { name: 'What are you trying to do?' }),
  ).toBeVisible()
  await expect(ask).toContainText('does not use an AI model')
  await expect(
    page.getByRole('navigation', { name: 'Breadcrumb' }),
  ).toContainText(/Try an agent\s*Agent library/)
  expect(state.chat).toHaveLength(0)
})

test('old #start links open Try an agent', async ({ page }) => {
  await openLibrary(page, { hash: '#start' })
  await expect(
    workspaceNav(page).getByRole('button', {
      name: 'Try an agent',
      exact: true,
    }),
  ).toHaveAttribute('aria-current', 'page')
  await expect(
    page.getByRole('heading', {
      level: 1,
      name: 'Try Microsoft Foundry agents',
    }),
  ).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible()
})

test('describing a job finds a ready agent and sends nothing', async ({
  page,
}) => {
  const state = await openLibrary(page, { hash: '#library' })
  const ask = await openJobFinder(page)
  await ask
    .getByRole('textbox', { name: 'What are you trying to do?' })
    .fill('check a vendor invoice against our contract')
  await ask.getByRole('button', { name: 'Find an agent' }).click()
  await expect(
    ask.getByRole('heading', { level: 3, name: /^Best matches for/ }),
  ).toBeFocused()
  await ask.getByRole('button', { name: /^Use / }).first().click()
  await expect(page.getByRole('textbox', { name: 'Message' })).toBeVisible()
  expect(state.chat).toHaveLength(0)
  expect(state.creations).toBe(0)
})

test('a job nothing matches says so and offers a way forward', async ({
  page,
}) => {
  const state = await openLibrary(page, { hash: '#library' })
  const ask = await openJobFinder(page)
  await ask
    .getByRole('textbox', { name: 'What are you trying to do?' })
    .fill('zzzz qqqq')
  await ask.getByRole('button', { name: 'Find an agent' }).click()
  await expect(
    ask.getByRole('heading', { level: 3, name: /^No match found/ }),
  ).toBeVisible()
  await ask.getByRole('button', { name: 'Create an agent' }).click()
  await expect(
    page.getByRole('heading', {
      name: 'Publish to Microsoft Foundry',
      exact: true,
    }),
  ).toBeVisible()
  expect(state.creations).toBe(0)
})

test('the finder stays on the library when creation is off', async ({
  page,
}) => {
  await openLibrary(page, { hash: '#library', withoutCreation: true })
  const ask = await openJobFinder(page)
  await ask
    .getByRole('textbox', { name: 'What are you trying to do?' })
    .fill('zzzz qqqq')
  await ask.getByRole('button', { name: 'Find an agent' }).click()
  await expect(
    ask.getByRole('heading', { level: 3, name: /^No match found/ }),
  ).toBeVisible()
  await expect(
    ask.getByRole('button', { name: 'Create an agent' }),
  ).toHaveCount(0)
})
