import { expect, test } from '@playwright/test'
import { openWorkspace } from './helpers/chat-lab'
import { mockEvaluate } from './helpers/evaluate-api'
import { mockSuites, savedSuite } from './helpers/suites-api'

const file = (name: string, text: string) => ({
  name,
  mimeType: name.endsWith('.csv') ? 'text/csv' : 'application/x-ndjson',
  buffer: Buffer.from(text),
})

const misalignedCsv =
  'question,expected_point\nWhat is the refund window?,30 days\nCan I return a lamp, a chair, or both?,receipt\nOnly one\n'

async function openConfigure(page: import('@playwright/test').Page) {
  await page.goto('/#benchmarks/configure')
  await expect(
    page.getByRole('heading', { name: 'Configure your check' }),
  ).toBeVisible()
  await page.getByRole('radio', { name: /Your own questions/ }).check()
}

test('an imported file is previewed with line errors, saved as a suite and run by reference', async ({
  page,
}) => {
  await openWorkspace(page)
  const evaluation = await mockEvaluate(page)
  const suites = await mockSuites(page)
  await openConfigure(page)

  await page.getByRole('button', { name: 'Import CSV or JSONL' }).click()
  const upload = page.getByLabel('Upload a file')
  await upload.setInputFiles(file('bad.csv', misalignedCsv))
  const problems = page.getByRole('alert').filter({
    hasText: 'Nothing was imported',
  })
  await expect(problems).toContainText('Fix these 2 problems')
  await expect(
    problems
      .getByRole('list', { name: 'Problems by line' })
      .getByRole('listitem'),
  ).toHaveText([/^Line 3 has more fields/, /^Line 4 has fewer fields/])
  await expect(problems).toContainText('double quotes')
  await expect(
    page.getByRole('table', { name: 'Imported questions' }),
  ).toHaveCount(0)

  await upload.setInputFiles(
    file('support-questions.csv', 'question,expected_point\n'),
  )
  const table = page.getByRole('table', { name: 'Imported questions' })
  await expect(table.getByRole('row')).toHaveCount(7)
  await expect(table).toContainText('Can I return a lamp, a chair, or both?')
  await expect(
    page.getByText(
      '6 questions, 3 with an Answer contains check. Fingerprint bdb34be3.',
    ),
  ).toBeVisible()
  await expect(
    page
      .getByText(
        /expected_point: Words the answer must contain.*for example: 30 days/,
      )
      .first(),
  ).toBeVisible()
  await expect(
    table.getByRole('columnheader', { name: 'Words the answer must contain' }),
  ).toBeVisible()
  await expect(table.getByText('Answer contains: “30 days”')).toBeVisible()
  await expect(
    table.getByText(/This looks like a description of a good answer/),
  ).toBeVisible()
  // A description in place of words to find is flagged before saving, but never blocks it.
  await expect(page.locator('.suite-descriptive')).toHaveText(
    /^1 entry in Words the answer must contain looks like a description of a good answer, not words from one\. The answer must contain those exact words to pass/,
  )
  await expect(
    page.getByRole('button', { name: 'Use without saving' }),
  ).toHaveCount(0)
  await expect(
    page.getByText('Save these as a suite to ask all 6 questions.'),
  ).toBeVisible()

  const save = page.getByRole('button', { name: 'Save as suite' })
  await expect(save).toBeDisabled()
  await page.getByLabel('Suite name').fill('Support returns')
  await save.click()
  await expect(
    page.getByText('Using saved suite “Support returns”, version 1'),
  ).toBeVisible()
  await expect(
    page.getByText(
      'Saved “Support returns” version 1. This check will ask its 6 questions. 1 question has words to find that read like a description, so it will likely fail even when the answer is good.',
    ),
  ).toBeVisible()
  expect(suites.saves).toEqual([
    expect.objectContaining({
      name: 'Support returns',
      filename: 'support-questions.csv',
      format: 'csv',
    }),
  ])
  await expect(
    page.getByRole('textbox', { name: 'Your own test questions', exact: true }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'Use Support returns' }),
  ).toHaveAttribute('aria-pressed', 'true')

  await page.getByRole('button', { name: 'Continue to Run' }).click()
  await expect(page).toHaveURL(/#benchmarks\/run$/)
  await expect(
    page.getByRole('region', { name: 'What will run' }),
  ).toContainText('Support returns · version 1 · 6 questions')
  await page.getByRole('button', { name: 'Start evaluation' }).click()
  await expect.poll(() => evaluation.starts.length).toBe(1)
  expect(evaluation.starts[0]).toEqual({
    agent: expect.any(String),
    testSetId: 'custom',
    suite: {
      id: 'suite-aaaaaaaaaaaa',
      version: 1,
      fingerprint: 'bdb34be3a1c2d4e5',
    },
  })
})

test('imported literal checks preserve invisible characters in the preview and run', async ({
  page,
}) => {
  await openWorkspace(page)
  const evaluation = await mockEvaluate(page)
  await mockSuites(page)
  await openConfigure(page)

  await page.getByRole('button', { name: 'Import CSV or JSONL' }).click()
  await page
    .getByLabel('Upload a file')
    .setInputFiles(
      file(
        'invisible-phrase.csv',
        'question,expected_point\nWhat is the refund window?,\uFEFF30 days\nIs the order ready?,\uFEFF\n',
      ),
    )
  const table = page.getByRole('table', { name: 'Imported questions' })
  const phrases = table.locator('code')
  await expect(phrases.nth(0)).toHaveJSProperty(
    'textContent',
    '“\uFEFF30 days”',
  )
  await expect(phrases.nth(1)).toHaveJSProperty('textContent', '“\uFEFF”')
  await expect(table.getByText('Answer present', { exact: false })).toHaveCount(
    0,
  )
  await expect(table.getByText(/includes an invisible character/)).toHaveCount(
    2,
  )

  await page.getByRole('button', { name: 'Use without saving' }).click()
  await page.getByRole('button', { name: 'Continue to Run' }).click()
  await page.getByRole('button', { name: 'Start evaluation' }).click()
  await expect.poll(() => evaluation.starts.length).toBe(1)
  expect(evaluation.starts[0]).toMatchObject({
    customQuestions: [
      {
        question: 'What is the refund window?',
        expectedPoint: '\uFEFF30 days',
      },
      { question: 'Is the order ready?', expectedPoint: '\uFEFF' },
    ],
  })
})

test('a small import fills the typed questions, other columns are mapped, and saved suites are shared, reused, exported and deleted', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  const suites = await mockSuites(page, {
    suites: [
      savedSuite(),
      savedSuite({
        id: 'suite-bbbbbbbbbbbb',
        name: 'Colleague billing',
        version: 1,
        versions: [1],
        canChange: false,
      }),
    ],
  })
  await openConfigure(page)

  await page.getByRole('button', { name: 'Import CSV or JSONL' }).click()
  const upload = page.getByLabel('Upload a file')
  await upload.setInputFiles(file('two-questions.jsonl', '{}\n'))
  await page.getByRole('button', { name: 'Use without saving' }).click()
  await expect(
    page.getByRole('textbox', { name: 'Your own test questions', exact: true }),
  ).toHaveValue('Where is my order?\nDo you ship abroad?')
  await expect(
    page.getByLabel('Words the answer must contain for question 1 (optional)'),
  ).toHaveValue('tracking')
  await expect(
    page.getByText('Added 2 questions to the form. They are not saved.'),
  ).toBeVisible()

  await page.getByRole('button', { name: 'Import CSV or JSONL' }).click()
  await upload.setInputFiles(file('mapped.csv', 'Prompt,Answer,Owner\n'))
  const mapping = page.getByRole('group', { name: 'Map your columns' })
  await expect(mapping.getByLabel('Question column')).toHaveValue('Prompt')
  await mapping
    .getByLabel('Words the answer must contain column (optional)')
    .selectOption('Answer')
  await page.getByRole('button', { name: 'Preview with these columns' }).click()
  await expect(page.getByText(/Not used: Owner\./)).toBeVisible()
  expect(suites.previews.at(-1)?.columns).toEqual({
    question: 'Prompt',
    expected_point: 'Answer',
  })

  const saved = page.getByRole('region', { name: 'Saved suites' })
  await expect(saved).toContainText(
    'Version 2 · 6 questions · 3 with an Answer contains check · Fingerprint bdb34be3',
  )
  await saved.getByRole('button', { name: 'Use Support returns' }).click()
  await expect(
    page.getByText('Using saved suite “Support returns”, version 2'),
  ).toBeVisible()

  const download = page.waitForEvent('download')
  await saved
    .getByRole('button', { name: 'Export Support returns as CSV' })
    .click()
  expect((await download).suggestedFilename()).toBe('support-returns-v2.csv')
  expect(suites.exports).toEqual([
    '/suite-0123456789ab/export?format=csv&version=2',
  ])

  // A colleague's suite in this Lab can be used and exported, but only its creator can delete it.
  await expect(
    saved.getByRole('button', { name: 'Use Colleague billing' }),
  ).toBeVisible()
  await expect(
    saved.getByRole('button', { name: 'Export Colleague billing as JSONL' }),
  ).toBeVisible()
  await expect(
    saved.getByRole('button', { name: 'Delete Colleague billing' }),
  ).toHaveCount(0)

  await saved.getByRole('button', { name: 'Delete Support returns' }).click()
  await saved.getByRole('button', { name: 'Confirm delete' }).click()
  await expect(saved).not.toContainText('Support returns')
  await expect(saved).toContainText('Colleague billing')
  await expect(page.getByText('Using saved suite')).toHaveCount(0)
  expect(suites.deletes).toEqual(['suite-0123456789ab'])
})

test('changing a column after the preview hides it, and Save stores the mapping that was previewed', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  const suites = await mockSuites(page)
  await openConfigure(page)

  await page.getByRole('button', { name: 'Import CSV or JSONL' }).click()
  await page
    .getByLabel('Upload a file')
    .setInputFiles(file('mapped.csv', 'Prompt,Answer,Owner\n'))
  const mapping = page.getByRole('group', { name: 'Map your columns' })
  const point = mapping.getByLabel(
    'Words the answer must contain column (optional)',
  )
  await point.selectOption('Answer')
  await page.getByRole('button', { name: 'Preview with these columns' }).click()
  await expect(
    page.getByRole('button', { name: 'Save as suite' }),
  ).toBeVisible()

  await point.selectOption('Owner')
  await expect(page.getByRole('button', { name: 'Save as suite' })).toHaveCount(
    0,
  )
  await expect(
    page.getByRole('table', { name: 'Imported questions' }),
  ).toHaveCount(0)

  await point.selectOption('Answer')
  await page.getByRole('button', { name: 'Preview with these columns' }).click()
  await page.getByLabel('Suite name').fill('Mapped')
  await page.getByRole('button', { name: 'Save as suite' }).click()
  await expect.poll(() => suites.saves.length).toBe(1)
  expect(suites.saves[0].columns).toEqual({
    question: 'Prompt',
    expected_point: 'Answer',
  })
})

test('without saving turned on, imports preview but nothing can be saved', async ({
  page,
}) => {
  await openWorkspace(page)
  await mockEvaluate(page)
  const suites = await mockSuites(page, { enabled: false })
  await openConfigure(page)
  await page.getByRole('button', { name: 'Import CSV or JSONL' }).click()
  await page
    .getByLabel('Upload a file')
    .setInputFiles(file('support-questions.csv', 'question\n'))
  await expect(
    page.getByRole('table', { name: 'Imported questions' }),
  ).toBeVisible()
  await expect(
    page.getByText(
      'Saving suites is not turned on in this Lab. A Lab admin can turn it on.',
    ),
  ).toBeVisible()
  await expect(page.getByLabel('Suite name')).toHaveCount(0)
  await expect(page.getByRole('region', { name: 'Saved suites' })).toHaveCount(
    0,
  )
  expect(suites.saves).toEqual([])
})
